import contextlib
import copy
import logging
import os
import re
import json
from collections import OrderedDict

# Updated for the FireRed repository layout.
# Paths now reference files directly under include/ and src/.

from core.pokemon_data_extractor_base import PokemonDataExtractor
from . import gender_ratio, hoenn_dex
from .pokedex_descriptions import game_revision, revision_texts
from .move_source import read_battle_moves, read_descriptions
from .utils import preprocess_c_file

_log = logging.getLogger(__name__)


def _find_abilities_header(root: str) -> str | None:
    """Return the path to the header file defining all abilities."""

    preferred = os.path.join(root, "include", "constants", "abilities.h")
    if os.path.isfile(preferred):
        return preferred

    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            if not fname.endswith(".h"):
                continue
            path = os.path.join(dirpath, fname)
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        if "#define ABILITY_" in line:
                            return path
            except OSError:
                continue
    return None


def _parse_innate_abilities(root: str) -> dict:
    """Read ``src/data/innate_abilities.h`` → ``{SPECIES_X: [a0, a1, a2]}``.

    Innate abilities (the ability-port passives) live ONLY in this generated
    header — species_info.h has no innate field — so the extractor must read
    them back from here, or every re-extract resets innates to ABILITY_NONE and
    the next save writes an empty gSpeciesInnates table. Returns an empty dict
    for a project that has no such header (no ability port installed).
    """
    path = os.path.join(root, "src", "data", "innate_abilities.h")
    out: dict = {}
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return out
    # `[SPECIES_X] = { ABILITY_A, ABILITY_B, ABILITY_C },` — the array's own
    # `[NUM_TOTAL_SPECIES]` dimension isn't a SPECIES_ token, so it can't match.
    for m in re.finditer(r"\[\s*(SPECIES_\w+)\s*\]\s*=\s*\{([^}]*)\}", text):
        vals = [t.strip() for t in m.group(2).split(",") if t.strip()]
        if vals:
            out[m.group(1)] = vals
    return out


def _pad_innates(innates) -> list:
    """Innate slots padded with ABILITY_NONE to at least 3. Never cut: a
    project whose NUM_INNATE_SLOTS is larger keeps slot 4 and up."""
    out = list(innates)
    return out + ["ABILITY_NONE"] * (3 - len(out))


def _order_learnset_entries(entries):
    """Return learnset entries sorted like FireRed headers."""
    if not entries:
        return []
    def sort_key(pair):
        idx, entry = pair
        method = str(entry.get('method') or '').upper()
        priority = {'LEVEL': 0, 'TM': 1, 'HM': 2, 'TUTOR': 3, 'EGG': 4}
        base = priority.get(method, 5)
        if method == 'LEVEL':
            try:
                lvl = int(entry.get('value') or 0)
            except Exception:
                lvl = 0
            return (base, lvl, idx)
        if method in {'TM', 'HM'}:
            code = str(entry.get('value') or '').upper()
            match = re.match(r'(?:TM|HM)(\d+)', code)
            num = int(match.group(1)) if match else 999
            return (base, num, idx)
        return (base, str(entry.get('move') or ''), idx)
    return [entry for _, entry in sorted(enumerate(entries), key=sort_key)]


def _backup_unreadable_cache(path: str) -> str | None:
    """Copy a cache file that exists but does not parse to PorySuite's own
    state folder before it is overwritten, and return the copy's path.

    A JSON file with one typo used to be treated as "missing" and silently
    replaced by a fresh extraction, losing everything only it held. The copy
    is verified byte for byte; when it cannot be made, the caller must not
    overwrite the file.
    """
    import shutil
    import time
    from core.app_info import state_path
    folder = state_path("cache_backups")
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.basename(path)
    dest = os.path.join(folder, f"{base}.{stamp}.unreadable")
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = os.path.join(folder, f"{base}.{stamp}-{n}.unreadable")
    shutil.copyfile(path, dest)
    with open(path, "rb") as a, open(dest, "rb") as b:
        if a.read() != b.read():
            raise OSError(f"backup copy of {path} does not match")
    return dest


_LEARN_METHODS = {"LEVEL", "TM", "HM", "TUTOR", "EGG"}


def _carry_over_moves_cache(fresh: dict, species_moves: dict, previous,
                            tutor_moves, struct_fields=()) -> list[str]:
    """Bring forward what only the previous moves.json held when the cache is
    rebuilt from the headers. Mutates *fresh* / *species_moves*; returns
    plain-English notes.

    Carried: top-level keys the extractor does not produce; extra keys on a
    move or learnset entry; learnset entries the headers cannot express (a
    tutor move missing from *tutor_moves*, the project's own list, or an
    unknown method). NOT carried: a field of
    the move struct (*struct_fields*) the source no longer sets, or an entry
    the headers could hold but do not -- the headers are the authority
    for those, and resurrecting one would undo a hand edit.
    """
    notes: list[str] = []
    if not isinstance(previous, dict):
        return notes
    for key, val in previous.items():
        if key not in fresh and key != "species_moves":
            fresh[key] = val
    old_moves = previous.get("moves")
    if isinstance(old_moves, dict):
        for name, info in fresh.get("moves", {}).items():
            old = old_moves.get(name)
            if isinstance(old, dict) and isinstance(info, dict):
                for k, v in old.items():
                    if k not in struct_fields:
                        info.setdefault(k, v)
    old_sm = previous.get("species_moves")
    if not isinstance(old_sm, dict):
        return notes
    table = set(tutor_moves or ())
    kept = 0
    unsure: list[str] = []
    for sp, entries in old_sm.items():
        if not isinstance(entries, list):
            notes.append(f"{sp}: the previous learnset entry was not a list "
                         "and could not be carried over")
            continue
        new = species_moves.setdefault(sp, [])
        index = {(e.get("move"), str(e.get("method") or "").upper(),
                  str(e.get("value") if e.get("value") is not None else "")): e
                 for e in new if isinstance(e, dict)}
        for e in entries:
            if not isinstance(e, dict):
                continue
            method = str(e.get("method") or "").upper()
            key = (e.get("move"), method,
                   str(e.get("value") if e.get("value") is not None else ""))
            if key in index:
                for k, v in e.items():
                    index[key].setdefault(k, v)
                continue
            header_cannot_hold = (
                method not in _LEARN_METHODS
                or (method == "TUTOR" and table and e.get("move") not in table))
            if header_cannot_hold:
                new.append(dict(e))
                index[key] = new[-1]
                kept += 1
            elif method == "TUTOR" and not table:
                unsure.append(f"{sp} {e.get('move')}")
    if kept:
        notes.append(f"Kept {kept} learnset entr{'y' if kept == 1 else 'ies'} that "
                     "only the previous moves.json held (tutor moves outside "
                     "the tutor table, or methods the headers cannot store).")
    if unsure:
        notes.append("The project's list of tutor moves could not be read, so these "
                     "tutor moves from the previous moves.json were not kept "
                     "(they are not in tutor_learnsets.h): " + ", ".join(unsure))
    return notes


def read_number_defines(path: str, prefix: str) -> dict[str, int]:
    """``{NAME: number}`` of a constants header, for names with *prefix*."""
    from core.species_json import _read_text, read_species_ids
    return {k: v for k, v in read_species_ids(_read_text(path)).items()
            if k.startswith(prefix)}


def read_struct_fields(path: str, struct: str) -> set[str]:
    """Member names of ``struct <struct>`` in a header."""
    from core.species_json import _read_text, _strip_comments
    m = re.search(r"\bstruct\s+" + struct + r"\s*\{(.*?)\}\s*(?:__\w+.*?)?;",
                  _strip_comments(_read_text(path)), re.S)
    return set(re.findall(r"(\w+)\s*(?:\[[^\];]*\]\s*)*(?::\s*\w+\s*)?;",
                          m.group(1))) if m else set()


def _same_start(have, want, empty="ABILITY_NONE") -> bool:
    """Two slot lists that differ at most in empty slots at the end."""
    def cut(v):
        v = list(v or [])
        while v and v[-1] == empty:
            v.pop()
        return v
    return cut(have) == cut(want)


def _rows_equal(have, want) -> bool:
    """Evolution rows compared by what the source states; other keys a
    stored row carries do not count."""
    have, want = have or [], want or []
    return len(have) == len(want) and all(
        isinstance(h, dict) and all(str(h.get(k)) == str(v)
                                    for k, v in w.items())
        for h, w in zip(have, want))


def _clean_line(line: str) -> str:
    """Strip inline comments and whitespace."""
    line = re.sub(r"/\*.*?\*/", "", line)
    line = line.split("//")[0]
    return line.strip()


#: While set, caches are neither read from nor written to disk: a path in it
#: loads the given data, any other cache counts as missing.
_cached_in_memory: dict | None = None


@contextlib.contextmanager
def source_reading(cached: dict):
    """Run an extractor against the source files with *cached* (``{path:
    data}``) standing in for the JSON files. Nothing is written."""
    global _cached_in_memory
    before = _cached_in_memory
    _cached_in_memory = {os.path.normpath(p): d for p, d in cached.items()}
    try:
        yield
    finally:
        _cached_in_memory = before


def _load_json(path: str) -> dict | list | None:
    """Return parsed JSON data if the file exists and is valid, else None.

    The JSON files in ``src/data/`` are the source of truth for the tool's
    editable data model.  If one exists and parses, it is trusted.  Re-
    extraction from the C header only runs when the JSON is missing or
    corrupt.  Users who want to force re-extraction can delete the JSON
    file manually (Git panel → Discard for tracked files, or OS delete).
    """
    if _cached_in_memory is not None:
        return copy.deepcopy(_cached_in_memory.get(os.path.normpath(path)))
    abs_path = os.path.abspath(path)
    print(f"Reading {abs_path}")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            if data:
                return data
    except (FileNotFoundError, json.decoder.JSONDecodeError):
        pass
    return None


def _write_json(path: str, data: dict | list, min_entries: int = 1) -> bool:
    """Write JSON data and return ``True`` on success.

    ``min_entries`` defines the smallest acceptable number of entries.  If
    ``data`` is empty or contains fewer than this amount, a warning is
    logged and ``False`` is returned so callers can abort loading when
    parsing produced no results.

    Format matches upstream's ``src/data/*.json``:
      - ``indent=2`` (every upstream JSON uses 2-space indent).
      - ascii style MATCHES the existing file: a brand-new file defaults to
        escaped unicode (upstream ships ASCII-escaped, e.g. ``"POKé BALL"`` as
        a ``\\u`` escape — so a fresh extraction has no phantom diff vs an
        upstream checkout), but a project file that already stores literal
        UTF-8 keeps its literals so re-extraction never re-escapes / churns it.
    """

    if not data or len(data) < min_entries:
        print(
            f"Warning: refusing to write fewer than {min_entries} entries to {os.path.abspath(path)}"
        )
        return False
    if _cached_in_memory is not None:
        return True

    os.makedirs(os.path.dirname(path), exist_ok=True)
    # A file that exists but does not parse may hold the only copy of data
    # (a hand edit with one typo). Keep a verified copy before replacing it;
    # if no copy can be made, do not replace it.
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as _f:
                json.loads(_f.read() or "null")
        except (ValueError, UnicodeDecodeError):
            try:
                kept = _backup_unreadable_cache(path)
            except OSError as exc:
                print(f"Not replacing unreadable {os.path.abspath(path)}: "
                      f"no backup could be made ({exc})")
                return False
            print(f"{os.path.abspath(path)} could not be read; a copy was kept "
                  f"at {kept} before it was rebuilt")
        except OSError:
            pass
    # Default to upstream's escaped style; if the file already exists and holds
    # literal UTF-8, preserve that so we don't churn a project that diverged.
    ensure_ascii = True
    try:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as _f:
                ensure_ascii = _f.read().isascii()
    except OSError:
        pass
    # Render to string first, then byte-equality-guard the write so a
    # save that produces identical content doesn't dirty the file in git.
    text = json.dumps(data, indent=2, ensure_ascii=ensure_ascii)
    from core.file_io import write_text_if_changed
    if write_text_if_changed(path, text):
        print(f"Wrote {os.path.abspath(path)}")
    return True


