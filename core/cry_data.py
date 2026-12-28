"""A project's Pokemon cries: what the game plays, and how to change it.

READING. A cry goes through four links, and each can be wrong on its own:

    species --SpeciesToCryId()--> row of gCryTable --> Cry_X --> sound file

All four are read from the project's own source, including the lookup
function, which many hacks rewrite. When the function holds something this
module cannot follow, the link is reported as unknown; it is never guessed
silently.

WRITING. `save` changes only the edited cry: its .wav, its one `.incbin` path
and its one row of gCryTable. Every file is worked out before any is written,
and a failure puts back what was already written.

* Compressed cries live in  sound/direct_sound_samples/cries/NAME.wav
* Uncompressed ones in      sound/direct_sound_samples/uncompressed/cries/NAME.wav
  The stock build rules already build that folder without compression, so no
  rule is added. gCryTable's forward row must then be a plain instrument row:
  the engine plays NOTHING for an uncompressed sound in a `cry` row. The
  reverse table plays both kinds as it is.
* The untouched source sound and its settings are kept in  sound/cry_sources/
  (never built, so it costs no ROM space). A cry file that PorySuite did not
  make itself is copied there before it is replaced.
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field, fields

from core.cry_codec import (
    CryAudioError, CryBuild, CrySettings, EngineParams, dpcm_greedy,
    for_listening, play_through_engine, read_wav, rom_bytes, to_s8,
)

_log = logging.getLogger("PorySuite.Cries")

CRIES = "sound/direct_sound_samples/cries"
PLAIN_CRIES = "sound/direct_sound_samples/uncompressed/cries"
SOURCES = "sound/cry_sources"
SAMPLE_INC = "sound/direct_sound_data.inc"
TABLE_INC = "sound/cry_tables.inc"
VOICE_MACROS = "asm/macros/music_voice.inc"

_COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_NAME = re.compile(r"[A-Za-z_]\w*")


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _read(root: str, rel: str) -> str:
    """Text with every byte kept (latin-1 round-trips)."""
    with open(os.path.join(root, rel), "rb") as fh:
        return fh.read().decode("latin-1")


# ── a very small C reader, enough for constants and the lookup function ─────

class _Unknown(Exception):
    """The source holds something this reader does not follow."""


_OPS = {
    ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b, ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b, ast.LShift: lambda a, b: a << b,
    ast.RShift: lambda a, b: a >> b, ast.BitOr: lambda a, b: a | b,
    ast.BitAnd: lambda a, b: a & b,
    ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b,
}


class _C:
    def __init__(self):
        self.defines: dict[str, str] = {}
        self.enums: dict[str, int | tuple] = {}
        self.arrays: dict[str, dict[int, int]] = {}
        self.forms: dict[int, int] = {}
        self._values: dict[str, int] = {}
        self._busy: set[str] = set()

    def add(self, text: str) -> None:
        text = _COMMENTS.sub(" ", text).replace("\\\r\n", " ").replace(
            "\\\n", " ")
        for m in re.finditer(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(\S.*?)"
                             r"[ \t\r]*$", text, re.M):
            self.defines.setdefault(m[1], m[2])
        for m in re.finditer(r"\benum\b[^{;]*\{(.*?)\}", text, re.S):
            last, step = None, 0
            for part in m[1].split(","):
                name, _, expr = part.partition("=")
                name = name.strip()
                if not _NAME.fullmatch(name):
                    continue
                if expr.strip():
                    last, step = expr.strip(), 0
                self.enums.setdefault(name, (last, step))
                step += 1

    def value(self, name: str, local: dict | None = None) -> int:
        if local and name in local:
            return local[name]
        if name in ("TRUE", "FALSE"):
            return int(name == "TRUE")
        if name in self._values:
            return self._values[name]
        if name in self._busy:
            raise _Unknown(name)
        self._busy.add(name)
        try:
            if name in self.defines:
                v = self.eval(self.defines[name])
            elif name in self.enums:
                expr, step = self.enums[name]
                v = (self.eval(expr) if expr else 0) + step
            else:
                raise _Unknown(name)
        finally:
            self._busy.discard(name)
        self._values[name] = v
        return v

    def eval(self, expr: str, local: dict | None = None) -> int:
        py = re.sub(r"\(\s*[us](?:8|16|32)\s*\)", "", expr)
        py = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", py)
        py = py.replace("&&", " and ").replace("||", " or ")
        py = re.sub(r"!(?!=)", " not ", py).replace("/", "//")
        try:
            tree = ast.parse(py.strip(), mode="eval").body
        except (SyntaxError, ValueError) as e:
            raise _Unknown(expr) from e
        return int(self._node(tree, local))

    def _node(self, n, local):
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.Name):
            return self.value(n.id, local)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = self._node(n.left, local), self._node(n.right, local)
            if isinstance(n.op, (ast.FloorDiv, ast.Mod)) and b == 0:
                raise _Unknown("division by zero")
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp):
            v = self._node(n.operand, local)
            if isinstance(n.op, ast.Not):
                return not v
            if isinstance(n.op, ast.USub):
                return -v
            if isinstance(n.op, ast.UAdd):
                return v
        if isinstance(n, ast.BoolOp):
            stop = isinstance(n.op, ast.Or)
            for part in n.values:
                if bool(self._node(part, local)) == stop:
                    return stop
            return not stop
        if (isinstance(n, ast.Compare) and len(n.ops) == 1
                and type(n.ops[0]) in _OPS):
            return _OPS[type(n.ops[0])](self._node(n.left, local),
                                        self._node(n.comparators[0], local))
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name):
            table = self.arrays.get(n.value.id)
            if table is None:
                raise _Unknown(n.value.id)
            i = self._node(n.slice, local)
            if i < 0 or i > max(table, default=-1):
                raise IndexError(n.value.id)
            return table.get(i, 0)
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "GetFormSpeciesId" and len(n.args) == 2
                and self._node(n.args[1], local) == 0):
            species = self._node(n.args[0], local)
            return self.forms.get(species, species)
        raise _Unknown(ast.dump(n))

    def add_array(self, name: str, text: str) -> bool:
        m = re.search(rf"\b{name}\s*\[[^\]]*\]\s*=\s*\{{(.*?)\}}\s*;",
                      _COMMENTS.sub(" ", text), re.S)
        if not m or "#" in m[1]:
            return False
        table, at = {}, 0
        try:
            for part in m[1].split(","):
                part = part.strip()
                if not part:
                    continue
                d = re.match(r"\[(.*?)\]\s*=\s*(.*)$", part, re.S)
                if d:
                    at, part = self.eval(d[1]), d[2]
                table[at] = self.eval(part)
                at += 1
        except _Unknown as e:
            _log.info("cannot read %s: %s", name, e)
            return False
        self.arrays[name] = table
        return True


def _function_body(text: str, name: str) -> tuple[str, str] | None:
    """(parameter name, body without comments) of a C function."""
    clean = _COMMENTS.sub(" ", text)
    m = re.search(rf"\b{name}\s*\(\s*(?:const\s+)?\w+\s+(\w+)[^)]*\)\s*\{{",
                  clean)
    if not m:
        return None
    depth, i = 1, m.end()
    while i < len(clean) and depth:
        depth += {"{": 1, "}": -1}.get(clean[i], 0)
        i += 1
    return m[1], clean[m.end():i - 1]


_STMT = re.compile(r"\s*(?:(if)\s*\(|return\b([^;]*);)")


def _steps(body: str, param: str) -> list[tuple[str | None, str, bool]]:
    """A function made only of `return ...;`, `if (...) return ...;` and
    `if (...) param = ...;`, as (condition, value, whether it returns)."""
    act = re.compile(rf"\s*(?:else\s*)?(\{{)?\s*(?:(return)\b|{param}\s*=(?!=))"
                     r"([^;]*);\s*")
    out, pos = [], 0
    while body[pos:].strip():
        m = _STMT.match(body, pos)
        if not m:
            raise _Unknown(body[pos:pos + 40].strip())
        if not m[1]:
            out.append((None, m[2], True))
            pos = m.end()
            continue
        depth, i = 1, m.end()
        while i < len(body) and depth:
            depth += {"(": 1, ")": -1}.get(body[i], 0)
            i += 1
        r = act.match(body, i)
        if not r:
            raise _Unknown(body[i:i + 40].strip())
        out.append((body[m.end():i - 1], r[3], bool(r[2])))
        pos = r.end()
        if r[1]:
            if body[pos:pos + 1] != "}":
                raise _Unknown(body[pos:pos + 40].strip())
            pos += 1
        e = re.compile(r"\s*else\b(?=\s*(?:if|return)\b)").match(body, pos)
        if e and not r[2]:
            raise _Unknown("else after an assignment")
        if e:
            pos = e.end()
    return out


# ── the project ─────────────────────────────────────────────────────────────

@dataclass
class CryLink:
    """Which cry a species uses, and everything odd about it."""
    species: str
    played: str | None = None
    """The Cry_ label the game plays, None when it could not be worked out."""
    own: str | None = None
    """The Cry_ label this species' name belongs to, if there is one."""
    shared_with: list[str] = field(default_factory=list)
    placeholder: bool = False
    """The cry played is not named after any species."""
    problem: str = ""