def _read_header(util, *parts: str) -> list[str]:
    """Return preprocessed lines from a header or ``[]`` on failure."""

    try:
        root = util.repo_root()
    except Exception:
        root = util.repo_root()

    candidates = [os.path.join(root, *parts)]
    for path in candidates:
        abs_path = os.path.abspath(path)
        if not os.path.isfile(path):
            print(f"Missing header: {abs_path}")
            continue

        print(f"Reading {abs_path}")
        try:
            lines = preprocess_c_file(path, util.project_info)
            if lines:
                return lines
            print(f"Preprocess produced no output for {abs_path}; using raw file")
        except Exception as e:
            print(f"Preprocess failed for {abs_path}: {e}")
            print("Fallback parser engaged: parsing without header resolution.")

        try:
            with open(path, encoding="utf-8") as f:
                return f.readlines()
        except OSError as e:
            print(f"Unreadable header: {abs_path} ({e})")
    return []


def parse_species_names(root: str) -> dict[str, str]:
    """Return a mapping of species constants to display names."""
    path = os.path.join(root, "src", "data", "text", "species_names.h")
    if not os.path.isfile(path):
        print(f"Missing header: {os.path.abspath(path)}")
        return {}
    print(f"Reading {os.path.abspath(path)}")
    pattern = re.compile(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*_\(\"([^\"]+)\"\)")
    names: dict[str, str] = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            m = pattern.search(ln)
            if m:
                names[m.group(1)] = m.group(2)
    return names


def _parse_species_count(root: str) -> int:
    """Return ``NUM_SPECIES`` from ``constants/species.h`` or ``0`` on failure."""
    path = os.path.join(root, "include", "constants", "species.h")
    if not os.path.isfile(path):
        print(f"Missing header: {os.path.abspath(path)}")
        return 0
    print(f"Reading {os.path.abspath(path)}")
    defines: dict[str, str] = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.split("//")[0].strip()
            m = re.match(r"#define\s+(\w+)\s+(\S+)", ln)
            if m:
                defines[m.group(1)] = m.group(2)
    count = defines.get("NUM_SPECIES") or defines.get("SPECIES_COUNT")
    if not count:
        return 0

    def resolve(val: str) -> int | None:
        if val.isdigit():
            return int(val)
        if val in defines:
            return resolve(defines[val])
        m = re.match(r"\((\w+)\s*\+\s*(\d+)\)", val)
        if m:
            base = resolve(m.group(1))
            if base is not None:
                return base + int(m.group(2))
        return None

    result = resolve(count)
    return result if result is not None else 0


def parse_pokedex_texts(util) -> dict[str, str]:
    """Return a mapping of Pokédex text constants to their strings."""
    root = util.repo_root()
    files = [
        os.path.join(root, "src", "data", "pokemon", "pokedex_text_lg.h"),
        os.path.join(root, "src", "data", "pokemon", "pokedex_text_fr.h"),
    ]
    texts: dict[str, str] = {}
    pattern = re.compile(
        r"const\s+u8\s+(g\w+)\s*\[\]\s*=\s*_\(\s*((?:\".*?\"\s*)+)\);",
        re.S,
    )
    for path in files:
        if not os.path.isfile(path):
            continue
        print(f"Reading {os.path.abspath(path)}")
        with open(path, encoding="utf-8") as f:
            content = f.read()
        found = [(const, "".join(re.findall(
                     r'"([^"\\]*(?:\\.[^"\\]*)*)"', body, re.S)))
                 for const, body in pattern.findall(content)]
        found += revision_texts(content, game_revision(path)).items()
        for const, text in found:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            text = text.replace("\\n", "\n")
            texts[const] = text
    return texts


def parse_pokedex_entries(util) -> dict[str, dict]:
    """Parse ``pokedex_entries.h`` and return a mapping of species constants."""
    root = util.repo_root()
    lines = _read_header(
        util,
        "src",
        "data",
        "pokemon",
        "pokedex_entries.h",
    )
    if not lines:
        print("Missing file or empty read for pokedex entries")
    # collect valid species constants from species.h
    #
    # The value is never used here -- this set only answers "is this a real
    # species?" -- so it must not be part of the match. It used to require
    # `\s+(\d+)`, decimal digits, which silently excluded every species
    # PorySuite itself appends: those are written as
    # `#define SPECIES_FOO (NUM_SPECIES + 30)`, an expression. In the owner's
    # project that was 77 of 490 creatures, and every one of their Pokedex
    # entries was dropped whole -- no description symbol, no category, no
    # height, weight, scale or offset. The editor showed them blank while the
    # engine had real values.
    species_path = os.path.join(root, "include", "constants", "species.h")
    species_consts = set()
    if os.path.isfile(species_path):
        print(f"Reading {os.path.abspath(species_path)}")
        with open(species_path, encoding="utf-8") as f:
            for ln in f:
                m = re.match(r"#define\s+(SPECIES_[A-Z0-9_]+)\s+\S", ln)
                if m:
                    species_consts.add(m.group(1))

    text_strings = parse_pokedex_texts(util)

    entries: dict[str, dict] = {}
    current: str | None = None
    i = 0
    while i < len(lines):
        ln = _clean_line(lines[i])
        i += 1
        if not ln:
            continue
        m = re.match(r"\[(NATIONAL_DEX_[A-Z0-9_]+)\]\s*=", ln)
        if m:
            dex_const = m.group(1)
            rest = ln[m.end():].strip()
            while not rest and i < len(lines):
                rest = _clean_line(lines[i])
                i += 1
            if not rest.startswith("{"):
                current = None
                continue
            species_const = "SPECIES_" + dex_const[len("NATIONAL_DEX_"):]
            if species_const not in species_consts:
                current = None
                continue
            current = species_const
            entries[current] = {"dex_constant": dex_const}
            if rest != "{":
                ln = rest
            else:
                continue

        if current is None:
            continue

        if ln.startswith("}"):
            current = None
            continue

        if ln.startswith("."):
            entry = ln
            while not entry.rstrip().endswith(",") and i < len(lines):
                extra = _clean_line(lines[i])
                i += 1
                entry += " " + extra

            kv = re.match(r"\.(\w+)\s*=\s*(.*),", entry)
            if kv:
                key = kv.group(1)
                val = kv.group(2).strip()
                if key == "categoryName":
                    mcat = re.match(r'_\("(.*)"\)', val)
                    if mcat:
                        val = mcat.group(1)
                elif key in {
                    "height",
                    "weight",
                    "pokemonScale",
                    "pokemonOffset",
                    "trainerScale",
                    "trainerOffset",
                }:
                    try:
                        val = int(val)
                    except ValueError:
                        pass
                if key in {"description", "unusedDescription"}:
                    text = text_strings.get(val)
                    if text is not None:
                        entries[current][f"{key}Text"] = text
                entries[current][key] = val

    return entries




class SpeciesDataExtractor(PokemonDataExtractor):
    """
    Extracts Pokémon species data using the FireRed layout.
    """

    def __init__(
        self,
        project_info: dict,
        data_file: str = None,
        files: dict = None,
        rebuild_on_type_mismatch: bool | None = None,
    ):
        super().__init__(project_info, data_file, files)
        self._species_header_lines: list[str] | None = None
        if rebuild_on_type_mismatch is None:
            env = os.getenv("PORYSUITE_REBUILD_ON_TYPE_MISMATCH")
            rebuild_on_type_mismatch = bool(env and env != "0")
        self.rebuild_on_type_mismatch = rebuild_on_type_mismatch

    def reset_cache(self) -> None:
        """Clear the cached species_info.h lines so the next extraction re-reads from disk."""
        self._species_header_lines = None

    def _get_species_header_lines(self) -> list[str]:
        """Return cached ``species_info.h`` lines."""
        if self._species_header_lines is None:
            self._species_header_lines = _read_header(self.local_util, self.HEADER_FILE)
        return self._species_header_lines

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        def parse_types(val):
            return [t.strip() for t in val.strip("{}").split(",")]

        def parse_gender_ratio(val):
            if isinstance(val, int):
                return val

            # Strip optional numeric casts like ``(u8)``
            val = re.sub(r'^\([^\)]+\)\s*', '', str(val).strip())

            # ``PERCENT_FEMALE(x)`` or ``min(254, ((x * 255) / 100))``
            pf = re.search(r'PERCENT_FEMALE\(\s*([0-9.]+)\s*\)', val)
            if pf:
                return gender_ratio.from_percent(pf.group(1))

            mn = re.search(
                r'min\s*\(\s*254\s*,\s*\(\s*\(\s*([0-9.]+)\s*\*\s*255\s*\)\s*/\s*100\s*\)\s*\)',
                val,
            )
            if mn:
                return gender_ratio.from_percent(mn.group(1))

            if val == "MON_MALE":
                return 0
            if val == "MON_FEMALE":
                return 254
            if val == "MON_GENDERLESS":
                return 255

            return None

        def parse_egg_groups(val):
            return [eg.strip() for eg in val.strip("{}").split(",")]

        def parse_abilities(val):
            return [a.strip() for a in val.strip("{}").split(",")]

        def parse_species_name(val):
            return re.sub(r'_\("(.*)"\)', r'\1', val)

        def parse_category_name(val):
            return re.sub(r'_\("(.*)"\)', r'\1', val)

        def parse_description(val):
            return val.replace("\\n", "\n")

        def parse_flags(val):
            return [f.strip() for f in val.split(" | ")]

        def parse_pic_size(val):
            match = re.match(r'MON_COORDS_SIZE\((.*), (.*)\)', val)
            return match.groups()

        def parse_evolutions(val):
            if isinstance(val, str):
                evos = re.sub(r'\(const struct Evolution\[\]\)\s*\{\s*\{(.*)\},\s*\}', r'\1', val).strip()
                # Split on the row separator and the field separator allowing
                # ANY whitespace (including none). These used to be the literal
                # strings "}, {" and ", ", so a perfectly valid C row written
                # without a space after the comma — `{EVO_LEVEL,16,SPECIES_X}` —
                # did not split into three fields. It fell into the else branch
                # below and was stored as
                #   {"method": "EVO_LEVEL,16,SPECIES_X",
                #    "param": None, "targetSpecies": None}
                # which destroyed that species' evolution in the cache AND wrote
                # back as `{EVO_LEVEL,16,SPECIES_X, None, None}` — C that does
                # not compile. This project happens to use comma-space
                # throughout, but another user's does not have to.
                evos = re.split(r'\}\s*,\s*\{', evos)
                result = []
                for evo in evos:
                    evo = [part.strip() for part in re.split(r',\s*', evo.strip())]
                    method = evo[0].strip()
                    if len(evo) == 3:
                        try:
                            param = int(evo[1].strip())
                        except ValueError:
                            param = evo[1].strip()
                        target_species = evo[2].strip()
                        evo_dict = {
                            "method": method,
                            "param": param,
                            "targetSpecies": target_species,
                        }
                    else:
                        if method == "EVOLUTIONS_END" or not method:
                            continue
                        # Still unparseable after the tolerant split. Keep the
                        # old shape so nothing downstream changes, but say so —
                        # silently caching a row with no target used to surface
                        # much later as a build failure.
                        logging.warning(
                            "Unparseable gEvolutionTable row %r — stored "
                            "without a target; it will not build until fixed.",
                            evo)
                        evo_dict = {
                            "method": evo[0].strip(),
                            "param": None,
                            "targetSpecies": None,
                        }
                    result.append(evo_dict)
                return result
            return val

        def parse_conditionals(val):
            # Check if the value is a list or tuple
            if isinstance(val, list):
                value_list = val
            elif isinstance(val, tuple):
                value_list = list(val)
            else:
                value_list = [val]

            # Iterate through each value in the list
            for i in range(len(value_list)):
                # Check if the value is a string
                if not isinstance(value_list[i], str):
                    continue

                # Use regex to match conditional expressions
                matches = re.findall(r'(?:\b|\()\s*(.+?)\s+(.+?)\s+(.+?)\s+(\?)\s+(.+?)\s+(:)\s+(.+?)(?:\)|$)',
                                     value_list[i])

                # If there is a single match, extract the parameters
                if len(matches) == 1:
                    match = matches[0]
                    param1, condition, param2, _, true_value, _, false_value = match
                    to_add = 0
                    to_subtract = 0

                    # Check if there is a value to add or subtract
                    if value_list[i].split(" ")[-2] == "+":
                        to_add = int(value_list[i].split(" ")[-1])
                    elif value_list[i].split(" ")[-2] == "-":
                        to_subtract = int(value_list[i].split(" ")[-1])

                    # Create a dictionary of parameters
                    parameters = {
                        "param1": param1,
                        "condition": condition,
                        "param2": param2,
                        "true_value": true_value,
                        "false_value": false_value,
                        "to_add": to_add,
                        "to_subtract": to_subtract
                    }

                    # Update the value with the parameters
                    if isinstance(val, str):
                        val = parameters
                    else:
                        value_list[i] = parameters

            # Return the updated value
            if isinstance(val, list) or isinstance(val, tuple):
                return value_list
            return val

        # Dictionary of parsers
        parsers = {
            "types": parse_types,
            "genderRatio": parse_gender_ratio,
            "friendship": lambda val: 70 if val == "STANDARD_FRIENDSHIP" else val,
            "eggGroups": parse_egg_groups,
            "abilities": parse_abilities,
            "speciesName": parse_species_name,
            "categoryName": parse_category_name,
            "description": parse_description,
            "flags": parse_flags,
            "frontPicSize": parse_pic_size,
            "backPicSize": parse_pic_size,
            "frontPicSizeFemale": parse_pic_size,
            "backPicSizeFemale": parse_pic_size,
            "evolutions": parse_evolutions,
        }

        try:
            value = int(value)
        except ValueError:
            pass
        if key in parsers:
            value = parse_conditionals(parsers[key](value))

        return key, value

    HEADER_FILE = os.path.join("src", "data", "pokemon", "species_info.h")

    def _parse_gender_ratio(self, species: str) -> int | None:
        """Return the gender ratio for ``species`` directly from the header."""
        lines = self._get_species_header_lines()
        if not lines:
            return None
        current = None
        pattern = re.compile(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=")
        for ln in lines:
            ln = _clean_line(ln)
            m = pattern.match(ln)
            if m:
                current = m.group(1)
                continue
            if current == species and ".genderRatio" in ln:
                m2 = re.search(r"\.genderRatio\s*=\s*([^,]+)", ln)
                if m2:
                    _, val = self.parse_value_by_key("genderRatio", m2.group(1))
                    return val
        return None

    def _parse_header_data(self) -> dict:
        """Return species data parsed directly from ``species_info.h``."""
        lines = self._get_species_header_lines()
        if not lines:
            print("Missing file or empty read for species header")
        macro_defs: dict[str, dict] = {}
        species = {}
        current = None

        # Parse macro definitions like OLD_UNOWN_SPECIES_INFO
        i = 0
        while i < len(lines):
            raw = lines[i].rstrip()
            m = re.match(r"#define\s+(\w+)\s*\\", raw)
            if not m:
                i += 1
                continue
            macro_name = m.group(1)
            i += 1
            body_lines = []
            while i < len(lines):
                part = lines[i].rstrip()
                i += 1
                if part.endswith("\\"):
                    part = part[:-1]
                body_lines.append(_clean_line(part))
                if "}" in part:
                    break
            fields: dict[str, any] = {}
            for ln in body_lines:
                for kv in re.finditer(r"\.(\w+)\s*=\s*(\{[^}]*\}|[^,]+)", ln):
                    k, v = self.parse_value_by_key(kv.group(1), kv.group(2).strip())
                    fields[k] = v
            if fields:
                macro_defs[macro_name] = fields

        i = 0

        i = 0
        while i < len(lines):
            ln = _clean_line(lines[i])
            i += 1
            if not ln:                       # skip blanks / pure comments
                continue

            # start of a species entry
            m = re.match(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=", ln)
            if m:
                current_name = m.group(1)
                rest = ln[m.end():].strip()
                # advance through blank/comment lines to find opening brace
                while not rest and i < len(lines):
                    rest = _clean_line(lines[i])
                    i += 1
                macro_match = rest.rstrip(',')
                if macro_match in macro_defs:
                    species[current_name] = {"species_info": dict(macro_defs[macro_match]), "forms": {}}
                    current = None
                    continue
                if not rest.startswith("{"):
                    current = None
                    continue
                current = current_name
                species[current] = {"species_info": {}, "forms": {}}
                # consume anything after '{' on the same line
                if rest != "{":
                    ln = rest
                else:
                    continue

            if current is None:              # not inside a struct – keep scanning
                continue

            # closing brace ends the struct
            if ln.startswith("}"):
                current = None
                continue

            # key‑value line (may spill onto multiple lines)
            if ln.startswith("."):
                entry = ln
                while not entry.rstrip().endswith(",") and i < len(lines):
                    extra = _clean_line(lines[i])
                    i += 1
                    entry += " " + extra

                for kv in re.finditer(r"\.(\w+)\s*=\s*(\{[^}]*\}|[^,]+)", entry):
                    k, v = self.parse_value_by_key(kv.group(1), kv.group(2).strip())
                    species[current]["species_info"][k] = v

        self._has_block = {c for c, r in species.items() if r["species_info"]}
        self._ability_slots = {
            c: len(r["species_info"]["abilities"]) for c, r in species.items()
            if isinstance(r["species_info"].get("abilities"), list)}
        self._defaulted = {}

        # Parse evolutions.h for evolution data
        evo_lines = _read_header(
            self.local_util,
            "src",
            "data",
            "pokemon",
            "evolution.h",
        )
        i = 0
        while i < len(evo_lines):
            ln = _clean_line(evo_lines[i])
            i += 1
            if not ln or ln.startswith("const struct Evolution"):
                continue

            m = re.match(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*(.*)", ln)
            if not m:
                continue
            const = m.group(1)
            rest = m.group(2)
            while rest.count("{") > rest.count("}") and i < len(evo_lines):
                rest += " " + _clean_line(evo_lines[i])
                i += 1
            rest = rest.rstrip(",").strip()
            if rest and rest != "{}":
                value = rest.strip("{}")
                _, evos = self.parse_value_by_key("evolutions", value)
            else:
                evos = []
            species.setdefault(const, {"species_info": {}, "forms": {}})
            species[const]["species_info"]["evolutions"] = evos

        # Fallback: if no species were parsed (e.g., macro expansion not detected),
        # synthesize minimal entries from species_names.h so downstream tools have
        # a stable set. Also include SPECIES_EGG when present in headers.
        if not species:
            try:
                names = parse_species_names(self.local_util.repo_root())
                if names:
                    defaults = {"baseHP": 1, "types": ["TYPE_NORMAL", "TYPE_NONE"], "abilities": ["ABILITY_NONE", "ABILITY_NONE", "ABILITY_NONE"], "evolutions": []}
                    for const in names.keys():
                        species[const] = {"species_info": dict(defaults), "forms": {}}
                    # Add EGG if defined in headers (best-effort)
                    egg_const = "SPECIES_EGG"
                    if egg_const not in species:
                        species[egg_const] = {"species_info": dict(defaults), "forms": {}}
            except Exception:
                pass

        # Load species names and validate count
        names = parse_species_names(self.local_util.repo_root())
        expected_count = _parse_species_count(self.local_util.repo_root())
        if expected_count and len(names) != expected_count:
            msg = (
                f"Warning: expected {expected_count} species names but parsed {len(names)}."
            )
            print(msg)
            self.messages.append(msg)
            expected_count = len(names)

        for const, info in species.items():
            if const in names:
                info["species_info"]["speciesName"] = names[const]

        # Preserve species names for quick lookup
        for const, info in species.items():
            if const in names:
                info["name"] = names[const]
                for form in info.get("forms", {}).values():
                    form["name"] = names[const]

        # ── Relocate alternate forms under their base species ──
        # A form parses as a top-level [SPECIES_X_FORM] entry (it has its own
        # gSpeciesInfo block), but belongs under its base's "forms" so the UI
        # shows it as a child row, not a standalone species. Done after names
        # are assigned (the form keeps its in-game speciesName) but before the
        # standalone validation below (so forms are excluded from it). Read raw
        # (not preprocessed) so the SPECIES_* member names survive.
        _fst_path = os.path.join(self.local_util.repo_root(), "src", "data",
                                 "pokemon", "form_species_tables.h")
        if os.path.isfile(_fst_path):
            try:
                with open(_fst_path, encoding="utf-8") as _f:
                    _fst_text = _f.read()
            except Exception:
                _fst_text = ""
            for _tm in re.finditer(r"\{([^}]*)\}", _fst_text):
                _members = [s for s in re.findall(r"\bSPECIES_\w+", _tm.group(1))
                            if not s.endswith("_END")]
                if len(_members) < 2 or _members[0] not in species:
                    continue
                _base = _members[0]
                _base_prefix = _base + "_"
                for _fc in _members[1:]:
                    if _fc == _base or _fc not in species:
                        continue
                    if _fc.startswith(_base_prefix):
                        # A created form-species (SPECIES_<BASE>_<SUFFIX>) has no
                        # standalone dex slot — relocate it under the base.
                        _rec = species.pop(_fc)
                        _rec["name"] = _fc[len("SPECIES_"):]  # distinguishing UI label
                        species[_base]["forms"][_fc] = _rec
                    else:
                        # A LINKED existing mon keeps its own top-level dex entry —
                        # only REFERENCE it under the base's forms so the form
                        # dropdown lists it (don't pop it out of the dex).
                        species[_base]["forms"][_fc] = {
                            "species_info": species[_fc].get("species_info", {}),
                            "name": _fc[len("SPECIES_"):],
                            "linked": True,
                        }

        defaults = {
            "baseHP": 1,
            "types": ["TYPE_NORMAL", "TYPE_NONE"],
            "abilities": ["ABILITY_NONE", "ABILITY_NONE", "ABILITY_NONE"],
        }
        # Innate abilities live ONLY in innate_abilities.h (not species_info.h),
        # so read them back here — otherwise every extract wipes them to NONE.
        innate_map = _parse_innate_abilities(self.local_util.repo_root())

        valid = {}
        defaulted = 0
        for name, info in species.items():
            si = info.get("species_info", {})
            missing = [f for f in defaults if f not in si or si[f] is None]
            if missing:
                for f in missing:
                    val = defaults[f]
                    si[f] = list(val) if isinstance(val, list) else val
                self.messages.append(f"Defaulted {name}: missing {', '.join(missing)}")
                self._defaulted[name] = missing
                defaulted += 1

            if "evolutions" not in si or si["evolutions"] is None:
                si["evolutions"] = []

            # Ensure types has two entries
            if isinstance(si.get("types"), list):
                while len(si["types"]) < len(defaults["types"]):
                    si["types"].append(defaults["types"][len(si["types"])])

            # Ensure abilities has three entries
            if isinstance(si.get("abilities"), list):
                while len(si["abilities"]) < len(defaults["abilities"]):
                    si["abilities"].append(defaults["abilities"][len(si["abilities"])])

            # Innate abilities (ability port) — extra passives beyond the main
            # ability. These live ONLY in innate_abilities.h, so restore them
            # from there (authoritative): without this a re-extract dropped every
            # innate to NONE and the next save wrote an empty gSpeciesInnates.
            # A species with a header row takes it; one without keeps whatever
            # it had (normally none). Padded to at least 3 slots; a project
            # with more NUM_INNATE_SLOTS keeps slot 4 and up.
            header_innates = innate_map.get(name)
            if header_innates is not None:
                si["innates"] = header_innates
            elif not isinstance(si.get("innates"), list):
                si["innates"] = ["ABILITY_NONE", "ABILITY_NONE", "ABILITY_NONE"]
            si["innates"] = _pad_innates(si["innates"])

            valid[name] = info

        # Merge Pokédex information so each species has a number and constant
        dex_ext = PokedexDataExtractor(self.project_info, "pokedex.json")
        dex_data = dex_ext.extract_data() or {}
        dex_entries = dex_data.get("national_dex", [])

        for entry in dex_entries:
            sp = entry.get("species")
            if sp in valid:
                valid[sp]["dex_num"] = entry.get("dex_num")
                valid[sp]["dex_constant"] = entry.get("dex_constant")

        missing_from_dex = []
        for name in valid:
            if "dex_num" not in valid[name]:
                missing_from_dex.append(name)
                valid[name]["dex_num"] = None
                valid[name]["dex_constant"] = None
        for sp in missing_from_dex:
            print(f"Warning: {sp} missing from Pokédex list")

        # Merge detailed Pokédex info from pokedex_entries.h
        dex_details = parse_pokedex_entries(self.local_util)
        for sp, info in dex_details.items():
            if sp in valid:
                valid[sp]["pokedex"] = info

        # Mirror categoryName and description from pokedex into species_info
        # so that parse_to_c_code can write them back to headers and the UI
        # sees them as "owned" values rather than fallback-only values.
        for sp, sp_data in valid.items():
            si = sp_data.get("species_info")
            pdex = sp_data.get("pokedex")
            if si is None or pdex is None:
                continue
            if not si.get("categoryName") and pdex.get("categoryName"):
                si["categoryName"] = pdex["categoryName"]
            if not si.get("description") and pdex.get("descriptionText"):
                si["description"] = pdex["descriptionText"]

        if expected_count and len(valid) != expected_count + 1:
            msg = (
                f"Warning: expected {expected_count + 1} species but parsed {len(valid)}."
            )
            print(msg)
            self.messages.append(msg)
            expected_count = len(valid) - 1

        print(f"Loaded {len(valid)} species [OK] (defaulted {defaulted})")
        return valid

    def _current(self, cached):
        root = self.local_util.repo_root()
        self._innates = _parse_innate_abilities(root)
        self._struct = read_struct_fields(
            os.path.join(root, "include", "pokemon.h"), "SpeciesInfo")
        data = self.extract_data()      # adds forms the cache lacks
        header = self._parse_header_data()
        for const, rec in header.items():
            if const not in data:
                data[const] = rec
                continue
            self._follow_source(const, data[const], rec)
            forms = data[const].get("forms") or {}
            for form, frec in (rec.get("forms") or {}).items():
                self._follow_source(form, forms[form], frec, is_form=True)
        return data

    def _follow_source(self, const, have, source, is_form=False):
        """Bring one species record up to date with the source's reading."""
        si = have.setdefault("species_info", {})
        new = source.get("species_info") or {}
        guessed = self._defaulted.get(const, ())
        for key, value in new.items():
            if value is None or key in guessed or key == "innates":
                continue
            old = si.get(key)
            if key == "abilities" and isinstance(value, list):
                # Slots past the ones the source writes are only in the cache.
                n = self._ability_slots.get(const, len(value))
                old = list(old or [])
                if not _same_start(old[:n], value[:n]):
                    si[key] = value[:n] + old[n:]
            elif key == "evolutions":
                if not _rows_equal(old, value):
                    si[key] = value
            elif str(old) != str(value):
                si[key] = value
        if self._innates and not _same_start(si.get("innates"),
                                             self._innates.get(const)):
            si["innates"] = _pad_innates(self._innates.get(const) or [])
        if const in self._has_block:
            for key in [k for k in si if k in self._struct and k not in new
                        and si[k] not in (None, 0, "0", "FALSE", "NULL")]:
                del si[key]             # the source no longer sets it
        for key in () if is_form else ("name", "dex_num", "dex_constant",
                                       "pokedex"):
            if source.get(key) is not None and have.get(key) != source[key]:
                have[key] = source[key]

    def extract_data(self) -> dict:
        self.messages = []
        json_path = os.path.join(self.local_util.repo_root(), "src", "data", self.DATA_FILE)
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")

        data = _load_json(json_path)
        if data is not None:
            header = self._parse_header_data()
            fixed_ratios = 0
            fixed_types = 0
            for sp, info in data.items():
                si = info.get("species_info", {})
                header_si = header.get(sp, {}).get("species_info", {})

                cached_ratio = si.get("genderRatio")
                header_ratio = header_si.get("genderRatio")
                if header_ratio is None:
                    header_ratio = self._parse_gender_ratio(sp)
                if header_ratio is not None and header_ratio != cached_ratio:
                    si["genderRatio"] = header_ratio
                    fixed_ratios += 1

                cached_types = si.get("types") or []
                header_types = header_si.get("types")
                if header_types and (
                    cached_types != header_types
                    or any(t == "TYPE_NONE" for t in cached_types)
                ):
                    si["types"] = header_types
                    fixed_types += 1

            # Merge engine-parsed alternate forms into the cached data, and drop
            # any form-const that leaked in as a top-level species. The engine's
            # form_species_tables.h is the source of truth for what is a form, so
            # forms appear even when the cached species.json predates them. Uses
            # setdefault so a form the user already saved (with edits) wins over
            # the freshly-parsed engine copy.
            _form_members = set()
            for _sp, _hinfo in header.items():
                _hforms = _hinfo.get("forms") or {}
                if not _hforms:
                    continue
                # A LINKED member is an existing species that keeps its own
                # dex entry: it is only referenced under the base, never a
                # leaked form, so it must not be dropped from the top level.
                _form_members.update(_fc for _fc, _frec in _hforms.items()
                                     if not (isinstance(_frec, dict)
                                             and _frec.get("linked")))
                _base = data.get(_sp)
                if _base is not None:
                    _base.setdefault("forms", {})
                    for _fc, _frec in _hforms.items():
                        _base["forms"].setdefault(_fc, _frec)
            for _fc in _form_members:
                if _fc in data:        # a form leaked in as a top-level species
                    data.pop(_fc, None)

            if fixed_types and self.rebuild_on_type_mismatch:
                print("Rebuilding species caches due to type mismatches…")
                _write_json(json_path, header, len(header))
                print(f"Loaded {len(header)} species [OK]")
                return header

            if fixed_ratios or fixed_types:
                _write_json(json_path, data, len(data))
                if fixed_ratios:
                    print(f"Fixed {fixed_ratios} gender ratios")
                if fixed_types:
                    print(f"Fixed {fixed_types} type mismatches")
            print(f"Loaded {len(data)} species [OK]")
            return data

        data = self._parse_header_data()
        min_count = len(data) if data else 1

        # Preserve user-edited fields (categoryName, description, speciesName)
        # that live in the JSON but may not exist in species_info.h yet.
        # The header extractor can't read these if parse_to_c_code hasn't
        # inserted them, so we carry them over from the stale JSON cache.
        _PRESERVE_KEYS = ("categoryName", "description", "speciesName")
        try:
            with open(json_path, encoding="utf-8") as _jf:
                stale_json = json.load(_jf)
            if isinstance(stale_json, dict):
                for sp, sp_data in stale_json.items():
                    if sp not in data:
                        continue
                    stale_si = sp_data.get("species_info", {})
                    fresh_si = data[sp].get("species_info", {})
                    for k in _PRESERVE_KEYS:
                        stale_val = stale_si.get(k)
                        fresh_val = fresh_si.get(k)
                        # Only carry over if stale JSON has a value and header doesn't
                        if stale_val and not fresh_val:
                            fresh_si[k] = stale_val
        except Exception:
            pass

        if not _write_json(json_path, data, min_count):
            print("Aborting species load.")
            return data
        for msg in self.messages:
            print(msg)
        return data


class SpeciesGraphicsDataExtractor(PokemonDataExtractor):
    """
    A class used to extract species graphics data from the source files.
    """

    def _current(self, cached):
        with source_reading({}):
            for symbol, entry in self.extract_data().items():
                cached.setdefault(symbol, {}).update(entry)
        return cached

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    def extract_data(self) -> dict:
        self.messages = []
        json_path = os.path.join(
            self.local_util.repo_root(), "src", "data", self.DATA_FILE
        )
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")

        header = os.path.join(
            self.local_util.repo_root(), "src", "data", "graphics", "pokemon.h"
        )
        data = _load_json(json_path)
        if data is not None:
            print(f"Loaded {len(data)} species graphics [OK]")
            return data

        # Fallback: parse graphics header for sprite paths
        if not os.path.isfile(header):
            print("Missing file or empty read for graphics header")
            return {}

        pattern = re.compile(
            r"g[A-Za-z0-9_]+\[\]\s*=\s*INCBIN_U\w+\(\"([^\"]+)\"\)" 
        )
        graphics: dict[str, dict] = {}
        with open(header, encoding="utf-8") as f:
            for ln in f:
                m = pattern.search(ln)
                if not m:
                    continue
                path = m.group(1)
                png = (
                    path.replace(".4bpp.lz", ".png")
                    .replace(".4bpp", ".png")
                    .replace(".1bpp", ".png")
                    .replace(".gbapal.lz", ".pal")
                )
                const = re.search(r"\b(\w+)\[\]", ln)
                if const:
                    graphics[const.group(1)] = {"png": png}

        if not _write_json(json_path, graphics, 1):
            print("Aborting species graphics load.")
            return graphics

        print(f"Loaded {len(graphics)} species graphics [OK]")
        return graphics


class AbilitiesDataExtractor(PokemonDataExtractor):
    """
    A class used to extract abilities data from the source files.
    """

    def _current(self, cached):
        return self.extract_data()

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    def extract_data(self) -> dict:
        self.messages = []
        json_path = os.path.join(
            self.local_util.repo_root(), "src", "data", self.DATA_FILE
        )
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")

        # Search for a header defining abilities
        header = _find_abilities_header(self.local_util.repo_root())
        data = _load_json(json_path)
        if data is not None:
            # abilities.json is a cache of the header. An ability added to the
            # engine after the cache was built (by hand, by another tool, or by
            # a patch) would otherwise never reach the species editor's ability
            # lists — and the Abilities tab's save, which rewrites abilities.h
            # from this dict, would then DELETE its constant. Add any header
            # constant the cache is missing; existing entries are untouched.
            header_abs = self._parse_header(header) if header else {}
            added = [c for c in header_abs if c not in data]
            for const in added:
                data[const] = header_abs[const]
            for const, entry in header_abs.items():
                if isinstance(data[const], dict):
                    data[const]["id"] = entry["id"]
            # Enrich with display names + descriptions from text file
            self._enrich_abilities(data)
            if added:
                _log.info("abilities.json was missing %d header abilit%s (%s) — added",
                          len(added), "y" if len(added) == 1 else "ies", ", ".join(added))
                _write_json(json_path, data, 1)
            print(f"Loaded {len(data)} abilities [OK]")
            return data
        if not header:
            print("Failed to locate abilities header for rebuild")
            return {}

        abilities = self._parse_header(header)

        # Enrich with display names + descriptions from text file
        self._enrich_abilities(abilities)

        if not _write_json(json_path, abilities, 1):
            print("Aborting abilities load.")
            return abilities

        print(f"Loaded {len(abilities)} abilities [OK]")
        return abilities

    @staticmethod
    def _parse_header(header: str) -> dict:
        """``#define ABILITY_X <id>`` lines → ``{ABILITY_X: {"name": "X", "id": id}}``,
        in header order. ``ABILITIES_COUNT`` is not an ability and does not match."""
        abilities: dict = {}
        pattern = re.compile(r"^\s*#define\s+(ABILITY_[A-Z0-9_]+)\s+(\d+)")
        try:
            with open(header, encoding="utf-8") as f:
                lines = f.readlines()
        except OSError:
            return abilities
        for ln in lines:
            m = pattern.match(ln)
            if m:
                const, ident = m.groups()
                abilities[const] = {"name": const[len("ABILITY_"):], "id": int(ident)}
        return abilities

    def _enrich_abilities(self, abilities: dict) -> None:
        """Parse display names and descriptions from src/data/text/abilities.h."""
        root = self.local_util.repo_root()
        text_path = os.path.join(root, "src", "data", "text", "abilities.h")
        if not os.path.isfile(text_path):
            return
        try:
            with open(text_path, encoding="utf-8") as f:
                content = f.read()
        except OSError:
            return

        # Parse display names:  [ABILITY_XXX] = _("Display Name"),
        name_rx = re.compile(
            r'\[(ABILITY_[A-Z0-9_]+)\]\s*=\s*_\("([^"]*)"\)',
        )
        # Parse descriptions:  static const u8 sXxxDescription[] = _("...");
        desc_var_rx = re.compile(
            r'static\s+const\s+u8\s+(s\w+Description)\[\]\s*=\s*_\("([^"]*)"\)\s*;'
        )
        # Parse pointer table:  [ABILITY_XXX] = sXxxDescription,
        desc_ptr_rx = re.compile(
            r'\[(ABILITY_[A-Z0-9_]+)\]\s*=\s*(s\w+Description)\s*,'
        )

        # Build variable→text mapping from description strings
        desc_vars: dict[str, str] = {}
        for m in desc_var_rx.finditer(content):
            desc_vars[m.group(1)] = m.group(2)

        # Map ABILITY_* constant → description via pointer table
        desc_map: dict[str, str] = {}
        for m in desc_ptr_rx.finditer(content):
            const, var = m.group(1), m.group(2)
            if var in desc_vars:
                desc_map[const] = desc_vars[var]

        # Find where the gAbilityNames array starts so we only match
        # names inside it (not descriptions above)
        names_start = content.find("gAbilityNames")

        for m in name_rx.finditer(content, names_start if names_start >= 0 else 0):
            const, display_name = m.group(1), m.group(2)
            if const in abilities:
                abilities[const]["display_name"] = display_name

        for const, desc in desc_map.items():
            if const in abilities:
                abilities[const]["description"] = desc


class ItemsDataExtractor(PokemonDataExtractor):
    """Extract item data for FireRed projects."""

    HEADER_CANDIDATES = [
        os.path.join("src", "data", "items.h"),
        os.path.join("src", "data", "graphics", "items.h"),
    ]

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    def extract_data(self) -> dict | None:
        """Load items from JSON or rebuild them from a header file."""

        self.messages = []
        self.items_order = []

        json_path = self.get_data_file_path()
        data = _load_json(json_path)
        if isinstance(data, dict) and data:
            print(f"Loaded {len(data)} items [OK]")
            self.items_order = list(data.keys())
            return data

        items, order, header_used = self._parse_items_header()
        if not items:
            header_rel = header_used or self.HEADER_CANDIDATES[0]
            header_path = os.path.join(self.local_util.repo_root(), header_rel)
            print(
                f"Warning: {os.path.abspath(header_path)} missing or unreadable; no item entries found; no item data loaded"
            )
            return None

        payload = dict(items)
        if _write_json(json_path, payload, min_entries=len(payload)):
            origin = os.path.normpath(header_used or self.HEADER_CANDIDATES[0])
            print(f"Rebuilt {len(payload)} items from {origin}")
        self.items_order = order
        return payload

    def _candidate_headers(self) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        file_entry = self.FILES.get("ITEMS_H") if isinstance(getattr(self, "FILES", None), dict) else None
        if isinstance(file_entry, dict):
            original = file_entry.get("original")
            if original:
                norm = os.path.normpath(original)
                ordered.append(norm)
                seen.add(norm)
        for rel in self.HEADER_CANDIDATES:
            norm = os.path.normpath(rel)
            if norm not in seen:
                ordered.append(norm)
                seen.add(norm)
        return ordered

    @staticmethod
    def _extract_english(name_expr: str) -> str:
        name_expr = name_expr.strip()
        if name_expr.startswith('_("') and name_expr.endswith('")'):
            return name_expr[3:-2]
        if name_expr.startswith('"') and name_expr.endswith('"'):
            return name_expr[1:-1]
        return name_expr

    def _parse_items_header(
        self,
    ) -> tuple[OrderedDict[str, dict], list[str], str | None]:
        for rel in self._candidate_headers():
            lines = _read_header(self.local_util, rel)
            if not lines:
                continue

            text = "\n".join(lines)
            items = OrderedDict()
            order: list[str] = []
            start_pattern = re.compile(r"\[(ITEM_[A-Z0-9_]+)\]\s*=\s*\{", re.M)

            pos = 0
            length = len(text)
            while True:
                match = start_pattern.search(text, pos)
                if not match:
                    break
                const = match.group(1)
                body_start = match.end()
                brace_depth = 1
                idx = body_start
                in_string = False
                in_char = False
                in_line_comment = False
                in_block_comment = False

                while idx < length and brace_depth > 0:
                    ch = text[idx]
                    if in_line_comment:
                        if ch == "\n":
                            in_line_comment = False
                        idx += 1
                        continue
                    if in_block_comment:
                        if ch == "*" and idx + 1 < length and text[idx + 1] == "/":
                            in_block_comment = False
                            idx += 2
                        else:
                            idx += 1
                        continue
                    if in_string:
                        if ch == "\\" and idx + 1 < length:
                            idx += 2
                            continue
                        if ch == '"':
                            in_string = False
                        idx += 1
                        continue
                    if in_char:
                        if ch == "\\" and idx + 1 < length:
                            idx += 2
                            continue
                        if ch == "'":
                            in_char = False
                        idx += 1
                        continue
                    if ch == "/" and idx + 1 < length:
                        nxt = text[idx + 1]
                        if nxt == "/":
                            in_line_comment = True
                            idx += 2
                            continue
                        if nxt == "*":
                            in_block_comment = True
                            idx += 2
                            continue
                    if ch == '"':
                        in_string = True
                        idx += 1
                        continue
                    if ch == "'":
                        in_char = True
                        idx += 1
                        continue
                    if ch == "{":
                        brace_depth += 1
                    elif ch == "}":
                        brace_depth -= 1
                    idx += 1

                if brace_depth != 0:
                    pos = match.end()
                    continue

                block = text[body_start: idx - 1]
                pos = idx

                fields: dict[str, str] = {}
                current_key: str | None = None
                fragments: list[str] = []

                for raw in block.splitlines():
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    if stripped.startswith('.') and '=' in stripped:
                        if current_key is not None:
                            value = ''.join(fragments).strip().rstrip(',') if fragments else ''
                            fields[current_key] = value
                            fragments.clear()
                        key, rest = stripped.split('=', 1)
                        current_key = key.strip().lstrip('.')
                        fragments.append(rest.strip())
                    elif current_key is not None:
                        fragments.append(' ' + stripped)

                if current_key is not None:
                    value = ''.join(fragments).strip().rstrip(',') if fragments else ''
                    fields[current_key] = value

                items[const] = fields if fields else {}
                order.append(const)

            if items:
                self.header_used = rel
                return items, order, rel

        return OrderedDict(), [], None
      
      
class TrainersDataExtractor(PokemonDataExtractor):
    """Extract trainer data from FireRed’s src/data/trainers.h."""

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    HEADER_FILE = os.path.join("src", "data", "trainers.h")

    def extract_data(self) -> dict:
        self.messages = []
        # 1. try cached JSON
        root = self.local_util.repo_root()
        json_path = os.path.join(root, "src", "data", self.DATA_FILE)
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")
        header_abs = os.path.join(root, self.HEADER_FILE)
        data = _load_json(json_path)
        if data is not None:
            return data

        # 2. parse the header
        lines = _read_header(self.local_util, self.HEADER_FILE)
        trainers: dict[str, dict] = {}
        current: str | None = None

        i = 0
        while i < len(lines):
            ln = _clean_line(lines[i])
            i += 1
            if not ln:
                continue

            # start of a trainer definition
            m = re.match(r"\[(TRAINER_[A-Z0-9_]+)\]\s*=\s*{", ln)
            if m:
                current = m.group(1)
                trainers[current] = {}
                continue

            if current is None:              # not inside a struct
                continue

            # end of struct
            if ln.startswith("}"):
                current = None
                awaiting_brace = False
                continue

            # key/value (may span multiple lines)
            if ln.startswith("."):
                entry = ln
                while not entry.rstrip().endswith(",") and i < len(lines):
                    extra = _clean_line(lines[i])
                    i += 1
                    entry += " " + extra

                kv = re.match(r"\.(\w+)\s*=\s*(.*),", entry)
                if kv:
                    k, v = self.parse_value_by_key(kv.group(1), kv.group(2).strip())
                    trainers[current][k] = v

        # 3. cache and return
        if not _write_json(json_path, trainers, 1):
            print("Aborting trainers load.")
            return trainers
        for msg in self.messages:
            print(msg)
        print(f"Loaded {len(trainers)} trainers [OK]")
        return trainers


class PokemonConstantsExtractor(PokemonDataExtractor):
    """
    A class used to extract game constants from the source files.
    """

    def _current(self, cached):
        return self.extract_data()

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    @staticmethod
    def __parse_data(name: str, value, description: str) -> dict:
        return {
            "name": name,
            "value": value,
            "description": description
        }

    def should_extract(self) -> bool:
        """Return ``True`` when ``constants.json`` should be rebuilt."""
        if super().should_extract():
            return True

        path = os.path.join(
            self.local_util.repo_root(), "src", "data", self.DATA_FILE
        )
        header = os.path.join(
            self.local_util.repo_root(), "include", "constants", "pokemon.h"
        )
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f) or {}
            missing_keys = any(
                key not in data
                for key in ("types", "evolution_types", "egg_groups", "growth_rates")
            )
            if missing_keys:
                return True
            # DYNAMIC: rebuild whenever the source header (which defines every TYPE_*/EVO_*/EGG_GROUP_*/GROWTH_*)
            # is newer than the cached constants.json. Without this, a project that ADDS a type (e.g. TYPE_FAIRY)
            # keeps showing the stale cached list forever, because all four keys are still "present".
            if os.path.isfile(header) and os.path.getmtime(header) > os.path.getmtime(path):
                return True
            return False
        except (FileNotFoundError, json.JSONDecodeError):
            return True

    def extract_data(self) -> dict:
        self.messages = []
        path = os.path.join(
            self.local_util.repo_root(), "src", "data", self.DATA_FILE
        )
        header = os.path.join(
            self.local_util.repo_root(), "include", "constants", "pokemon.h"
        )
        data = _load_json(path) or {}
        # DYNAMIC types: ALWAYS re-parse from include/constants/pokemon.h when it exists, so a project's custom
        # types (e.g. TYPE_FAIRY) are picked up automatically instead of being frozen in a stale cached types block
        # in constants.json. The old short-circuit returned the cached JSON whenever it already had a types block,
        # which meant new types were never seen. Only fall back to the cache when the source header is missing.
        if not os.path.isfile(header):
            if data.get("types"):
                print(f"Loaded {len(data['types'])} types [OK] (cached; header missing)")
            else:
                print(f"Missing header: {os.path.abspath(header)}")
            return data

        print(f"Reading {os.path.abspath(header)}")
        # Every #define in the header, so a constant defined through another
        # one (`#define TYPE_X NUMBER_OF_MON_TYPES`, `(TYPE_Y + 1)`) resolves
        # to its number instead of being dropped.
        defines: dict[str, str] = {}
        define_re = re.compile(r"^#define\s+([A-Za-z_]\w*)\s+(.+)$")
        with open(header, encoding="utf-8") as f:
            for ln in f:
                m = define_re.match(_clean_line(ln))
                if m:
                    defines.setdefault(m.group(1), m.group(2).strip())

        def _resolve(expr: str, depth: int = 0):
            expr = expr.strip()
            while expr.startswith("(") and expr.endswith(")"):
                expr = expr[1:-1].strip()
            if re.fullmatch(r"\d+", expr):
                return int(expr)
            if re.fullmatch(r"0[xX][0-9A-Fa-f]+", expr):
                return int(expr, 16)
            if depth > 16:
                return None
            if expr in defines:
                return _resolve(defines[expr], depth + 1)
            m = re.fullmatch(r"(.+?)\s*([+-])\s*(.+)", expr)
            if m:
                lhs, rhs = _resolve(m.group(1), depth + 1), _resolve(m.group(3), depth + 1)
                if lhs is not None and rhs is not None:
                    return lhs + rhs if m.group(2) == "+" else lhs - rhs
            return None

        def _family(prefix: str, cache_key: str) -> dict[str, dict]:
            """Constants of one family, in header order. A cached entry's
            other fields are kept (only ``value`` comes from the header, and
            ``name`` when the entry had none); a constant whose value cannot
            be resolved keeps its cached entry rather than vanishing."""
            old = data.get(cache_key) if isinstance(data.get(cache_key), dict) else {}
            out: dict[str, dict] = {}
            for const, expr in defines.items():
                if not re.fullmatch(prefix + r"[A-Z0-9_]+", const):
                    continue
                value = _resolve(expr)
                prev = old.get(const) if isinstance(old.get(const), dict) else None
                if value is None:
                    if prev is not None:
                        out[const] = prev
                    continue
                name = const[len(prefix):].title().replace("_", " ")
                entry = dict(prev) if prev is not None else {"name": name}
                entry.setdefault("name", name)
                entry["value"] = value
                out[const] = entry
            return out

        types = _family("TYPE_", "types")
        evolutions = _family("EVO_", "evolution_types")
        egg_groups = _family("EGG_GROUP_", "egg_groups")
        growth_rates = _family("GROWTH_", "growth_rates")
        if types or evolutions or egg_groups or growth_rates:
            if types:
                data["types"] = types
            if evolutions:
                data["evolution_types"] = evolutions
            if egg_groups:
                data["egg_groups"] = egg_groups
            if growth_rates:
                data["growth_rates"] = growth_rates
            _write_json(path, data, 1)
            if types:
                print(f"Loaded {len(types)} types [OK]")
            if evolutions:
                print(f"Loaded {len(evolutions)} evolution types [OK]")
            if egg_groups:
                print(f"Loaded {len(egg_groups)} egg groups [OK]")
            if growth_rates:
                print(f"Loaded {len(growth_rates)} growth rates [OK]")
        return data


class StartersDataExtractor(PokemonDataExtractor):
    """
    A class used to extract starter Pokémon data from the source files.
    """

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    HEADER_FILE = os.path.join("src", "field_specials.c")

    def extract_data(self) -> list | None:
        self.messages = []
        json_path = os.path.join(
            self.local_util.repo_root(), "src", "data", self.DATA_FILE
        )
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")
        data = _load_json(json_path)
        if data is not None:
            print(f"Loaded {len(data)} starters [OK]")
            return data

        lines = _read_header(self.local_util, self.HEADER_FILE)
        starters: list[dict] = []

        file_text = "\n".join(_clean_line(ln) for ln in lines)
        pattern = re.compile(
            r"(?:s?Starter(?:Mons|Species))\s*\[\s*\]\s*=\s*{\s*([^}]*)\s*}\s*;\s*(?://.*)?",
            re.S,
        )
        match = pattern.search(file_text)
        species_list: list[str] = []
        if match:
            species_text = match.group(1)
            species_list = re.findall(r"SPECIES_[A-Z0-9_]+", species_text)

        for sp in species_list:
            starters.append(
                {
                    "species": sp,
                    "level": 5,
                    "item": "ITEM_NONE",
                    "custom_move": "MOVE_NONE",
                    "shiny_chance": 0.0,
                    "ball_item": None,
                }
            )

        battle_lines = _read_header(self.local_util, "src", "battle_setup.c")
        battle_text = "\n".join(_clean_line(ln) for ln in battle_lines)
        func = re.search(r"CB2_GiveStarter\(void\)(.*?)}", battle_text, re.S)
        if func:
            body = func.group(1)
            cases = re.findall(r"case\s+\d+\s*:\s*(.*?)break\s*;", body, re.S)
            for idx, block in enumerate(cases):
                if idx >= len(starters):
                    break
                m = re.search(
                    r"ScriptGiveMon\s*\(\s*starterMon\s*,\s*(\d+)\s*,\s*([A-Za-z0-9_]+)",
                    block,
                )
                if m:
                    starters[idx]["level"] = int(m.group(1))
                    starters[idx]["item"] = m.group(2)
                m3 = re.search(
                    r"GiveMoveToMon\s*\([^,]*,\s*([A-Za-z0-9_]+)\s*\)",
                    block,
                )
                if m3:
                    starters[idx]["custom_move"] = m3.group(1)

                # Shiny chance — marker comment written by the codegen.
                m_shiny = re.search(
                    r"//\s*PORYSUITE_SHINY_CHANCE:\s*([\d.]+)", block)
                if m_shiny:
                    try:
                        starters[idx]["shiny_chance"] = float(m_shiny.group(1))
                    except ValueError:
                        pass

                # Ball item — marker comment written by the codegen.
                m_ball = re.search(
                    r"//\s*PORYSUITE_BALL:\s*(\w+)", block)
                if m_ball:
                    starters[idx]["ball_item"] = m_ball.group(1)

        if len(starters) < 3:
            msg = (
                f"Warning: expected at least 3 starters but parsed {len(starters)}."
            )
            print(msg)
            self.messages.append(msg)

        if not _write_json(json_path, starters, 1):
            print("Aborting starters load.")
            return starters
        print(f"Loaded {len(starters)} starters [OK]")
        return starters


class MovesDataExtractor(PokemonDataExtractor):
    """
    A class used to extract moves data from the source files.
    """

    def __init__(self, project_info: dict, data_file: str = None, files: dict = None):
        super().__init__(project_info, data_file, files)
        self.moves_data = {
            "moves": {},
            "move_descriptions": {},
            "constants": {}
        }

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        if key in {"power", "accuracy", "pp", "secondaryEffectChance", "priority", "id"}:
            try:
                value = int(self.__parse_macro(value))
            except Exception:
                pass
        return key, value

    def __parse_macro(self, val):
        if type(val) is int:
            return val
        val = re.sub(r'\((.*)\)', r'\1', val)
        values = val.split(" ")
        if len(values) == 3:
            if values[1] == "+":
                value1 = values[0]
                value2 = values[2]
                try:
                    val = int(self.__parse_macro(value1)) + int(self.__parse_macro(value2))
                except ValueError:
                    val = -1
        elif len(values) == 1:
            try:
                while val in self.moves_data["constants"] or val in self.moves_data["moves"]:
                    if val in self.moves_data["constants"]:
                        val = self.moves_data["constants"][val]
                    elif val in self.moves_data["moves"]:
                        val = self.moves_data["moves"][val]["id"]
                val = int(val)
            except ValueError:
                val = self.__parse_macro(val)
        return val

    HEADER_MOVES = os.path.join("src", "data", "battle_moves.h")
    HEADER_DESCS = os.path.join("src", "move_descriptions.c")
    HEADER_NAMES = os.path.join("src", "data", "text", "move_names.h")

    #: What moves.json is made from (the machine and tutor tables are followed
    #: separately, by core/teaching.py, every time).
    WATCHED_FILES = (
        HEADER_MOVES, HEADER_DESCS, HEADER_NAMES,
        os.path.join("include", "constants", "moves.h"),
        os.path.join("src", "data", "pokemon", "level_up_learnsets.h"),
        os.path.join("src", "data", "pokemon",
                     "level_up_learnset_pointers.h"),
        os.path.join("src", "data", "pokemon", "egg_moves.h"),
    )

    def _sources_changed(self) -> bool:
        """Whether a file moves.json is made from is newer than it: a git
        pull, an engine patch or an edit by hand added or changed moves."""
        root = self.local_util.repo_root()
        try:
            cached = os.path.getmtime(
                os.path.join(root, "src", "data", self.DATA_FILE))
        except OSError:
            return True
        for rel in self.WATCHED_FILES:
            try:
                if os.path.getmtime(os.path.join(root, rel)) > cached:
                    return True
            except OSError:
                continue          # a file that is not there cannot be newer
        return False

    def should_extract(self) -> bool:
        return super().should_extract() or self._sources_changed()

    def _current(self, cached):
        return self.extract_data()

    def extract_data(self) -> dict | None:
        self.messages = []
        root = self.local_util.repo_root()
        json_path = os.path.join(root, "src", "data", self.DATA_FILE)
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")
        data = _load_json(json_path)
        if data is not None:
            # Normalize numeric fields to ints when loaded from JSON caches
            try:
                moves = data.get("moves") or {}
                for info in moves.values():
                    if not isinstance(info, dict):
                        continue
                    for key in ("power", "accuracy", "pp", "secondaryEffectChance", "priority", "id"):
                        val = info.get(key)
                        if isinstance(val, str):
                            try:
                                info[key] = int(val)
                            except ValueError:
                                pass
            except Exception:
                pass
            species_moves = data.get("species_moves") if isinstance(data, dict) else None
            rebuild = False
            if not isinstance(species_moves, dict) or not species_moves:
                rebuild = True
            else:
                for entries in species_moves.values():
                    if not isinstance(entries, list):
                        rebuild = True
                        break
            if not rebuild and _cached_in_memory is None \
                    and not self._sources_changed():
                return data
            print("Rebuilding moves.json from the project's source files "
                  "(they changed, or its learnsets were unusable)")

        else:
            rebuild = True
        # What the previous cache held, so the rebuild can carry forward
        # what only it held (see _carry_over_moves_cache).
        previous = data if isinstance(data, dict) else None
        moves = {"moves": {}, "move_descriptions": {}, "constants": {}}
        skipped = 0
        lines = _read_header(self.local_util, self.HEADER_MOVES)
        numbers = read_number_defines(os.path.join(
            root, "include", "constants", "moves.h"), "MOVE_")
        for name, fields in read_battle_moves("".join(lines)).items():
            # Stored ids count from 1. Without a number in moves.h the
            # position in the table stands in.
            info = {"id": numbers.get(name, len(moves["moves"])) + 1}
            for key, value in fields.items():
                k, v = self.parse_value_by_key(key, value)
                info[k] = v
            moves["moves"][name] = info
        moves["move_descriptions"] = read_descriptions(
            "".join(_read_header(self.local_util, self.HEADER_DESCS)))

        # Extract in-game move names from move_names.h
        name_lines = _read_header(self.local_util, self.HEADER_NAMES)
        name_pat = re.compile(r"\[(MOVE_[A-Z0-9_]+)\]\s*=\s*_\(\"([^\"]*)\"\)")
        for ln in name_lines:
            nm = name_pat.search(ln)
            if nm and nm.group(1) in moves["moves"]:
                moves["moves"][nm.group(1)]["name"] = nm.group(2)

        # ── Cascade-eat canary ─────────────────────────────────────
        #
        # Count how many single-line `[MOVE_NONE] = {0}` placeholder
        # rows appear in the source. Vanilla pokefirered has ZERO
        # — every move slot is either a full struct or omitted via
        # C99 zero-fill. PorySuite's pre-fix writer produced one
        # such line PER missing slot (see BUGS.md, 2026-05-09
        # entry). Two or more is the smoking-gun signature of the
        # cascade-eat corruption. With the patched writer + parser
        # we should never see this — but if a future bug re-
        # introduces the cascade, this canary surfaces it loudly
        # so a maintainer can react instead of letting the next
        # save cement another move's data loss into the .h file.
        # We DON'T abort the load (the parser handles placeholder
        # rows cleanly now); we just shout.
        n_dupes = sum(
            1 for ln in lines
            if re.match(r"^\[MOVE_NONE\]\s*=\s*\{\s*0\s*\}\s*,?\s*$",
                        _clean_line(ln))
        )
        if n_dupes > 1:
            cascade_msg = (
                f"PorySuite parser canary: src/data/battle_moves.h has "
                f"{n_dupes} `[MOVE_NONE] = {{0}}` placeholder rows. "
                "Vanilla pokefirered has zero — this pattern is the "
                "smoking-gun signature of the cascade-eat corruption "
                "(see BUGS.md). The patched writer prevents FURTHER "
                "corruption, but recovering any already-lost move "
                "data requires `git restore src/data/battle_moves.h` "
                "from a clean commit, deleting src/data/moves.json, "
                "and reloading the project."
            )
            print(cascade_msg)
            self.messages.append(cascade_msg)

        valid_moves = {}
        for name, info in moves["moves"].items():
            if len(info) > 1:
                valid_moves[name] = info
            else:
                skipped += 1
                self.messages.append(f"Skipped {name}: invalid move struct")
        moves["moves"] = valid_moves

        if len(valid_moves) < 1:
            msg = (
                f"Warning: expected at least 1 move but parsed {len(valid_moves)}."
            )
            print(msg)
            self.messages.append(msg)

        # Build species learnsets (level-up, TM/HM, tutor, egg) when headers exist
        species_moves: dict[str, list] = {}
        def _ensure(sp: str):
            species_moves.setdefault(sp, [])
        try:
            # Level-up
            ptr_lines = _read_header(self.local_util, "src", "data", "pokemon", "level_up_learnset_pointers.h")
            lvl_lines = _read_header(self.local_util, "src", "data", "pokemon", "level_up_learnsets.h")
            if ptr_lines and lvl_lines:
                lvl_text = "\n".join(lvl_lines)
                ptr_pat = re.compile(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*(s\w+LevelUpLearnset)")
                arr_pat = re.compile(r"static\s+const\s+u16\s+(s\w+LevelUpLearnset)\[\]\s*=\s*\{(.*?)\};", re.S)
                move_pat = re.compile(
                    r"LEVEL_UP_MOVE\(\s*(\d+)\s*,\s*(MOVE_[A-Z0-9_]+)\s*\)"
                )
                arrays = {m.group(1): m.group(2) for m in arr_pat.finditer(lvl_text)}
                for m in ptr_pat.finditer("\n".join(ptr_lines)):
                    sp = m.group(1)
                    sym = m.group(2)
                    body = arrays.get(sym)
                    if not body:
                        continue
                    for mv in move_pat.finditer(body):
                        try:
                            lvl = int(mv.group(1))
                        except Exception:
                            continue
                        move_const = mv.group(2)
                        _ensure(sp)
                        species_moves[sp].append({"move": move_const, "method": "LEVEL", "value": lvl})
        except Exception:
            pass
        # TM/HM and tutor moves, however this project stores them.
        from core import teaching as _teaching
        try:
            teach = _teaching.load_teaching(self.local_util.repo_root())
        except Exception as exc:
            teach = _teaching.TeachingData(root="")
            msg = f"Warning: TM/HM and tutor data could not be read: {exc}"
            print(msg)
            self.messages.append(msg)
        for read in (teach.machine_entries, teach.tutor_entries):
            for sp in dict.fromkeys([*teach.machine_table.rows,
                                     *teach.tutor_table.rows]):
                for entry in read(sp):
                    _ensure(sp)
                    species_moves[sp].append(entry)
        try:
            # Egg moves
            egg_lines = _read_header(self.local_util, "src", "data", "pokemon", "egg_moves.h")
            if egg_lines:
                eg_pat = re.compile(r"egg_moves\(([^\)]+)\)")
                blob = "\n".join(egg_lines)
                for m in eg_pat.finditer(blob):
                    parts = [p.strip() for p in m.group(1).split(',') if p.strip()]
                    if not parts:
                        continue
                    sp = f"SPECIES_{parts[0]}"
                    for mv in parts[1:]:
                        if mv.startswith("MOVE_"):
                            _ensure(sp)
                            species_moves[sp].append({"move": mv, "method": "EGG", "value": ""})
        except Exception:
            pass
        # A whole kind of data the cache has and this read found none of means
        # the project writes it in a way not understood here, not that it is
        # gone. The cache is then the better answer.
        if previous is not None and not rebuild:
            def kinds(entries_by_species):
                return {str(e.get("method") or "").upper()
                        for es in entries_by_species.values() for e in es
                        if isinstance(e, dict)} & {"LEVEL", "EGG"}
            gone = kinds(previous["species_moves"]) - kinds(species_moves)
            if gone or (previous.get("moves") and not valid_moves):
                print("moves.json was kept: the project's source files changed "
                      "but could not be read ("
                      + ", ".join(sorted(gone) or ["moves"]) + ").")
                return previous
        fields = {k for info in moves["moves"].values() for k in info}
        fields |= read_struct_fields(
            os.path.join(root, "include", "pokemon.h"), "BattleMove")
        for note in _carry_over_moves_cache(moves, species_moves, previous,
                                            teach.tutor_moves, fields):
            print(note)
            self.messages.append(note)
        if species_moves:
            moves["species_moves"] = {sp: _order_learnset_entries(entries) for sp, entries in species_moves.items()}

        if not _write_json(json_path, moves, 1):
            print("Aborting moves load.")
            return moves
        for msg in self.messages:
            print(msg)
        print(f"Loaded {len(valid_moves)} moves [OK] (skipped {skipped})")
        return moves


class PokedexDataExtractor(PokemonDataExtractor):
    """
    A class used to extract pokedex data from the source files.
    """

    def _current(self, cached):
        return self.extract_data()

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        return key, value

    HEADER_FILE = os.path.join("include", "constants", "pokedex.h")
    POKEMON_C = os.path.join("src", "pokemon.c")

    # Bumped whenever a parser change means an EXISTING cache no longer says
    # what the engine says. A cache without this stamp was written by a parser
    # we no longer trust, so it is rebuilt once and then left alone. Timestamps
    # cannot answer this: the cache is NEWER than the source it misread.
    CACHE_FORMAT = 2

    # pokedex.json is derived from all of these, but only pokedex.h is
    # registered as a backed-up file and the inherited freshness check compares
    # only registered files. So an edit to the entry blocks or to either
    # description file -- by hand, by a merge, by another tool -- left the
    # cache looking perfectly current.
    WATCHED_FILES = (
        os.path.join("src", "data", "pokemon", "pokedex_entries.h"),
        os.path.join("src", "data", "pokemon", "pokedex_text_fr.h"),
        os.path.join("src", "data", "pokemon", "pokedex_text_lg.h"),
        os.path.join("include", "constants", "species.h"),
    )

    def should_extract(self) -> bool:
        """Return ``True`` when ``pokedex.json`` needs rebuilding.

        Three things can make the cache wrong and the inherited check sees none
        of them:

        * It compares only the files registered for backup -- just pokedex.h --
          so a change to the entry blocks or the description text goes
          unnoticed. ``WATCHED_FILES`` closes that.
        * A cache written before the regional Pokedex existed as a model
          carries no ``hoenn_order``; without it the save path has no
          authoritative regional dex and quietly declines to write one.
        * A cache can be NEWER than the source it misread. No timestamp can
          detect that, which is why ``CACHE_FORMAT`` is stamped on write.
        """
        if super().should_extract():
            return True

        root = self.local_util.repo_root()
        path = os.path.join(root, "src", "data", self.DATA_FILE)
        try:
            cache_mtime = os.path.getmtime(path)
        except OSError:
            return True
        for rel in self.WATCHED_FILES:
            try:
                if os.path.getmtime(os.path.join(root, rel)) > cache_mtime:
                    return True
            except OSError:
                continue  # a file that is not there cannot be newer

        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f) or {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return True
        if not isinstance(data, dict):
            return True
        if data.get("cache_format") != self.CACHE_FORMAT:
            return True
        return not data.get("hoenn_order")

    def _extract_hoenn_dex(self) -> dict:
        """Read the engine's real regional (Hoenn) Pokedex.

        Returns the cache fragment: ``hoenn_order`` plus ``regional_count``,
        which together are the authoritative model, and a derived
        ``regional_dex`` for the views that read one.

        On any parse failure this returns an ``hoenn_dex_error`` and NO
        ordering, so regional serialization stays disabled. It deliberately
        does NOT fall back to the old national-order slice: that fallback could
        then be written into engine source and destroy a hand-curated dex.
        """
        root = self.local_util.repo_root()
        header_path = os.path.join(root, self.HEADER_FILE)
        c_path = os.path.join(root, self.POKEMON_C)

        # RAW text, not `_read_header`'s preprocessed lines. The Hoenn section
        # is identified by a COMMENT, which preprocessing can strip, and the
        # writer has to see byte-for-byte what this parser saw or a no-op save
        # will not round-trip.
        try:
            with open(header_path, encoding="utf-8", newline="") as f:
                header_text = f.read()
        except OSError as exc:
            msg = (
                f"Could not read {self.HEADER_FILE} ({exc}), so the regional "
                "Pokedex is unavailable. No engine file was modified."
            )
            print(f"Regional Pokedex: {msg}")
            self.messages.append(msg)
            return {"hoenn_dex_error": msg}

        c_text = ""
        try:
            with open(c_path, encoding="utf-8", newline="") as f:
                c_text = f.read()
        except OSError:
            # parse() then falls back to the macro's own name correspondence.
            print(f"Missing {self.POKEMON_C}; Hoenn identities unverified")

        try:
            dex = hoenn_dex.parse(header_text, c_text)
        except hoenn_dex.HoennDexError as exc:
            print(f"Regional Pokedex: {exc}")
            self.messages.append(str(exc))
            return {"hoenn_dex_error": str(exc)}

        frag = dex.to_cache()
        frag["hoenn_dex_error"] = None
        # Derived view for the lists that read a flat regional membership.
        # Regenerated from the model on every extraction; the writer never
        # reads it, so it cannot become a competing source of truth.
        frag["regional_dex"] = [
            {
                "dex_constant": dex.national.get(h),
                "hoenn_constant": h,
            }
            for h in dex.included
        ]
        print(
            f"Regional Pokedex: {dex.regional_count} of {len(dex.order)} "
            "Hoenn entries are in the dex [OK]"
        )
        return frag

    def _reconcile_hoenn_dex(self, data: dict) -> None:
        """Bring a cached ``pokedex.json`` onto the authoritative Hoenn model.

        Older caches carry only ``regional_dex``, which was
        ``national_dex[:KANTO_DEX_COUNT]`` and never described the engine. That
        stale interpretation is replaced rather than kept as an alternate
        dataset -- but only after engine extraction actually succeeds.

        A cached ``regional_dex`` that still equals the national slice is
        purely derived, so there is nothing to lose. One that DIFFERS was edited
        by the user through the Info-tab tick and never reached the engine, so
        it is reported rather than silently discarded.
        """
        if not isinstance(data, dict):
            return
        if data.get("hoenn_order"):
            return  # already on the authoritative model

        frag = self._extract_hoenn_dex()
        if not frag.get("hoenn_order"):
            # Extraction failed. Leave the cache alone and keep serialization
            # disabled; do not promote the stale slice to authoritative.
            data["hoenn_dex_error"] = frag.get("hoenn_dex_error")
            return

        stale = data.get("regional_dex") or []
        natdex = data.get("national_dex") or []
        if stale and not self._is_national_slice(stale, natdex):
            msg = (
                f"The previous regional Pokedex list held {len(stale)} entries "
                "that did not come from the National Dex order, so it may "
                "contain edits made before this version. Those edits were "
                "never written to the game. The list has been replaced with "
                "the game's own regional Pokedex; the old entries are still in "
                "the National Dex and nothing was deleted."
            )
            print(f"Regional Pokedex: {msg}")
            self.messages.append(msg)

        data.update(frag)

    @staticmethod
    def _carry_json_only_keys(cached, data: dict) -> None:
        """Keep what only the cache holds when the engine is re-read.

        The fresh read wins for every key it produces. A top-level key it does
        not produce (a project's own key, or ``regional_dex`` when the regional
        read failed) and a per-entry key no fresh entry has are copied from the
        cache, so re-reading the engine never deletes data PorySuite does not
        derive."""
        if not isinstance(cached, dict):
            return
        # The regional model is authoritative only when freshly read: a stale
        # copy must never re-enable regional writes after a failed read.
        never_carry = {"hoenn_order", "regional_count", "hoenn_count_symbol",
                       "hoenn_dex_error"}
        fresh_top = set(data)
        merged = {}
        for k, v in cached.items():
            if k not in fresh_top and k not in never_carry:
                merged[k] = v
        data.update(merged)
        old_entries = cached.get("national_dex")
        if not isinstance(old_entries, list):
            return
        derived = set()
        for e in data.get("national_dex") or []:
            derived.update(e)
        by_const = {e.get("dex_constant"): e for e in old_entries
                    if isinstance(e, dict) and e.get("dex_constant")}
        for e in data.get("national_dex") or []:
            old = by_const.get(e.get("dex_constant"))
            if not old:
                continue
            for k, v in old.items():
                if k not in derived and k not in e:
                    e[k] = v

    @staticmethod
    def _is_national_slice(regional: list, natdex: list) -> bool:
        """Is this cached list simply the first N of the national order?

        That is what the old extractor produced, so a match means the list is
        derived and carries no user intent.
        """
        def _const(entry):
            if isinstance(entry, dict):
                return entry.get("dex_constant")
            return entry

        reg = [_const(e) for e in regional]
        nat = [_const(e) for e in natdex]
        return bool(reg) and nat[: len(reg)] == reg

    def extract_data(self) -> dict | None:
        self.messages = []
        json_path = os.path.join(self.local_util.repo_root(), "src", "data", self.DATA_FILE)
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")
        # The cache is a FALLBACK here, never the answer.
        #
        # This used to return pokedex.json outright whenever the file existed.
        # But extract_data is only ever CALLED when the cache is missing or
        # stale -- instantiate_extractor establishes that first -- so returning
        # it handed straight back the data that had just been judged
        # untrustworthy, and the engine read below never happened.
        #
        # What that cost: a cache written by an older parser that could not see
        # species defined as expressions kept 77 creatures permanently blank in
        # the editor -- no category, height, weight, scale or description --
        # while the real values sat in pokedex_entries.h the whole time.
        # Reopening never helped, because the only code that reads that file is
        # below this point. The parser was fixed and nothing changed on screen.
        #
        # Re-reading loses nothing: every field here is derived from engine
        # source, and the editor writes the engine before it writes this cache.
        # Verified against a real project -- 488 cached entries, zero fields
        # where cache and engine disagreed, zero keys a fresh read could not
        # reproduce.
        cached = _load_json(json_path)

        lines = _read_header(self.local_util, self.HEADER_FILE)
        if not lines:
            print("Missing file or empty read for pokedex header")

        dex_entries = []
        counting = False
        dex_num = 0
        skipped = 0
        for ln in lines:
            clean = _clean_line(ln)
            if not counting and re.search(r"\benum\b", clean):
                counting = True
                continue
            if counting:
                if "};" in clean:
                    break
                m = re.search(r"(NATIONAL_DEX_[A-Z0-9_]+)", clean)
                if not m:
                    if clean:
                        skipped += 1
                        self.messages.append(
                            f"Skipped dex entry {clean}: invalid format"
                        )
                    continue
                const = m.group(1)
                if const == "NATIONAL_DEX_NONE":
                    continue
                dex_num += 1
                species = "SPECIES_" + const[len("NATIONAL_DEX_"):]
                dex_entries.append(
                    {
                        "dex_num": dex_num,
                        "species": species,
                        "dex_constant": const,
                    }
                )

        valid = [d for d in dex_entries if d.get("dex_num") is not None]

        # Merge detailed pokedex information for each species
        details = parse_pokedex_entries(self.local_util)
        text_strings = parse_pokedex_texts(self.local_util)
        for entry in valid:
            info = details.get(entry["species"], {})
            entry.update(info)
            const = entry.get("description")
            if const and "descriptionText" not in entry:
                text = text_strings.get(const)
                if text is not None:
                    entry["descriptionText"] = text

        # Regional dex: read the engine's REAL Hoenn ordering and boundary.
        #
        # This used to be `valid[:KANTO_DEX_COUNT]` -- a slice of the NATIONAL
        # order under a regional label. In a real project that matched the
        # engine's regional dex in neither length (151 vs 202), order, nor
        # membership: only 47 of the 151 names appeared in it at all. See
        # core/hoenn_dex.py for the authoritative model.
        data = {"national_dex": valid, "cache_format": self.CACHE_FORMAT}
        data.update(self._extract_hoenn_dex())
        self._carry_json_only_keys(cached, data)

        if len(valid) < 1:
            print(
                f"Error: expected at least 1 pokedex entry but parsed {len(valid)}. Aborting pokedex load."
            )
            # The engine read produced nothing. Hand back what was on disk
            # rather than replacing a real Pokedex with an empty one -- that is
            # the only reason the cache is still loaded above.
            if cached is not None:
                self._reconcile_hoenn_dex(cached)
                return cached
            return data
        if not _write_json(json_path, data, 1):
            print("Aborting pokedex load.")
            return data
        for msg in self.messages:
            print(msg)
        print(f"Loaded {len(valid)} pokedex entries [OK] (skipped {skipped})")
        return data


class PokemonEvolutionsExtractor(PokemonDataExtractor):
    """Extract evolution data from ``evolution.h``."""

    HEADER_FILE = os.path.join("src", "data", "pokemon", "evolution.h")

    def _current(self, cached):
        with source_reading({}):
            rows = self.extract_data()
        if not rows:
            return cached       # nothing could be read: keep what is known
        for const, evos in rows.items():
            if not _rows_equal(cached.get(const), evos):
                cached[const] = evos
        for const in [c for c in cached if c not in rows]:
            if cached[const]:
                del cached[const]
        return cached

    def parse_value_by_key(self, key: str, value: str) -> tuple:
        # Reuse SpeciesDataExtractor's evolution parser
        helper = SpeciesDataExtractor(self.project_info)
        return helper.parse_value_by_key(key, value)

    def extract_data(self) -> dict | None:
        self.messages = []
        json_path = os.path.join(
            self.local_util.repo_root(), "src", "data", self.DATA_FILE
        )
        if not os.path.isfile(json_path):
            print(f"Missing file: {os.path.abspath(json_path)}")
        header_abs = os.path.join(self.local_util.repo_root(), self.HEADER_FILE)
        data = _load_json(json_path)
        if data is not None:
            print(f"Loaded {len(data)} evolution lists [OK]")
            return data

        lines = _read_header(self.local_util, self.HEADER_FILE)
        if not lines:
            print("Missing file or empty read for evolution header")

        evolutions: dict[str, list] = {}
        i = 0
        while i < len(lines):
            ln = _clean_line(lines[i])
            i += 1
            if not ln or ln.startswith("const struct Evolution"):
                continue

            m = re.match(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*(.*)", ln)
            if not m:
                continue
            const = m.group(1)
            rest = m.group(2)
            while rest.count("{") > rest.count("}") and i < len(lines):
                rest += " " + _clean_line(lines[i])
                i += 1
            rest = rest.rstrip(",").strip()
            if rest and rest != "{}":
                value = rest.strip("{}")
                _, evos = self.parse_value_by_key("evolutions", value)
            else:
                evos = []
            evolutions[const] = evos

        if not _write_json(json_path, evolutions, 1):
            print("Aborting evolutions load.")
            return evolutions
        print(f"Loaded {len(evolutions)} evolution lists [OK]")
        return evolutions