@dataclass(frozen=True)
class BuiltCry:
    """A cry as the last build stored it."""
    rate: int
    compressed: bool
    size: int
    current: bool
    """False when the .wav changed after that build."""


@dataclass
class CryEdit:
    """One unsaved change."""
    label: str
    species: str
    source: bytes
    source_name: str
    settings: CrySettings
    built: CryBuild


class CryProject:
    def __init__(self, root: str):
        self.root = root
        self.unsupported = ""
        self.files: dict[str, str] = {}
        self.forward: list[str] = []
        self.plain: set[str] = set()
        self.engine = EngineParams()
        self._ids: dict[str, int] = {}
        self._links: dict[str, CryLink] = {}
        self.form_of: dict[str, str] = {}
        self._lookup_problem = ""
        try:
            self._load()
        except (OSError, UnicodeError) as e:
            _log.warning("cries not readable: %s", e)
            self.unsupported = ("This project's cry files could not be read: "
                                f"{e}")

    # ── loading ──
    def path(self, rel: str) -> str:
        return os.path.join(self.root, *rel.split("/"))

    def _optional(self, rel: str) -> str:
        try:
            return _read(self.root, rel)
        except OSError:
            return ""

    def _load(self) -> None:
        for rel in (SAMPLE_INC, TABLE_INC):
            if not os.path.isfile(self.path(rel)):
                self.unsupported = (f"This project has no {rel}, so its cries "
                                    "cannot be edited here.")
                return
        self.files = dict(re.findall(
            r'^[ \t]*(\w+)::?[ \t]*\r?\n[ \t]*\.incbin[ \t]+"([^"\n]+)"',
            _read(self.root, SAMPLE_INC), re.M))
        self._load_table()
        rules = self._optional("audio_rules.mk") + self._optional("Makefile")
        if not any(self.forward):
            self.unsupported = ("No cries were found in this project's cry "
                                f"table ({TABLE_INC}).")
        elif "wav2agb" not in rules.lower():
            self.unsupported = (
                "This project builds its cries with an older tool (.aif "
                "files). Cries can be edited here once the project uses "
                "pokefirered's newer .wav sound files.")
        self._load_engine()
        self._load_lookup()

    def _load_table(self) -> None:
        text = _read(self.root, TABLE_INC)
        m = re.search(r"^gCryTable::?[ \t]*\r?$(.*?)(?=^\w+::?|\Z)", text,
                      re.M | re.S)
        for row in re.finditer(r"^[ \t]+(\w+)[ \t]+([^@\r\n]*)", m[1] if m
                               else "", re.M):
            labels = [n for n in _NAME.findall(row[2]) if n in self.files]
            # A row this module cannot name still counts: the game finds
            # cries by row number.
            self.forward.append(labels[0] if labels else "")
            if not labels:
                continue
            if row[1] != "cry":
                self.plain.add(labels[0])

    def _load_engine(self) -> None:
        m4a = _COMMENTS.sub(" ", self._optional("src/m4a.c"))
        sound_c = _COMMENTS.sub(" ", self._optional("src/sound.c"))
        sound_h = self._optional("include/constants/sound.h")
        init = m4a[m4a.find("void m4aSoundInit"):]
        d = EngineParams()

        def num(pattern, text, default, lo, hi):
            m = re.search(pattern, text)
            v = int(m[1]) if m else default
            return v if lo <= v <= hi else default

        body = _function_body(sound_c, "PlayCryInternal")
        self._cry_code = body[1] if body else ""
        self.engine = EngineParams(
            rate=num(r"SOUND_MODE_FREQ_0*(\d+)", init, d.rate, 5000, 50000),
            master_volume=num(r"\((\d+)\s*<<\s*SOUND_MODE_MASVOL_SHIFT", init,
                              d.master_volume, 1, 15),
            cry_volume=num(r"#define\s+CRY_VOLUME\s+(\d+)", sound_h,
                           d.cry_volume, 1, 127),
            max_ticks=num(r"\blength\s*=\s*(\d+)", self._cry_code,
                          d.max_ticks, 1, 100000))

    def _load_lookup(self) -> None:
        c = _C()
        inc = self.path("include/constants")
        for name in ("species.h", "cries.h", "hoenn_cries.h"):
            if os.path.isfile(os.path.join(inc, name)):
                c.add(_read(self.root, f"include/constants/{name}"))
        for name in c.defines:
            if name.startswith("SPECIES_"):
                try:
                    self._ids[name] = c.value(name)
                except _Unknown:
                    pass
        for name in c.enums:
            if name.startswith("SPECIES_"):
                try:
                    self._ids[name] = c.value(name)
                except _Unknown:
                    pass
        pokemon = self._optional("src/pokemon.c")
        found = _function_body(pokemon, "SpeciesToCryId")
        ids = self._optional("src/data/pokemon/cry_ids.h")
        c.add(ids)
        steps, param = None, ""
        if found:
            param, body = found
            for name in set(re.findall(r"(\w+)\s*\[", body)):
                c.add_array(name, ids) or c.add_array(name, pokemon)
            try:
                steps = _steps(body, param)
            except _Unknown as e:
                _log.info("SpeciesToCryId not followed: %s", e)
        shift = re.search(r"\bspecies\s*--|--\s*species\b|"
                          r"SpeciesToCryId\s*\(\s*species\s*-\s*1\s*\)",
                          self._cry_code)
        usable = bool(steps and shift and "SpeciesToCryId" in self._cry_code)
        self._load_forms(c)
        own = {_squash(re.sub(r"^Cry_?", "", n)): n for n in self.forward if n}
        by_label: dict[str, list[str]] = {}
        for species, number in self._ids.items():
            link = CryLink(species, own=own.get(_squash(species[8:])))
            self._links[species] = link
            if not usable:
                link.problem = "unknown"
                continue
            try:
                row = self._row(c, steps, param, number - 1)
            except _Unknown as e:
                _log.info("%s: lookup not followed (%s)", species, e)
                link.problem = "unknown"
                continue
            except IndexError:
                row = -1
            if 0 <= row < len(self.forward) and self.forward[row]:
                link.played = self.forward[row]
                by_label.setdefault(link.played, []).append(species)
            else:
                link.problem = "outside"
        named = {link.own for link in self._links.values()}
        for label, users in by_label.items():
            for s in users:
                self._links[s].placeholder = label not in named
                self._links[s].shared_with = [u for u in users if u != s]

    def _load_forms(self, c: _C) -> None:
        """Which species each alternate form belongs to."""
        data = "src/data/pokemon/"
        first = {m[1]: m[2] for m in re.finditer(
            r"\b(\w+)\s*\[\s*\]\s*=\s*\{\s*(SPECIES_\w+)", _COMMENTS.sub(
                " ", self._optional(data + "form_species_tables.h")))}
        species = None
        for m in re.finditer(
                r"^\s*\[(SPECIES_\w+)\]\s*=|\.formSpeciesIdTable\s*=\s*(\w+)",
                _COMMENTS.sub(" ", self._optional(data + "species_info.h")),
                re.M):
            if m[1]:
                species = m[1]
            elif species in self._ids and first.get(m[2]) in self._ids:
                base = first[m[2]]
                if base != species:
                    c.forms[self._ids[species]] = self._ids[base]
                    self.form_of[species] = base

    @staticmethod
    def _row(c: _C, steps, param: str, number: int) -> int:
        local = {param: number}
        for cond, value, returns in steps:
            if cond is None or c.eval(cond, local):
                if returns:
                    return c.eval(value, local)
                local[param] = c.eval(value, local)
        raise _Unknown("no return")

    # ── questions the editor asks ──
    def link(self, species: str) -> CryLink:
        return self._links.get(species) or CryLink(species, problem="unknown")

    def wav_rel(self, label: str) -> str:
        return os.path.splitext(self.files[label])[0] + ".wav"

    def compressed(self, label: str) -> bool:
        """The build rules compress everything in the cries folder."""
        return self.files[label].startswith(CRIES + "/")

    def silent(self, label: str) -> bool:
        """Table row and sound file disagree: the game plays it wrong."""
        return self.compressed(label) == (label in self.plain)

    def stem(self, label: str, species: str) -> str:
        """File name an edit of *species* is saved under. A cry linked to
        somebody else's file gets its own instead of overwriting that one."""
        now = os.path.splitext(os.path.basename(self.files[label]))[0]
        slug = species[8:].lower() if species.startswith("SPECIES_") \
            else species.lower()
        mine = _squash(now) == _squash(slug)
        alone = sum(p == self.files[label] for p in self.files.values()) == 1
        return now if mine and alone else slug

    def unused_own_wav(self, species: str) -> str | None:
        """A .wav carrying this species' name that the game does not use."""
        link = self.link(species)
        if not link.own:
            return None
        rel = f"{CRIES}/{species[8:].lower()}.wav"
        if (_squash(os.path.basename(self.wav_rel(link.own))[:-4])
                != _squash(species[8:]) and os.path.isfile(self.path(rel))):
            return rel
        return None

    def size(self, label: str) -> int:
        """ROM bytes of a cry as it is on disk (0 when unreadable)."""
        wav = self.path(self.wav_rel(label))
        try:
            samples = _wav_samples(wav)
            return rom_bytes(samples, self.compressed(label))
        except (OSError, CryAudioError):
            try:
                return os.path.getsize(self.path(self.files[label]))
            except OSError:
                return 0

    def last_build(self, label: str) -> BuiltCry | None:
        """What the last build made of a cry, or None if it never did."""
        path = self.path(self.files[label])
        try:
            with open(path, "rb") as fh:
                head = fh.read(16)
            size = os.path.getsize(path)
            built = os.path.getmtime(path)
        except OSError:
            return None
        if len(head) < 16:
            return None
        try:
            # The same rule the build uses to decide what to redo.
            current = built >= os.path.getmtime(
                self.path(self.wav_rel(label)))
        except OSError:
            current = True
        return BuiltCry(
            rate=round(int.from_bytes(head[4:8], "little") / 1024),
            compressed=head[0] == 1, size=(size + 3) & ~3, current=current)

    def total_size(self) -> int:
        return sum(self.size(n) for n in dict.fromkeys(self.forward) if n)

    def same_sound(self, label: str) -> int:
        """How many other cries are stored in a byte-for-byte equal file."""
        mine = self.path(self.wav_rel(label))
        size = os.path.getsize(mine)
        with open(mine, "rb") as fh:
            data = fh.read()
        count = 0
        for other in set(self.forward) - {label, None}:
            if other not in self.files \
                    or self.files[other] == self.files[label]:
                continue
            try:
                path = self.path(self.wav_rel(other))
                if os.path.getsize(path) == size:
                    with open(path, "rb") as fh:
                        count += fh.read() == data
            except OSError:
                pass
        return count

    def game_preview(self, label: str) -> np.ndarray:
        """A cry as the game plays it now, at the engine's rate."""
        with open(self.path(self.wav_rel(label)), "rb") as fh:
            x, info = read_wav(fh.read())
        s = to_s8(x)
        if self.compressed(label):
            s = dpcm_greedy(s)
        return play_through_engine(s, info.rate, self.engine)

    # ── remembered sources ──
    def saved_source(self, label: str, species: str):
        """(bytes, name, settings or None, note) to start editing from."""
        rel = self.wav_rel(label)
        with open(self.path(rel), "rb") as fh:
            current = fh.read()
        base = os.path.splitext(os.path.basename(rel))[0]
        note = self._note(base)
        kept = self.path(f"{SOURCES}/{base}.wav")
        if note and os.path.isfile(kept):
            if note.get("output_sha256") == hashlib.sha256(
                    current).hexdigest():
                with open(kept, "rb") as fh:
                    return (fh.read(), str(note.get("source_name")
                                           or f"{base}.wav"),
                            _settings_from(note.get("settings")), "")
            return (current, f"{base}.wav", None,
                    "This cry's file was changed outside this tab, so that "
                    "newer file is used as the source.")
        return current, f"{base}.wav", None, ""

    def kept_original(self, label: str, source: bytes) -> str | None:
        """The kept file holding *source* for this cry, if there is one."""
        rel = f"{SOURCES}/{os.path.basename(self.wav_rel(label))}"
        try:
            with open(self.path(rel), "rb") as fh:
                return rel if fh.read() == source else None
        except OSError:
            return None

    def kept_total(self) -> tuple[int, int]:
        """(number of sounds, bytes on disk) in the originals folder."""
        folder = self.path(SOURCES)
        names = os.listdir(folder) if os.path.isdir(folder) else ()
        sizes = [os.path.getsize(os.path.join(folder, n))
                 for n in names if n.lower().endswith(".wav")]
        return len(sizes), sum(sizes)

    def _note(self, stem: str) -> dict:
        try:
            with open(self.path(f"{SOURCES}/{stem}.json"),
                      encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    # ── saving ──
    def save(self, edits: list[CryEdit]) -> tuple[list[CryEdit], list[str]]:
        """Write each edit on its own. Returns (saved edits, problems)."""
        done, problems = [], []
        for e in edits:
            try:
                self._save_one(e)
                done.append(e)
            except (OSError, ValueError) as err:
                _log.exception("cry %s not saved", e.label)
                problems.append(f"{e.species}: the cry was not saved ({err}). "
                                "Its files are as they were and the change is "
                                "still waiting here.")
        return done, problems

    def _save_one(self, e: CryEdit) -> None:
        if self.unsupported:
            raise ValueError(self.unsupported)
        compressed = e.settings.compressed
        stem = self.stem(e.label, e.species)
        rel = f"{CRIES if compressed else PLAIN_CRIES}/{stem}.wav"
        bin_rel = rel[:-4] + ".bin"
        if any(p == bin_rel and n != e.label for n, p in self.files.items()):
            raise ValueError(f"{rel} already belongs to another cry")
        writes: dict[str, bytes] = {rel: e.built.wav()}

        samples = _read(self.root, SAMPLE_INC)
        new_samples = self._repoint(samples, e.label, bin_rel)
        if new_samples != samples:
            writes[SAMPLE_INC] = new_samples.encode("latin-1")
        table = _read(self.root, TABLE_INC)
        new_table = self._mark(table, e.label, compressed)
        if new_table != table:
            writes[TABLE_INC] = new_table.encode("latin-1")

        note = self._note(stem)
        source_rel = f"{SOURCES}/{stem}.wav"
        self._keep_replaced(writes, rel, stem, e.source, note)
        self._keep_replaced(writes, source_rel, stem, e.source, {})
        writes[source_rel] = e.source
        digest = hashlib.sha256(writes[rel]).hexdigest()
        made = [h for h in _made(note) if h != digest]
        note.update(version=1, source_name=e.source_name,
                    output_sha256=digest, made_here=made + [digest],
                    settings={**(note.get("settings")
                                 if isinstance(note.get("settings"), dict)
                                 else {}), **asdict(e.settings)})
        writes[f"{SOURCES}/{stem}.json"] = (
            json.dumps(note, indent=2) + "\n").encode("utf-8")
        _write_together(self.root, writes)
        self.files[e.label] = bin_rel
        (self.plain.discard if compressed else self.plain.add)(e.label)

    def _keep_replaced(self, writes, rel, stem, source, note) -> None:
        """Copy a sound about to be overwritten unless it is safe already."""
        try:
            with open(self.path(rel), "rb") as fh:
                old = fh.read()
        except FileNotFoundError:
            return
        digest = hashlib.sha256(old).hexdigest()
        if old in (source, writes.get(rel)) \
                or digest in _made(note):
            return
        folder = self.path(SOURCES)
        for name in (os.listdir(folder) if os.path.isdir(folder) else ()):
            if name.startswith(f"{stem}.replaced") and name.endswith(".wav"):
                with open(os.path.join(folder, name), "rb") as fh:
                    if fh.read() == old:
                        return
        n = 1
        while (os.path.exists(self.path(f"{SOURCES}/{stem}.replaced{n}.wav"))
               or f"{SOURCES}/{stem}.replaced{n}.wav" in writes):
            n += 1
        writes[f"{SOURCES}/{stem}.replaced{n}.wav"] = old

    @staticmethod
    def _repoint(text: str, label: str, bin_rel: str) -> str:
        new, n = re.subn(
            rf'(^[ \t]*{re.escape(label)}::?[ \t]*\r?\n[ \t]*\.incbin[ \t]+")'
            r'[^"\n]+(")', lambda m: m[1] + bin_rel + m[2], text, flags=re.M)
        if n != 1:
            raise ValueError(f"{label} is not listed once in {SAMPLE_INC}")
        return new

    def _mark(self, text: str, label: str, compressed: bool) -> str:
        """Make gCryTable's row match the form the cry is stored in."""
        m = re.search(r"^gCryTable::?[ \t]*\r?$(.*?)(?=^\w+::?|\Z)", text,
                      re.M | re.S)
        if not m:
            raise ValueError(f"gCryTable is not in {TABLE_INC}")
        macros = self._optional(VOICE_MACROS)
        if compressed:
            row = f"cry {label}"
        elif re.search(r"\.macro\s+cry_uncomp\b", macros):
            row = f"cry_uncomp {label}"
        elif re.search(r"\.macro\s+voice_directsound\b", macros):
            row = f"voice_directsound 60, 0, {label}, 255, 0, 255, 0"
        else:
            raise ValueError("this project has no table row for an "
                             "uncompressed cry")
        hits = 0

        def swap(r):
            nonlocal hits
            if label not in _NAME.findall(r[3]):
                return r[0]
            hits += 1
            if (r[2] == "cry") == compressed:
                return r[0]
            return r[1] + row + r[4]

        body = re.sub(r"^([ \t]+)(\w+)[ \t]+([^@\r\n]*?)([ \t]*(?:@[^\r\n]*)?)"
                      r"(?=\r?$)", swap, m[1], flags=re.M)
        if not hits:
            raise ValueError(f"{label} is not in gCryTable")
        return text[:m.start(1)] + body + text[m.end(1):]


def _made(note: dict) -> list:
    """Hashes of every file this tab wrote for a cry: safe to replace."""
    made = note.get("made_here")
    return made if isinstance(made, list) else []


def _settings_from(raw) -> CrySettings | None:
    if not isinstance(raw, dict):
        return None
    s = CrySettings()
    for f in fields(CrySettings):
        v = raw.get(f.name)
        kind = type(getattr(s, f.name))
        if kind is bool and isinstance(v, bool):
            setattr(s, f.name, v)
        elif kind is not bool and isinstance(v, (int, float)) \
                and not isinstance(v, bool):
            setattr(s, f.name, kind(v))
    return s if 2000 <= s.rate <= 48000 else None


def _wav_samples(path: str) -> int:
    """Number of samples, from the header alone."""
    with open(path, "rb") as fh:
        head = fh.read(12)
        if len(head) < 12 or head[:4] != b"RIFF":
            raise CryAudioError("not a .wav")
        align = 0
        while True:
            h = fh.read(8)
            if len(h) < 8:
                raise CryAudioError("no sound data")
            size = int.from_bytes(h[4:], "little")
            if h[:4] == b"fmt ":
                align = int.from_bytes(fh.read(size)[12:14], "little")
                fh.seek(size & 1, 1)
            elif h[:4] == b"data":
                if not align:
                    raise CryAudioError("no format")
                left = os.path.getsize(path) - fh.tell()
                return min(size, left) // align
            else:
                fh.seek(size + (size & 1), 1)


def _write_together(root: str, writes: dict[str, bytes]) -> None:
    """Write every file or, on any failure, leave all of them as they were."""
    before: dict[str, bytes | None] = {}
    try:
        for rel, blob in writes.items():
            path = os.path.join(root, *rel.split("/"))
            try:
                with open(path, "rb") as fh:
                    old = fh.read()
            except FileNotFoundError:
                old = None
            if old == blob:
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            before[path] = old
            tmp = path + ".tmp"
            with open(tmp, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, path)
    except OSError:
        for path, old in before.items():
            try:
                if os.path.exists(path + ".tmp"):
                    os.remove(path + ".tmp")
                if old is None:
                    if os.path.exists(path):
                        os.remove(path)
                else:
                    with open(path, "wb") as fh:
                        fh.write(old)
            except OSError:
                _log.exception("could not put back %s", path)
        raise


def cry_as_game(root: str, species: str) -> bytes | None:
    """A .wav of a species' saved cry as the game plays it, or None when the
    project's cry list names no readable file for it."""
    project = CryProject(root)
    label = project.link(species).own
    if not label:
        return None
    try:
        return for_listening(project.game_preview(label), project.engine)
    except (OSError, CryAudioError) as e:
        _log.info("%s cannot be played as the game does: %s", label, e)
        return None
