import os
import bisect
import contextlib
import functools
import json
import re
import logging
from typing import List, Tuple

from local_env import LocalUtil


PreviewEntry = Tuple[str, int, str, str]


@functools.lru_cache(maxsize=512)
def _bounded(token: str) -> "re.Pattern":
    """*token*, matched only where it is a whole identifier component.

    THE BOUNDARY PAIR IS DELIBERATELY ASYMMETRIC and each half was added after
    a measured corruption in this project. Do not "tidy" it into ``\b``.

    **trailing** ``(?![A-Za-z0-9_])`` -- a token can never match the PREFIX of
    a longer identifier:

        PARAS -> SPARKLING      made SPECIES_PARASECT into SPECIES_SPARKLINGECT
        MOVE_THUNDER -> ...     rewrote MOVE_THUNDERBOLT, MOVE_THUNDER_PUNCH,
                                MOVE_THUNDER_WAVE and MOVE_THUNDER_SHOCK;
                                0 of 4 neighbours survived
        Kabuto -> ...             would rewrite Kabutops

    The underscore IS excluded here, which is what protects
    ``MOVE_THUNDER_PUNCH`` as well as ``MOVE_THUNDERBOLT``.

    **leading** ``(?<![A-Za-z0-9])`` -- a token can never match the END of a
    longer word:

        ABRA -> VOLTARIX        made KADABRA into KADVOLTARIX

    The underscore is deliberately NOT excluded, so a token still matches
    straight after one. ``gMonFrontPic_Paras``, ``old_kabuto.4bpp`` and a
    trainer's ``_BULBASAUR`` all have to keep renaming, and a symmetric word
    boundary stops them -- it half-renames maps and graphics rules. That
    symmetric version was proposed twice and rejected twice; see BUGS.md,
    "Rename proposal RESOLVED".

    ``_multi_search_and_replace`` has used this pair for every species rename
    since 2026-10-29. It lives here so the single-token path uses the SAME
    one instead of a second copy that can drift.
    """
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(token)
                      + r"(?![A-Za-z0-9_])")


def _bounded_replace(token: str, new: str, line: str) -> str:
    r"""*line* with every bounded occurrence of *token* replaced by *new*.

    The replacement goes through a lambda on purpose: ``re.sub`` would read
    backslashes and ``\g<...>`` in a replacement STRING, and a new name is
    user input.
    """
    return _bounded(token).sub(lambda _m: new, line)


class UnsafeRenameError(RuntimeError):
    """A rename was refused because its own replacement rule would corrupt
    other, unrelated identifiers.

    C1 containment, added 2026-10-31. `_rename_in_file` applies a PLAIN
    SUBSTRING replace (`ln.replace(old, new)`), so renaming an identifier that
    occurs INSIDE another live identifier rewrites that one too. Measured in
    this project: renaming MOVE_THUNDER rewrote MOVE_THUNDERBOLT,
    MOVE_THUNDER_PUNCH, MOVE_THUNDER_WAVE and MOVE_THUNDER_SHOCK — 0 of 4
    neighbours survived. The same root cause corrupts tileset and map renames.

    This is CONTAINMENT, not the repair. The replacement engine still needs
    identifier-, path- and ownership-aware matching (tracked as C2). Until
    then an unsafe rename is refused BEFORE any file is touched, and named as
    blocked by collision containment rather than fixed.
    """

    def __init__(self, old: str, new: str, collisions: List[str],
                 kind: str = "rename"):
        self.old = old
        self.new = new
        self.collisions = sorted(collisions)
        self.kind = kind
        super().__init__(self.plain_english())

    def plain_english(self) -> str:
        names = self.collisions
        shown = ", ".join(names[:6])
        if len(names) > 6:
            shown += f", and {len(names) - 6} more"
        return (
            f"Renaming {self.old} would also damage {len(names)} other "
            f"{self.kind}{'s' if len(names) != 1 else ''} whose name contains "
            f"it: {shown}.\n\n"
            f"Nothing has been changed. This rename is blocked until the "
            f"name no longer overlaps — for example rename those entries "
            f"first, or pick a name for this one that is not contained in "
            f"theirs."
        )


# ── Map / region-map protection for SPECIES renames ────────────────────────────
# A MON rename must never rewrite MAP, MAPSEC, or region-map identifiers, nor
# in-game PLACE names — those are not species data, and touching them breaks the
# build (e.g. a Diglett→Emberine rename turning `sMapsecName_DIGLETT_S_CAVE` into
# an undeclared `sMapsecName_EMBERINE_S_CAVE`) or mangles the region map / signs.
# This is the same class of exemption as the dodrio_berry_picking minigame folder
# and the intro cutscene assets: things that merely share a species' name but are
# NOT that species.
#
# Two mechanisms work together:
#   1. Path exclusion — the region-map name data and region_map.c (100% place
#      data, zero species symbols) are skipped entirely by the token sweep.
#   2. Context guard (_guarded_token_sub + _PROTECTED_CONST_PREFIXES, below) —
#      a name token is left untouched when the identifier it sits in starts with
#      a protected family prefix (MAP_/MAPSEC_/EGG_GROUP_/FLAG_/MUS_/TRAINER_/
#      OBJ_EVENT_GFX_/…), or when it's an all-caps place-name possessive
#      (`DIGLETT'S CAVE`).

# Files/dirs (repo-relative, forward slash, lowercase) the SPECIES token sweep
# must never rewrite — pure map/region-map content.
_MAP_EXCLUDED_PREFIXES = ("src/data/region_map/",)
_MAP_EXCLUDED_FILES = ("src/region_map.c",)

# Map / layout DATA subtrees (repo-relative, forward slash, lowercase). Inside
# these a SPECIES rename applies ONLY its QUALIFIED tokens (SPECIES_ /
# NATIONAL_DEX_ / HOENN_DEX_ / gMon* / CRY_ / graphics-path) — NEVER its BARE
# name tokens (base-UPPER / CamelCase / slug). A map literally called "Summit", a
# LOCALID_LUGIA / EventScript_Lugia symbol, or a data/maps/<Name>/ folder merely
# CONTAINS the species word; the bare tokens would corrupt those. Renaming a
# monster must NEVER rename a map. Legit SPECIES_ references in a map's scripts
# (a static / gift / wild encounter) still rename via the qualified token, so the
# build stays valid.
_MAP_DATA_PREFIXES = ("data/maps/", "data/layouts/")

# Non-species engine constant families that EMBED a mon name but are NOT the
# mon's identity. A MON rename must never rewrite a name token inside one of
# these — they are separate game mechanics / locations / story flags, and a
# partial cascade breaks the build (the dodrio / gengar / diglett / DITTO class).
# Audited from clean vanilla pokefirered — every family below actually contains a
# vanilla mon name:
#   EGG_GROUP_DITTO, EVO_LEVEL_SHEDINJA/NINJASK/…, FLAG_FOUGHT_DEOXYS /
#   FLAG_HIDE_* / FLAG_GOT_EEVEE / FLAG_BOUGHT_MAGIKARP, INGAME_TRADE_ELECTRODE,
#   MUS_JIGGLYPUFF / MUS_VS_MEWTWO / MUS_ENCOUNTER_DEOXYS, OBJ_EVENT_GFX_ARTICUNO
#   (×39), TRAINER_RIVAL_*_BULBASAUR / TRAINER_CHAMPION_*_*, BATTLE_TYPE_KYOGRE_
#   GROUDON, MULTICHOICE_POKEJUMP_DODRIO, PLACEHOLDER_ID_KYOGRE — plus MAP/MAPSEC/
#   region-map place names.
# These are handled by their own editors, or are pure engine constants; the
# species token sweep leaves them alone. NOTE: gMon*_, SPECIES_, NATIONAL_DEX_,
# HOENN_DEX_ are deliberately NOT here — those DO rename with the mon.
_PROTECTED_CONST_PREFIXES = (
    "MAP_", "MAPSEC_", "sMapsecName_", "AreaName_", "AreaDesc_", "gMapPopup",
    "EGG_GROUP_", "EVO_", "FLAG_", "MUS_", "TRAINER_", "OBJ_EVENT_GFX_",
    "INGAME_TRADE_", "BATTLE_TYPE_", "MULTICHOICE_", "PLACEHOLDER_ID_",
)

# App-managed JSON caches under src/data/. These get precise, structured rename
# handling elsewhere in apply_pending (or ARE the rename mapping itself), so the
# broad token sweep must skip them — sweeping species.json etc. would fight the
# dedicated handler, and sweeping rename_history.json would rewrite the very
# old→new pairs that record what changed. Every OTHER src/data/*.json (a game
# jsonproc source such as wild_encounters.json, which references species by
# constant and compiles to a .h) IS swept, so its species refs stay valid.
_SWEEP_SKIP_JSON = frozenset({
    "src/data/species.json", "src/data/moves.json", "src/data/pokedex.json",
    "src/data/evolutions.json", "src/data/starters.json",
    "src/data/species_graphics.json", "src/data/abilities.json",
    "src/data/trainers.json", "src/data/items.json",
    "src/data/rename_history.json",
})


def _is_map_excluded_path(rel_path: str) -> bool:
    r = rel_path.replace("\\", "/").lower()
    return (r in _MAP_EXCLUDED_FILES
            or any(r.startswith(p) for p in _MAP_EXCLUDED_PREFIXES))


def _is_sweep_excluded_path(rel_path: str) -> bool:
    """True if the token sweep must skip this file: map/region-map content, or
    an app-managed JSON cache that has its own dedicated rename handling."""
    r = rel_path.replace("\\", "/").lower()
    return _is_map_excluded_path(r) or r in _SWEEP_SKIP_JSON


def _guarded_token_sub(match, line: str, mapping: dict) -> str:
    """Replacement callback for the species token sweep.

    Leaves a name token untouched when it is embedded in a NON-species engine
    constant (EGG_GROUP_DITTO, FLAG_FOUGHT_DEOXYS, MUS_VS_MEWTWO,
    OBJ_EVENT_GFX_ARTICUNO, TRAINER_RIVAL_*_BULBASAUR, EVO_LEVEL_SHEDINJA,
    MAP_/MAPSEC_ names, …) or is an all-caps place-name possessive
    (DIGLETT'S CAVE). Those merely embed a mon/place name but are NOT the
    species, so renaming them (partially) breaks the build.
    """
    tok = match.group(0)
    s, e = match.start(), match.end()
    # Widen left to the start of the full surrounding C identifier so a family
    # prefix that is several words long (FLAG_FOUGHT_, OBJ_EVENT_GFX_,
    # TRAINER_RIVAL_SILPH_) is recognised, not just the immediate one.
    i = s
    while i > 0 and (line[i - 1].isalnum() or line[i - 1] == "_"):
        i -= 1
    ident_prefix = line[i:s]             # identifier text BEFORE the matched token
    if ident_prefix.startswith(_PROTECTED_CONST_PREFIXES):
        return tok
    if line[e:e + 1] == "'":
        return tok                       # place-name possessive, e.g. DIGLETT'S CAVE
    return mapping[tok]


# ── Game text is never rewritten by a rename ──────────────────────────────────
# A species rename updates REFERENCES to the species (constants, symbols,
# graphics paths, its own name-table entry). It never edits what characters
# say: dialogue, sign text, dex descriptions and battle messages keep the word
# the author wrote, even when it is the old species name.

_ASM_TEXT_DIRECTIVE_RE = re.compile(r"^\s*\.(?:string|braille)\b")
_NAME_ENTRY_RE = re.compile(
    r"(?:\[\s*(SPECIES_[A-Za-z0-9_]+)\s*\]|(\.speciesName))\s*=\s*$")
_SPECIES_KEY_RE = re.compile(r"\[\s*(SPECIES_[A-Za-z0-9_]+)\s*\]\s*=")
_JSON_STRING_RE = re.compile(r'"(?:\\.|[^"\\\n])*"')


def _c_text_spans(text: str, name_consts: frozenset) -> list[tuple[int, int]]:
    """Spans of the string literals inside ``_( ... )`` groups of C source.

    ``_("...")`` is how the game marks text the player reads. The one kind
    that is not dialogue -- the name-table entry of a species in
    *name_consts* (``[SPECIES_X] = _("...")``, or ``.speciesName = _("...")``
    inside ``[SPECIES_X]``'s block) -- is left out, so it still follows a
    rename. Plain strings (``INCBIN_U32("graphics/...")``, ``#include``) are
    paths and are not text.
    """
    spans: list[tuple[int, int]] = []
    stack: list[bool] = []          # one per open "(": True = a _( text group
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            if c == '"' and any(stack):
                spans.append((i, min(j + 1, n)))
            i = j + 1
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            k = j
            while k < n and text[k] in " \t":
                k += 1
            if text[i:j] == "_" and k < n and text[k] == "(":
                line_start = text.rfind("\n", 0, i) + 1
                m = _NAME_ENTRY_RE.search(text, line_start, i)
                is_name_entry = False
                if m and m.group(1):
                    is_name_entry = m.group(1) in name_consts
                elif m:
                    keys = _SPECIES_KEY_RE.findall(text, 0, i)
                    is_name_entry = bool(keys) and keys[-1] in name_consts
                stack.append(not is_name_entry)
                i = k + 1
            else:
                i = j
        elif c == "(":
            stack.append(False)
            i += 1
        elif c == ")":
            if stack:
                stack.pop()
            i += 1
        else:
            i += 1
    return spans


def _game_text_spans(text: str, rel_path: str,
                     name_consts: frozenset = frozenset()) -> list[tuple[int, int]]:
    """Character spans of *text* that hold game text a rename must not edit.

    * C (``.c`` / ``.h``): string literals inside ``_( ... )``, except the
      renamed species' own name-table entry (see :func:`_c_text_spans`).
    * Assembler (``.inc`` / ``.s``): the quoted part of ``.string`` and
      ``.braille`` lines (``.include`` / ``.incbin`` paths are not text).
    * Poryscript (``.pory``): every quoted string.
    * JSON: a string value holding a C text literal (``"_(\\"...\\")"``,
      e.g. a trainer's name in trainers.json).
    """
    ext = os.path.splitext(rel_path)[1].lower()
    if ext in (".c", ".h"):
        return _c_text_spans(text, name_consts)
    spans: list[tuple[int, int]] = []
    if ext in (".inc", ".s"):
        pos = 0
        for ln in text.splitlines(keepends=True):
            if _ASM_TEXT_DIRECTIVE_RE.match(ln):
                a, b = ln.find('"'), ln.rfind('"')
                if a != -1:
                    spans.append((pos + a, pos + (b + 1 if b > a else len(ln))))
            pos += len(ln)
    elif ext == ".pory":
        spans = [m.span() for m in _JSON_STRING_RE.finditer(text)]
    elif ext == ".json":
        spans = [m.span() for m in _JSON_STRING_RE.finditer(text)
                 if m.group(0).startswith('"_(')]
    return spans


def _in_spans(pos: int, spans: list[tuple[int, int]], starts: list[int]) -> bool:
    """True if *pos* lies inside one of *spans* (sorted; *starts* = their starts)."""
    k = bisect.bisect_right(starts, pos) - 1
    return k >= 0 and spans[k][0] <= pos < spans[k][1]


def _file_newline(path: str) -> str:
    """The line ending *path* uses now (CRLF or LF), so a rewrite keeps it."""
    try:
        with open(path, "rb") as f:
            return "\r\n" if b"\r\n" in f.read() else "\n"
    except OSError:
        return "\n"


# Files the build makes from a graphics folder's sources (gitignored). A
# folder holding nothing else is leftover build output and may be replaced.
_BUILD_OUTPUT_EXTS = (".4bpp", ".1bpp", ".8bpp", ".gbapal", ".lz", ".rl")


def _non_build_files(folder: str) -> list[str]:
    """Files under *folder* (relative paths) that are not build output."""
    out = []
    for dirpath, _dirs, files in os.walk(folder):
        for name in files:
            if not name.lower().endswith(_BUILD_OUTPUT_EXTS):
                out.append(os.path.relpath(os.path.join(dirpath, name), folder))
    return sorted(out)


# Source files that can name a trainer but that the shared sweep does not look
# in. A project may keep trainer scripts or battle macros in any of them.
_TRAINER_EXTRA_SCAN = (
    ("src",     {".inc", ".s", ".pory"}),
    ("include", {".inc"}),
    ("asm",     {".inc", ".s"}),
)
# What counts as source when looking for places a rename does not reach.
_SOURCE_EXTS = (".c", ".h", ".inc", ".s", ".asm", ".pory")


class RefactorService:
    """Utility for renaming constants across a FireRed project."""

    def __init__(self, project_info: dict):
        self.util = LocalUtil(project_info)
        self.project_info = project_info
        root = self.util.repo_root()
        self.history_path = os.path.join(root, "src", "data", "rename_history.json")
        # True when the file exists but cannot be read as a JSON object: the
        # first history write then moves it aside instead of overwriting it.
        self._history_unreadable = False
        try:
            with open(self.history_path, "r", encoding="utf-8") as f:
                self.history = json.load(f)
            if not isinstance(self.history, dict):
                raise ValueError("rename_history.json is not a JSON object")
        except FileNotFoundError:
            self.history = {}
        except Exception:
            logging.warning("Could not read %s; it will be kept as a separate "
                            "file on the next rename", self.history_path,
                            exc_info=True)
            self._history_unreadable = True
            self.history = {}
        # Pending operations staged until File > Save
        self.pending: list[dict] = []
        self._logger = None
        self._changed_files: set[str] = set()
        # (file, line, text) of game-text lines a species rename left alone.
        self._text_kept: list[tuple[str, int, str]] = []
        # Lazily-parsed map of SPECIES_<BASE> -> real gMonFrontPic_<Camel> symbol,
        # read from front_pic_table.h.  Needed because a mon's real graphics symbol
        # is NOT always reconstructible from its constant (Mr. Mime -> Mrmime,
        # Ho-Oh -> HoOh, Farfetch'd -> Farfetchd, Unown forms, DuskDusk, ...).
        self._front_sym_cache: dict | None = None

    def _build_tokens(self, old_const: str, new_const: str, display: str | None) -> list[tuple[re.Pattern, str]]:
        old_base = old_const[len("SPECIES_") :] if old_const.startswith("SPECIES_") else old_const
        new_base = new_const[len("SPECIES_") :] if new_const.startswith("SPECIES_") else new_const
        old_camel = self._real_graphics_camel(old_base)
        new_camel = self._camel(display or new_base)
        old_slug = self._slug(old_base)
        # Folder slug MUST come from the CONSTANT, never the display name — the
        # app resolves a mon's graphics folder via species_slug_from_const()
        # (strip SPECIES_, lowercase).  A display name like "Bago-Bago" would
        # inject a separator the constant DUSKDUSK doesn't have -> wrong folder.
        new_slug = self._slug(new_base)

        patterns: list[tuple[re.Pattern, str]] = []
        patterns.append((re.compile(rf"\b{re.escape(old_const)}\b"), new_const))
        patterns.append((re.compile(rf"\bNATIONAL_DEX_{re.escape(old_base)}\b"), f"NATIONAL_DEX_{new_base}"))
        for sym in ("gMonFrontPic_", "gMonBackPic_", "gMonIcon_", "gMonFootprint_"):
            patterns.append((re.compile(rf"\b{sym}{re.escape(old_camel)}\b"), f"{sym}{new_camel}"))
        patterns.append((re.compile(rf"\bg{re.escape(old_camel)}PokedexText\b"), f"g{new_camel}PokedexText"))
        patterns.append((re.compile(rf"\bCRY_{re.escape(old_base)}\b"), f"CRY_{new_base}"))
        patterns.append((re.compile(rf"graphics/pokemon/{re.escape(old_slug)}\b"), f"graphics/pokemon/{new_slug}"))
        patterns.append((re.compile(rf"\b{re.escape(old_slug)}\b"), new_slug))
        patterns.append((re.compile(rf"\b{re.escape(old_camel)}\b"), new_camel))
        patterns.append((re.compile(rf"\b{re.escape(old_base.upper())}\b"), new_base.upper()))
        return patterns

    def _build_patch_plan(self, old_const: str, new_const: str, display: str | None) -> dict:
        """Build a narrow, FireRed-safe patch plan for a single species.

        Files targeted:
        - src/data/text/species_names.h (one line for the species)
        - src/data/pokemon/pokedex_entries.h (index const and .description symbol line)
        - src/data/pokemon/pokedex_text_fr.h (definition line for the description symbol)
        """
        root = self.util.repo_root()
        plan = {"files": [], "count": 0}

        # species_names.h
        names_path = os.path.join(root, "src", "data", "text", "species_names.h")
        if os.path.isfile(names_path):
            try:
                with open(names_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
            except OSError:
                lines = []
            edits = []
            pat = re.compile(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*_\(\"(.*?)\"\)")
            for i, ln in enumerate(lines):
                m = pat.search(ln)
                if not m:
                    continue
                const = m.group(1)
                if const == old_const or const == new_const:
                    new_line = re.sub(r'_\(".*?"\)', f'_("{display}")', ln)
                    if const == old_const:
                        new_line = new_line.replace(old_const, new_const)
                    if new_line != ln:
                        edits.append({"line": i + 1, "before": ln.rstrip("\n"), "after": new_line.rstrip("\n")})
                    break
            if edits:
                plan["files"].append({"path": os.path.relpath(names_path, root), "edits": edits})
                plan["count"] += len(edits)

        # pokedex_entries.h: capture species block and description symbol
        entries_path = os.path.join(root, "src", "data", "pokemon", "pokedex_entries.h")
        desc_symbol_old = None
        desc_symbol_new = None
        if os.path.isfile(entries_path):
            try:
                with open(entries_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
            except OSError:
                lines = []
            edits = []
            i = 0
            start_pat = re.compile(r"^\s*\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*\{")
            while i < len(lines):
                ln = lines[i]
                m = start_pat.match(ln)
                if m and (m.group(1) == old_const or m.group(1) == new_const):
                    # If header uses old const, replace with new const
                    if m.group(1) == old_const:
                        new_header = ln.replace(old_const, new_const)
                        if new_header != ln:
                            edits.append({"line": i + 1, "before": ln.rstrip("\n"), "after": new_header.rstrip("\n")})
                    # Scan block for description
                    j = i + 1
                    brace_depth = 1
                    desc_pat = re.compile(r"\.description\s*=\s*(g[A-Za-z0-9_]+)\s*,")
                    while j < len(lines) and brace_depth > 0:
                        l2 = lines[j]
                        brace_depth += l2.count("{")
                        brace_depth -= l2.count("}")
                        dm = desc_pat.search(l2)
                        if dm and desc_symbol_old is None:
                            desc_symbol_old = dm.group(1)
                            # Build new symbol from display/new base
                            base = new_const[len("SPECIES_") :] if new_const.startswith("SPECIES_") else new_const
                            new_camel = self._camel(base)
                            desc_symbol_new = f"g{new_camel}PokedexText"
                            new_line = l2.replace(desc_symbol_old, desc_symbol_new)
                            if new_line != l2:
                                edits.append({"line": j + 1, "before": l2.rstrip("\n"), "after": new_line.rstrip("\n")})
                        j += 1
                    break
                i += 1
            if edits:
                plan["files"].append({"path": os.path.relpath(entries_path, root), "edits": edits})
                plan["count"] += len(edits)

        # pokedex_text_fr.h: rename only the captured description symbol definition
        text_path = os.path.join(root, "src", "data", "pokemon", "pokedex_text_fr.h")
        if desc_symbol_old and desc_symbol_new and os.path.isfile(text_path):
            try:
                with open(text_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
            except OSError:
                lines = []
            edits = []
            def_pat = re.compile(rf"^\s*const\s+u8\s+{re.escape(desc_symbol_old)}\s*\[\]\s*=\s*_")
            for i, ln in enumerate(lines):
                if def_pat.match(ln):
                    new_ln = ln.replace(desc_symbol_old, desc_symbol_new)
                    if new_ln != ln:
                        edits.append({"line": i + 1, "before": ln.rstrip("\n"), "after": new_ln.rstrip("\n")})
                    break
            if edits:
                plan["files"].append({"path": os.path.relpath(text_path, root), "edits": edits})
                plan["count"] += len(edits)

        return plan

    def _write_history(self) -> None:
        os.makedirs(os.path.dirname(self.history_path), exist_ok=True)
        if (getattr(self, "_history_unreadable", False)
                and os.path.isfile(self.history_path)):
            # Keep the old records: move the unreadable file aside (never
            # over an existing file) before a new history is started.
            stem = self.history_path[:-len(".json")] + ".unreadable"
            aside, n = stem + ".json", 1
            while os.path.exists(aside):
                n += 1
                aside = f"{stem}.{n}.json"
            os.replace(self.history_path, aside)
            logging.warning("Moved unreadable %s to %s", self.history_path, aside)
        self._history_unreadable = False
        with open(self.history_path, "w", encoding="utf-8", newline='\n') as f:
            json.dump(self.history, f, indent=2)

    def _record(self, category: str, old: str, new: str) -> None:
        self.history.setdefault(category, []).append({"old": old, "new": new})
        self._write_history()

    # ── C1: collision containment ────────────────────────────────────────
    # These two evaluate the operation's OWN replacement plan before it runs.
    # The criterion is deliberately NOT "two names share a prefix" — that
    # would refuse plenty of safe renames. It is "the substring replace this
    # operation is about to perform would also rewrite another LIVE
    # identifier of the same family".
    #
    # Derived symbols (an ability's sXxxDescription, a trainer's sParty_*) are
    # renamed on purpose through their own explicit calls and are NOT in a
    # family sibling set, so this guard cannot block them. That matters: a
    # blanket whole-word match WOULD have broken them, which is why this is
    # operation-level.

    def _family_siblings(self, rel_json: str, prefix: str) -> List[str]:
        """Live identifiers of one family, read from the project's own data."""
        try:
            path = os.path.join(self.util.repo_root(), *rel_json.split("/"))
            if not os.path.isfile(path):
                return []
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                data = json.load(f)
        except Exception:
            logging.exception("Could not read %s for a collision check", rel_json)
            return []
        # Collect BOTH dict keys and string values that carry the prefix.
        # The project's data files are not uniform: moves.json and
        # abilities.json key entries by their constant, while items.json is a
        # LIST of records whose constant sits in an `itemId` field. A
        # keys-only scan found 0 item siblings and left that guard inert.
        #
        # Over-collecting here is the SAFE direction: an extra sibling can
        # only make the guard refuse a rename it might have allowed, whereas
        # a missed sibling lets the rename corrupt a real identifier.
        out: List[str] = []
        stack = [data]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if isinstance(k, str) and k.startswith(prefix):
                        out.append(k)
                    if isinstance(v, str) and v.startswith(prefix):
                        out.append(v)
                    elif isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(cur, list):
                for x in cur:
                    if isinstance(x, str) and x.startswith(prefix):
                        out.append(x)
                    elif isinstance(x, (dict, list)):
                        stack.append(x)
        return sorted(set(out))

    def collision_preflight(self, old: str, new: str, siblings, *,
                            kind: str = "entry") -> None:
        """Refuse a rename whose replacement would rewrite other identifiers.

        Raises :class:`UnsafeRenameError` before anything is written. Silent
        on a safe rename, so a legitimate operation is unaffected.
        """
        if not old or not new or old == new:
            return
        # Judged by the SAME matcher the rename will use (2026-11-08). While
        # the replace was plain substring the criterion was `old in s`, which
        # refused any rename whose name was a substring of a sibling --
        # ITEM_TEA with ITEM_TEACHY_TV present, MOVE_THUNDER with
        # MOVE_THUNDERBOLT. Now that the replace is bounded those are safe and
        # must be ALLOWED; refusing them would be containment standing in for
        # a repair that has landed.
        #
        # It still fires where the bounded replace really would reach a
        # sibling -- a sibling of the form SOME_ITEM_TEA, where the leading
        # boundary deliberately permits a preceding underscore. That case is
        # the reason this guard is not simply deleted.
        pat = _bounded(old)
        hits = [s for s in (siblings or []) if s and s != old and pat.search(s)]
        if hits:
            raise UnsafeRenameError(old, new, hits, kind)

    def _note_text_kept(self, entry: tuple) -> None:
        """Record a line of game text a rename deliberately left unchanged."""
        if not isinstance(getattr(self, "_text_kept", None), list):
            self._text_kept = []
        self._text_kept.append(entry)

    def _rename_in_file(self, path: str, old: str, new: str, preview: List[PreviewEntry],
                        *, keep_text: bool = False, write: bool = True) -> None:
        """Replace *old* with *new* in one file, keeping its line endings.

        With *keep_text*, game text in the file (see :func:`_game_text_spans`)
        is left as it is and each such line is noted in ``_text_kept``.
        With ``write=False`` nothing is written (preview only).
        """
        newline_style = _file_newline(path)
        try:
            with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
                lines = f.readlines()
        except OSError:
            return
        changed = False
        rel = os.path.relpath(path, self.util.repo_root())
        spans: list[tuple[int, int]] = []
        if keep_text:
            spans = _game_text_spans("".join(lines), rel)
        starts = [a for a, _b in spans]
        # Bounded, not substring. Before 2026-11-08 this was
        # `if old in ln: ln.replace(old, new)`, so renaming MOVE_THUNDER
        # rewrote MOVE_THUNDERBOLT and MOVE_THUNDER_PUNCH, and renaming Kabuto
        # would rewrite Kabutops. See _bounded for why the boundaries are
        # asymmetric and why \b is wrong here.
        pat = _bounded(old)
        offset = 0
        for idx, ln in enumerate(lines):
            if pat.search(ln):
                kept = False

                def _repl(m, _off=offset):
                    nonlocal kept
                    if spans and _in_spans(_off + m.start(), spans, starts):
                        kept = True
                        return m.group(0)
                    return new
                newline = pat.sub(_repl, ln)
                if kept:
                    self._note_text_kept((rel, idx + 1, ln.rstrip()))
                if newline != ln:
                    preview.append((rel, idx + 1, ln.rstrip(), newline.rstrip()))
                    lines[idx] = newline
                    changed = True
            offset += len(ln)
        if changed and write:
            with open(path, "w", encoding="utf-8", errors="surrogateescape",
                      newline=newline_style) as f:
                f.writelines(lines)
            rel = os.path.relpath(path, self.util.repo_root())
            self._changed_files.add(rel)
            if self._logger:
                self._logger(f"Updated {rel}")

    def _multi_search_and_replace(self, pairs: "List[Tuple[str, str]]", preview_only: bool,
                                  bare_keys: "frozenset[str]" = frozenset(),
                                  name_consts: "frozenset[str]" = frozenset()) -> List[PreviewEntry]:
        """Scan the source tree once, applying ALL (old, new) pairs atomically per line.

        *bare_keys* is the set of token KEYS that are BARE species-name words
        (base-UPPER / CamelCase / slug). These are NOT applied inside the map /
        layout data subtrees (``_MAP_DATA_PREFIXES``) — only qualified tokens are —
        so renaming a monster can never corrupt a map name, folder, LOCALID_* or
        EventScript_* symbol that merely contains the same word.

        No token is applied inside game text (dialogue, dex descriptions,
        battle messages; see :func:`_game_text_spans`) apart from the
        name-table entries of the species in *name_consts*. Each line left
        alone for that reason is noted in ``_text_kept``. Every file keeps
        its own line endings.

        This is the cascade-safe alternative to calling :meth:`_search_and_replace`
        repeatedly in a loop.  The old behaviour was:

            for a, b in tokens:
                self._search_and_replace(a, b, preview_only=False)

        which re-reads every file per token and, critically, re-scans the
        PREVIOUS pass's output.  When a new name contains the old name as a
        substring (e.g. renaming ``Kabuto`` → ``Kabutops``), a later token like
        ``KABUTO → KABUTOPS`` finds its own pattern inside ``SPECIES_KABUTOPS``
        that the first pass just wrote, and cascades to ``SPECIES_KABUTOPSPS``.

        This method builds a single combined regex from all token keys
        (``re.escape`` + ``|`` alternation), sorted longest-first so overlapping
        prefixes resolve to the longer match (``SPECIES_KABUTO`` beats ``KABUTO`` at
        the same position).  ``re.sub`` advances past each replacement, so a
        newly-written substring can never be re-matched by a later token in the
        SAME sweep.  That is the exact property needed to kill the cascade.

        Both identifier boundaries are applied -- see :func:`_bounded`, which
        documents the pair and is what the single-token path uses. In short:
        trailing ``(?![A-Za-z0-9_])`` so a token cannot match the PREFIX of a
        longer identifier (PARAS must not touch PARASECT), and leading
        ``(?<![A-Za-z0-9])`` so it cannot match the END of a longer word (ABRA
        must not touch KADABRA) while still matching after an underscore, so
        ``gMonFrontPic_Paras`` keeps renaming.

        (Until 2026-11-08 this paragraph said "No LEADING boundary is used",
        which the code two lines below it contradicted -- the leading boundary
        was added with the KADABRA fix and the prose was never updated. Read
        the regex, not this docstring, if they ever disagree again.)
        """
        # Deduplicate identity and empty pairs; preserve first occurrence.
        seen: set = set()
        clean: "List[Tuple[str, str]]" = []
        for a, b in pairs:
            if not a or a == b or a in seen:
                continue
            seen.add(a)
            clean.append((a, b))
        if not clean:
            return []
        # Longest old-key first so longer patterns win over shorter prefixes.
        clean.sort(key=lambda p: len(p[0]), reverse=True)
        mapping = {a: b for a, b in clean}
        # Boundaries so a base name can't match inside a LONGER word:
        #   trailing (?![A-Za-z0-9_]) — PARAS can't match the front of PARASECT,
        #       and dodrio can't match the front of dodrio_berry_picking.
        #   leading  (?<![A-Za-z0-9]) — ABRA can't match the END of KADABRA
        #       (that's how renaming ABRA→VOLTARIX corrupted KADABRA→KADVOLTARIX).
        # The leading boundary allows a preceding underscore (so `_BULBASAUR` in
        # a trainer const and `gMonFrontPic_Paras` still rename), but NOT a
        # preceding letter/digit (KADABRA, where ABRA continues the same word).
        combined = re.compile(
            "(?<![A-Za-z0-9])(?:" + "|".join(re.escape(a) for a, _ in clean)
            + ")(?![A-Za-z0-9_])")
        # Map-data-safe regex: the SAME tokens MINUS the bare species-name words,
        # so map / layout files only ever get qualified (SPECIES_/gMon*/…) hits.
        map_clean = [(a, b) for a, b in clean if a not in bare_keys]
        combined_map = re.compile(
            "(?<![A-Za-z0-9])(?:" + "|".join(re.escape(a) for a, _ in map_clean)
            + ")(?![A-Za-z0-9_])") if map_clean else None

        root = self.util.repo_root()
        preview: List[PreviewEntry] = []
        scan_spec = [
            ("src",     {".c", ".h", ".json"}),
            ("include", {".c", ".h"}),
            ("data",    {".inc", ".s", ".json", ".pory"}),
            # .cfg covers sound/songs/midi/midi.cfg, which maps each song's .mid
            # to its mid2agb flags BY FILENAME. Renaming a song's .mid (step 3b)
            # without rewriting its midi.cfg entry orphans the file — the build
            # then can't regenerate its (gitignored) .s on another machine.
            ("sound",   {".inc", ".s", ".cfg"}),
            (".",       {".mk"}),
        ]
        try:
            from PyQt6.QtWidgets import QApplication
            _app = QApplication.instance()
        except Exception:
            _app = None
        _file_count = 0
        for folder, exts in scan_spec:
            base = os.path.join(root, folder)
            if not os.path.isdir(base):
                continue
            for dirpath, _, filenames in os.walk(base):
                for name in filenames:
                    if not any(name.endswith(ext) for ext in exts):
                        continue
                    file_path = os.path.join(dirpath, name)
                    rel_path = os.path.relpath(file_path, root)
                    # Never rewrite map / region-map name data with a MON rename.
                    if _is_sweep_excluded_path(rel_path):
                        continue
                    # Inside map / layout data, use the map-safe regex (bare
                    # species-name tokens excluded) so a map/folder/LOCALID_/
                    # EventScript_ that merely contains the word isn't corrupted.
                    rel_lower = rel_path.replace("\\", "/").lower()
                    use_re = (combined_map
                              if any(rel_lower.startswith(p) for p in _MAP_DATA_PREFIXES)
                              else combined)
                    if use_re is None:
                        continue
                    try:
                        with open(file_path, "r", encoding="utf-8", errors="surrogateescape") as f:
                            lines = f.readlines()
                    except OSError:
                        continue
                    changed = False
                    new_lines = list(lines)
                    spans: list[tuple[int, int]] | None = None
                    starts: list[int] = []
                    offset = 0
                    for idx, ln in enumerate(lines):
                        line_offset = offset
                        offset += len(ln)
                        if not use_re.search(ln):
                            continue
                        if spans is None:
                            spans = _game_text_spans("".join(lines), rel_path,
                                                     name_consts)
                            starts = [a for a, _b in spans]
                        kept = False

                        def _repl(m, _ln=ln, _off=line_offset):
                            nonlocal kept
                            if spans and _in_spans(_off + m.start(), spans, starts):
                                kept = True
                                return m.group(0)
                            return _guarded_token_sub(m, _ln, mapping)
                        new_ln = use_re.sub(_repl, ln)
                        if kept:
                            self._note_text_kept((rel_path, idx + 1, ln.rstrip()))
                        if new_ln != ln:
                            preview.append((os.path.relpath(file_path, root), idx + 1, ln.rstrip(), new_ln.rstrip()))
                            new_lines[idx] = new_ln
                            changed = True
                    if changed and not preview_only:
                        try:
                            with open(file_path, "w", encoding="utf-8", errors="surrogateescape",
                                      newline=_file_newline(file_path)) as f:
                                f.writelines(new_lines)
                            rel = os.path.relpath(file_path, root)
                            self._changed_files.add(rel)
                            if self._logger:
                                self._logger(f"Updated {rel}")
                        except OSError:
                            pass
                    _file_count += 1
                    if _app is not None and _file_count % 50 == 0:
                        _app.processEvents()
        return preview

    @contextlib.contextmanager
    def preview_session(self):
        """While this is open, preview scans of the project are remembered.

        For a Rename window: only the NEW name changes as the user types, so
        the lines naming the old one are read from disk once and each letter
        just re-words them. Closing it forgets them, so the scan made when the
        rename is staged, and the one Save makes, always read the files."""
        self._preview_hits = {}
        try:
            yield
        finally:
            self._preview_hits = None

    def _search_and_replace(self, old: str, new: str, preview_only: bool,
                            extra_scan: tuple = ()) -> List[PreviewEntry]:
        """Rewrite one token across the source tree, or report what it would do.

        *extra_scan* adds (folder, extensions) pairs to the shared sweep.

        The preview and the write MUST use the same matcher. They did not
        before 2026-11-08 -- both were plain substring, and when the preview
        was later given a boundary without the write (or the reverse) the
        dialog described changes the save did not make. Both now go through
        :func:`_bounded`.
        """
        # {(old, extra_scan): [(file, line number, line)]} during a
        # preview_session, else None.
        remembered = getattr(self, "_preview_hits", None) if preview_only else None
        key = (old, repr(extra_scan))
        if remembered is not None and key in remembered:
            return [(rel, i, ln, _bounded_replace(old, new, ln))
                    for rel, i, ln in remembered[key]]
        root = self.util.repo_root()
        preview: List[PreviewEntry] = []
        pat = _bounded(old)
        needle = old.encode("utf-8")
        # Walk C/header files under src/ and include/, plus assembler/script
        # includes under data/ (maps, event scripts, etc.)
        scan_spec = [
            ("src",     {".c", ".h", ".json"}),
            ("include", {".c", ".h"}),
            # .json covers data/maps/**/map.json hidden-item / event-item entries
            # (separate from src/data/*.json which are handled by _rename_in_json)
            # .pory covers Poryscript source files under data/
            ("data",    {".inc", ".s", ".json", ".pory"}),
            # sound/ has .inc files that reference cry filenames by slug
            # (e.g. "sound/direct_sound_samples/cries/bulbasaur.bin")
            # .cfg covers sound/songs/midi/midi.cfg, which maps each song's .mid
            # to its mid2agb flags BY FILENAME. Renaming a song's .mid (step 3b)
            # without rewriting its midi.cfg entry orphans the file — the build
            # then can't regenerate its (gitignored) .s on another machine.
            ("sound",   {".inc", ".s", ".cfg"}),
            # .mk files at the project root reference graphics assets by
            # slug name (e.g. old_bulbasaur.4bpp in graphics_file_rules.mk).
            (".",       {".mk"}),
            *extra_scan,
        ]
        try:
            from PyQt6.QtWidgets import QApplication
            _app = QApplication.instance()
        except Exception:
            _app = None
        _file_count = 0
        for folder, exts in scan_spec:
            base = os.path.join(root, folder)
            if not os.path.isdir(base):
                continue
            for dirpath, _, filenames in os.walk(base):
                for name in filenames:
                    if not any(name.endswith(ext) for ext in exts):
                        continue
                    file_path = os.path.join(dirpath, name)
                    # Never rewrite map / region-map name data with a MON rename.
                    if _is_sweep_excluded_path(os.path.relpath(file_path, root)):
                        continue
                    # Let Qt process events every 50 files so the UI stays responsive
                    _file_count += 1
                    if _app is not None and _file_count % 50 == 0:
                        _app.processEvents()
                    if preview_only:
                        try:
                            # Almost no file names it: rule those out unread
                            # line by line.
                            with open(file_path, "rb") as f:
                                named = needle in f.read()
                            if not named:
                                continue
                            with open(file_path, "r", encoding="utf-8", errors="surrogateescape") as f:
                                for i, ln in enumerate(f, 1):
                                    if pat.search(ln):
                                        preview.append((
                                            os.path.relpath(file_path, root), i,
                                            ln.rstrip(),
                                            _bounded_replace(old, new, ln.rstrip())))
                        except OSError:
                            continue
                    else:
                        self._rename_in_file(file_path, old, new, preview)
        if remembered is not None:
            remembered[key] = [entry[:3] for entry in preview]
        return preview

    def _force_species_display_name(self, const: str, display: str) -> None:
        """Force a species' human-readable name to exactly *display* in both
        the game source (species_names.h) and the app cache (species.json),
        overriding anything the token sweep may have capped. Idempotent."""
        root = self.util.repo_root()
        # 1) src/data/text/species_names.h  — gSpeciesNames string
        names_path = os.path.join(root, "src", "data", "text", "species_names.h")
        if os.path.isfile(names_path):
            try:
                with open(names_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
                pat = re.compile(
                    rf'(\[{re.escape(const)}\]\s*=\s*_\()".*?"(\))')
                changed = False
                for i, ln in enumerate(lines):
                    if pat.search(ln):
                        new_ln = pat.sub(rf'\1"{display}"\2', ln)
                        if new_ln != ln:
                            lines[i] = new_ln
                            changed = True
                if changed:
                    with open(names_path, "w", encoding="utf-8", newline=_file_newline(names_path)) as f:
                        f.writelines(lines)
                    self._changed_files.add(os.path.relpath(names_path, root))
            except OSError:
                logging.exception("Could not force name in %s", names_path)
        # 2) src/data/species.json — name + speciesName (+ forms). Written
        # only when a value actually differs, and in the file's own
        # formatting: a name the editor has already saved costs nothing, and
        # a real change touches the name fields and nothing else.
        sp_json = os.path.join(root, "src", "data", "species.json")
        if os.path.isfile(sp_json):
            try:
                with open(sp_json, "r", encoding="utf-8", newline="") as f:
                    raw = f.read()
                data = json.loads(raw)
                touched = False

                def _set(holder: dict, key: str) -> None:
                    nonlocal touched
                    if holder.get(key) != display:
                        holder[key] = display
                        touched = True

                entry = data.get(const)
                if isinstance(entry, dict):
                    _set(entry, "name")
                    si = entry.get("species_info")
                    if isinstance(si, dict):
                        _set(si, "speciesName")
                # A form's name also lives inside its PARENT's "forms" dict —
                # fix it there too so the form shows its own display name.
                for parent in data.values():
                    if not isinstance(parent, dict):
                        continue
                    forms = parent.get("forms")
                    if (isinstance(forms, dict) and const in forms
                            and isinstance(forms[const], dict)):
                        _set(forms[const], "name")
                        fsi = forms[const].get("species_info")
                        if isinstance(fsi, dict):
                            _set(fsi, "speciesName")
                if touched:
                    from core.pokemon_data_base import AbstractPokemonData
                    text = json.dumps(
                        data,
                        indent=AbstractPokemonData._detect_json_indent(raw),
                        ensure_ascii=raw.isascii())
                    if raw.endswith("\n"):
                        text += "\n"
                    with open(sp_json, "w", encoding="utf-8",
                              newline="\r\n" if "\r\n" in raw else "\n") as f:
                        f.write(text)
                    self._changed_files.add(os.path.relpath(sp_json, root))
            except Exception:
                logging.exception("Could not force name in %s", sp_json)

    def _rename_in_json(self, path: str, old: str, new: str, display: str | None = None) -> None:
        """Rename a key in a JSON mapping and update display fields when present.

        - For species.json, also updates species_info.speciesName and any form entries.
        - Only for files whose TOP LEVEL is keyed by constant (species,
          abilities, trainers). It does nothing to a wrapper-shaped file:
          items.json has its own writer, ``_rename_item_in_items_json``.
        """
        if not os.path.isfile(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        changed = False
        # 1) Rename the species' own key + display fields.
        if old in data and new not in data:
            entry = data[old]
            # Same position in the file: a plain pop/insert moved the
            # renamed entry to the end.
            data = {(new if k == old else k): v for k, v in data.items()}
            changed = True
            if isinstance(entry, dict) and display is not None:
                old_name = None
                try:
                    entry["name"] = display
                except Exception:
                    pass
                si = entry.get("species_info") if isinstance(entry, dict) else None
                if isinstance(si, dict):
                    old_name = si.get("speciesName")
                    si["speciesName"] = display
                forms = entry.get("forms") if isinstance(entry, dict) else None
                if isinstance(forms, dict):
                    for form in forms.values():
                        if isinstance(form, dict):
                            fsi = form.get("species_info")
                            # A form that shares the base's name follows it;
                            # one with a name of its own keeps that name.
                            if (isinstance(fsi, dict)
                                    and fsi.get("speciesName") in (None, old_name)):
                                fsi["speciesName"] = display

        # 2) species.json bakes each species' evolutions INSIDE its
        #    species_info (and each form's species_info). Renaming a species
        #    must repoint every OTHER species' evolution targetSpecies that
        #    referenced it — otherwise species.json keeps a dangling
        #    targetSpecies (e.g. BULBASAUR -> SPECIES_IVYSAUR after IVYSAUR was
        #    renamed to REEFCLAW), which on the post-rename reload leaves the
        #    save-progress dialog stranded on "Reloading project…".
        def _repoint_evos(si) -> None:
            nonlocal changed
            if not isinstance(si, dict):
                return
            evos = si.get("evolutions")
            if isinstance(evos, list):
                for ev in evos:
                    if isinstance(ev, dict) and ev.get("targetSpecies") == old:
                        ev["targetSpecies"] = new
                        changed = True
        for entry in data.values():
            if not isinstance(entry, dict):
                continue
            _repoint_evos(entry.get("species_info"))
            forms = entry.get("forms")
            if isinstance(forms, dict):
                for form in forms.values():
                    if isinstance(form, dict):
                        _repoint_evos(form.get("species_info"))

        if not changed:
            return
        try:
            with open(path, "w", encoding="utf-8", newline=_file_newline(path)) as f:
                json.dump(data, f, indent=2)
        except Exception:
            logging.exception("Failed writing %s", path)

    def _rename_item_in_items_json(self, path: str, old: str, new: str,
                                   display: str | None = None) -> bool:
        """Rename an item IN PLACE inside ``src/data/items.json``.

        ``_rename_in_json`` cannot do this: it expects a file keyed by
        constant, and items.json is ``{"items": [ {...}, ... ]}`` with the
        constant in each entry's ``itemId`` and the in-game name in
        ``english``. The token sweep skips this file on purpose, so until
        2026-11-30 nothing in this service touched it at all.

        The list is POSITIONAL — an item's place is its index in the game's
        item table — so the entry is edited where it stands; nothing is
        removed, added or reordered. *display* is written only when it is a
        non-empty string: an empty name is never a rename, and writing it
        would blank the item.

        In the application the Items editor has usually renamed its own record
        and saved it before this runs, so no entry still carries *old* and
        this changes nothing — deliberately. It does NOT re-assert *display*
        onto the already-renamed entry: the editor's saved name is newer than
        the queued one. Returns True only when the file was rewritten.
        """
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                raw = f.read()
            data = json.loads(raw)
        except Exception:
            logging.exception("Could not read %s for an item rename", path)
            return False
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return False
        changed = False
        for entry in items:
            if isinstance(entry, dict) and entry.get("itemId") == old:
                entry["itemId"] = new
                if isinstance(display, str) and display:
                    entry["english"] = display
                changed = True
        if not changed:
            return False
        # Match the file's own formatting, the same way the items saver does,
        # so the rewrite touches the renamed entry and nothing else.
        from core.pokemon_data_base import AbstractPokemonData
        text = json.dumps(
            data, indent=AbstractPokemonData._detect_json_indent(raw),
            ensure_ascii=raw.isascii())
        if raw.endswith("\n"):
            text += "\n"
        try:
            with open(path, "w", encoding="utf-8",
                      newline="\r\n" if "\r\n" in raw else "\n") as f:
                f.write(text)
        except OSError:
            logging.exception("Failed writing %s", path)
            return False
        self._changed_files.add(os.path.relpath(path, self.util.repo_root()))
        return True

    def _rename_in_evolutions_json(self, path: str, old: str, new: str) -> bool:
        """Rename species key and any targetSpecies references in evolutions.json."""
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        changed = False
        if old in data:
            data[new] = data.pop(old)
            changed = True
        for evos in data.values():
            if isinstance(evos, list):
                for evo in evos:
                    if isinstance(evo, dict) and evo.get("targetSpecies") == old:
                        evo["targetSpecies"] = new
                        changed = True
        if changed:
            try:
                with open(path, "w", encoding="utf-8", newline=_file_newline(path)) as f:
                    json.dump(data, f, indent=2)
            except Exception:
                logging.exception("Failed writing %s", path)
                return False
        return changed

    def _rename_in_moves_json(self, path: str, old: str, new: str) -> bool:
        """Rename species key inside species_moves section of moves.json."""
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return False
        sm = data.get("species_moves") if isinstance(data, dict) else None
        if not isinstance(sm, dict) or old not in sm:
            return False
        sm[new] = sm.pop(old)
        try:
            with open(path, "w", encoding="utf-8", newline=_file_newline(path)) as f:
                json.dump(data, f, indent=2)
        except Exception:
            logging.exception("Failed writing %s", path)
            return False
        return True

    def _species_graphics_slug(self, camel: str, fallback_slug: str) -> str:
        """Return the folder a species' sprites ACTUALLY live in, read from its
        front/back/icon PNG path in species_graphics.json. This can be a FOREIGN
        folder (a leftover vanilla folder like ``nidoran_f`` that an earlier setup
        never moved) that does NOT match the constant-derived *fallback_slug*. The
        rename uses this as the true move source so a mon's graphics always end up
        in its own folder. Falls back to *fallback_slug* when nothing is found."""
        sg_path = os.path.join(self.util.repo_root(), "src", "data", "species_graphics.json")
        try:
            with open(sg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return fallback_slug
        if not isinstance(data, dict):
            return fallback_slug
        for prefix in ("gMonFrontPic_", "gMonBackPic_", "gMonIcon_"):
            entry = data.get(prefix + camel)
            png = entry.get("png") if isinstance(entry, dict) else None
            if isinstance(png, str):
                m = re.search(r"graphics/pokemon/([^/]+)/", png)
                if m:
                    return m.group(1)
        return fallback_slug

    def _rename_in_species_graphics_json(self, path: str, old_camel: str, new_camel: str, old_slug: str, new_slug: str) -> bool:
        """Rename graphic symbol keys and path values in species_graphics.json.

        Keys use the form ``<prefix>_<CamelBase>`` (e.g. ``gMonFrontPic_Pika``).
        Values use the form ``graphics/pokemon/<slug>/<file>.<ext>``.

        Matching is anchored — NOT substring — to avoid the cascade bug where
        renaming ``Pika → Pikachu`` while an unrelated ``Pikachu`` species
        already exists would mangle ``gMonFrontPic_Pikachu`` into
        ``gMonFrontPic_Pikachuchu`` via a naive ``str.replace``.
        """
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return False
        if not isinstance(data, dict):
            return False

        # Anchored key rewrite: only swap the suffix ``_<old_camel>`` at the end
        # of a symbol key.  ``Pika`` inside ``Pikachu`` is safe because the
        # check requires a leading underscore AND end-of-string.
        camel_suffix = "_" + old_camel

        def _rewrite_key(k: str) -> str:
            if k.endswith(camel_suffix):
                return k[: -len(old_camel)] + new_camel
            return k

        # Anchored path rewrite: split on ``/`` and only swap segments that
        # EXACTLY equal ``old_slug``.  ``pika`` inside ``pikachu`` is safe.
        def _rewrite_path(p: str) -> str:
            if "/" not in p and p != old_slug:
                return p
            segs = p.split("/")
            return "/".join(new_slug if s == old_slug else s for s in segs)

        # For the RENAMED species' OWN entries, FORCE the graphics/pokemon/<folder>/
        # segment to the new slug no matter what it currently is — even a FOREIGN
        # folder (nidoran_f/) that doesn't equal old_slug. This is what fixes a mon
        # whose sprites were left pointing at someone else's folder after a rename.
        def _force_png_folder(p: str) -> str:
            m = re.match(r"^(.*graphics/pokemon/)[^/]+(/.*)$", p)
            return (m.group(1) + new_slug + m.group(2)) if m else _rewrite_path(p)

        updated = {}
        changed = False
        for k, v in data.items():
            new_k = _rewrite_key(k)
            is_renamed = new_k != k          # this entry belongs to the renamed species
            if is_renamed:
                changed = True
            new_v = {}
            if isinstance(v, dict):
                for vk, vv in v.items():
                    if isinstance(vv, str):
                        # Symbol-style values (rare but possible) get the same
                        # anchored key rewrite; otherwise treat as a path.
                        if vv.endswith(camel_suffix) or vv == old_camel:
                            new_vv = vv[: -len(old_camel)] + new_camel if vv.endswith(camel_suffix) else new_camel
                        elif is_renamed:
                            new_vv = _force_png_folder(vv)
                        else:
                            new_vv = _rewrite_path(vv)
                        if new_vv != vv:
                            changed = True
                        new_v[vk] = new_vv
                    else:
                        new_v[vk] = vv
            else:
                new_v = v
            updated[new_k] = new_v
        if changed:
            try:
                with open(path, "w", encoding="utf-8", newline=_file_newline(path)) as f:
                    json.dump(updated, f, indent=2)
            except Exception:
                logging.exception("Failed writing %s", path)
                return False
        return changed

    def _rename_in_starters_json(self, path: str, old: str, new: str) -> bool:
        """Update species constant in starters.json entries."""
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return False
        if not isinstance(data, list):
            return False
        changed = False
        for entry in data:
            if isinstance(entry, dict) and entry.get("species") == old:
                entry["species"] = new
                changed = True
        if changed:
            try:
                with open(path, "w", encoding="utf-8", newline=_file_newline(path)) as f:
                    json.dump(data, f, indent=2)
            except Exception:
                logging.exception("Failed writing %s", path)
                return False
        return changed

    def _camel(self, name: str) -> str:
        base = re.sub(r"[^A-Za-z0-9]+", " ", name).strip()
        return "".join(part.capitalize() for part in base.split())

    def _slug(self, name: str) -> str:
        # Graphics folders in pokefirered use UNDERSCORE separators
        # (graphics/pokemon/mr_mime/, .../bago_bago/) — matching the app's own
        # species_slug_from_const().  A hyphen here made multi-word mons
        # (DuskDusk, Mr. Mime, Ho-Oh) miss their real folder on rename.
        return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")

    def _front_pic_symbols(self) -> dict:
        """Parse front_pic_table.h once: SPECIES_<BASE> -> real front-pic Camel.

        The table is the authoritative link between a species constant and its
        graphics symbol, so it survives vanilla capitalisation quirks that
        _camel() cannot reproduce.
        """
        if self._front_sym_cache is not None:
            return self._front_sym_cache
        m: dict[str, str] = {}
        path = os.path.join(
            self.util.repo_root(), "src", "data", "pokemon_graphics", "front_pic_table.h"
        )
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
            for mm in re.finditer(
                r"SPECIES_SPRITE\(\s*(\w+)\s*,\s*gMonFrontPic_(\w+)\s*\)", txt
            ):
                m[mm.group(1)] = mm.group(2)
        except OSError:
            pass
        self._front_sym_cache = m
        return m

    def _real_graphics_camel(self, base: str) -> str:
        """Real CamelCase graphics symbol for SPECIES_<base>.

        Reads the actual symbol from front_pic_table.h so renaming a mon whose
        symbol isn't a clean title-case of its constant (Mr. Mime -> Mrmime,
        Ho-Oh -> HoOh, DuskDusk, Unown forms) still moves its graphics.  Falls
        back to the naive _camel() for any species not listed in the table.
        """
        sym = self._front_pic_symbols().get(base)
        return sym if sym else self._camel(base)

    def rename_species_thorough(self, old_const: str, new_const: str, display_name: str, preview: bool = False) -> List[PreviewEntry]:
        """Rename species constant, display names, references, and assets."""
        root = self.util.repo_root()
        previews: List[PreviewEntry] = []

        # Derive related tokens
        old_base = old_const[len("SPECIES_") :] if old_const.startswith("SPECIES_") else old_const
        new_base = new_const[len("SPECIES_") :] if new_const.startswith("SPECIES_") else new_const
        old_camel = self._real_graphics_camel(old_base)
        new_camel = self._camel(display_name or new_base)
        old_slug = self._slug(old_base)
        new_slug = self._slug(new_base)  # constant, not display (see _build_tokens)

        # 1) Replace common tokens across sources
        pairs = [
            (old_const, new_const),
            (f"NATIONAL_DEX_{old_base}", f"NATIONAL_DEX_{new_base}"),
            (f"gMonFrontPic_{old_camel}", f"gMonFrontPic_{new_camel}"),
            (f"gMonBackPic_{old_camel}", f"gMonBackPic_{new_camel}"),
            (f"gMonIcon_{old_camel}", f"gMonIcon_{new_camel}"),
            (f"gMonFootprint_{old_camel}", f"gMonFootprint_{new_camel}"),
            (f"g{old_camel}PokedexText", f"g{new_camel}PokedexText"),
            (f"CRY_{old_base}", f"CRY_{new_base}"),
            (f"graphics/pokemon/{old_slug}", f"graphics/pokemon/{new_slug}"),
        ]
        # General name replacements to catch remaining references
        pairs.extend([
            (old_camel, new_camel),
            (old_base.upper(), new_base.upper()),
            (old_slug, new_slug),
        ])
        for old, new in pairs:
            try:
                previews.extend(self._search_and_replace(old, new, True))
            except Exception:
                logging.exception("Rename token replacement failed: %s -> %s", old, new)

        # 2) Update species_names.h display strings (and const when present)
        names_path = os.path.join(root, "src", "data", "text", "species_names.h")
        if os.path.isfile(names_path):
            try:
                with open(names_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
            except OSError:
                lines = []
            changed = False
            pat = re.compile(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*_\(\"(.*?)\"\)")
            for i, ln in enumerate(lines):
                m = pat.search(ln)
                if not m:
                    continue
                const = m.group(1)
                if const == old_const or const == new_const:
                    new_line = re.sub(r'_\(".*?"\)', f'_("{display_name}")', ln)
                    if const == old_const:
                        new_line = new_line.replace(old_const, new_const)
                    if new_line != ln:
                        previews.append((os.path.relpath(names_path, root), i + 1, ln.rstrip(), new_line.rstrip()))
                        lines[i] = new_line
                        changed = True
            # Defer actual write until apply_pending is called

        # 3) Rename graphics folder (with case-insensitive FS fallback)
        old_dir = os.path.join(root, "graphics", "pokemon", old_slug)
        new_dir = os.path.join(root, "graphics", "pokemon", new_slug)
        if os.path.isdir(old_dir) and old_dir != new_dir:
            previews.append((os.path.relpath(old_dir, root), 0, old_dir, new_dir))

        # 4) species.json key + display updates
        # Queue operation for apply on Save
        self.pending.append(
            {
                "op": "rename_species",
                "old": old_const,
                "new": new_const,
                "display": display_name,
            }
        )

        return previews

    def rename_species(self, old_const: str, new_const: str, display_name: str, preview: bool = False) -> List[PreviewEntry]:
        plan = self._build_patch_plan(old_const, new_const, display_name)
        previews: List[PreviewEntry] = []
        for f in plan.get("files", []):
            for e in f.get("edits", []):
                previews.append((f["path"], e["line"], e["before"], e["after"]))
        # Include token replacement previews across sources for SPECIES_* so
        # callers can see affected files like include/constants/species.h
        if preview:
            try:
                previews.extend(self._search_and_replace(old_const, new_const, preview_only=True))
                # Normalize Windows paths to forward slashes for stable previews
                previews = [
                    (p[0].replace("\\", "/"), p[1], p[2], p[3]) for p in previews
                ]
            except Exception:
                logging.exception("preview token search failed")
        self.pending.append({
            "op": "rename_species",
            "old": old_const,
            "new": new_const,
            "display": display_name,
            "plan": plan,
        })
        # Apply immediately for non-preview calls so tests and UI see changes
        # without requiring File > Save. This includes species.h token updates
        # performed in apply_pending.
        if not preview:
            try:
                self.apply_pending()
            except Exception:
                logging.exception("apply_pending failed for rename_species")
        return previews

    def _species_sweep_tokens(self, old: str, new: str, display: str | None):
        """The (old, new) token pairs and bare-word keys of a species rename's
        source sweep -- shared by the save (apply_pending) and the preview of
        what the save will leave alone (preview_kept_text), so the two can
        never disagree.

        The BARE species-name tokens (CamelCase / base-UPPER / slug) must not
        run inside map/layout data -- a map named "Summit", a data/maps/<slug>/
        folder, or a LOCALID_/EventScript_ symbol merely CONTAINS the word and
        would be corrupted. Renaming a monster must never rename a map.
        """
        old_base = old[len("SPECIES_") :] if old.startswith("SPECIES_") else old
        new_base = new[len("SPECIES_") :] if new.startswith("SPECIES_") else new
        old_camel = self._real_graphics_camel(old_base)
        new_camel = self._camel(display or new_base)
        old_slug = self._slug(old_base)
        new_slug = self._slug(new_base)  # constant, not display (see _build_tokens)
        actual_old_slug = self._species_graphics_slug(old_camel, old_slug)
        tokens = [
            (old, new),
            (f"NATIONAL_DEX_{old_base}", f"NATIONAL_DEX_{new_base}"),
            (f"gMonFrontPic_{old_camel}", f"gMonFrontPic_{new_camel}"),
            (f"gMonBackPic_{old_camel}", f"gMonBackPic_{new_camel}"),
            (f"gMonIcon_{old_camel}", f"gMonIcon_{new_camel}"),
            (f"gMonFootprint_{old_camel}", f"gMonFootprint_{new_camel}"),
            (f"g{old_camel}PokedexText", f"g{new_camel}PokedexText"),
            (f"CRY_{old_base}", f"CRY_{new_base}"),
            (f"graphics/pokemon/{old_slug}", f"graphics/pokemon/{new_slug}"),
            (old_camel, new_camel),
            (old_base.upper(), new_base.upper()),
            (old_slug, new_slug),
        ]
        # If the sprites live in a FOREIGN folder, also rewrite any INCBIN /
        # path reference to it so front_pic_table etc. follow the moved
        # folder to the new slug.
        if actual_old_slug and actual_old_slug != old_slug:
            tokens.insert(9, (f"graphics/pokemon/{actual_old_slug}",
                              f"graphics/pokemon/{new_slug}"))
        return tokens, frozenset({old_camel, old_base.upper(), old_slug})

    def _rename_species_in_trainers_json(self, old: str, new: str,
                                         write: bool = True) -> bool:
        """src/data/trainers.json step of a species rename (the source sweep
        never reaches it). Trainer constants embed the species base name
        (e.g. TRAINER_RIVAL_OAKS_LAB_BULBASAUR) and must follow; a trainer's
        NAME is game text and keeps its word. Returns True when the file
        exists."""
        path = os.path.join(self.util.repo_root(), "src", "data", "trainers.json")
        if not os.path.isfile(path):
            return False
        old_base = old[len("SPECIES_") :] if old.startswith("SPECIES_") else old
        new_base = new[len("SPECIES_") :] if new.startswith("SPECIES_") else new
        _dummy: list = []
        self._rename_in_file(path, old_base.upper(), new_base.upper(), _dummy,
                             keep_text=True, write=write)
        self._rename_in_file(path, old, new, _dummy, keep_text=True, write=write)
        return True

    def preview_kept_text(self, old: str, new: str,
                          display: str | None) -> list[tuple[str, int, str]]:
        """Lines of game text (dialogue, dex entries, battle messages) that a
        species rename will LEAVE saying the old name, as (file, line, text).
        Runs the exact sweep the save runs, writing nothing."""
        saved = getattr(self, "_text_kept", None)
        self._text_kept = []
        try:
            tokens, bare_keys = self._species_sweep_tokens(old, new, display)
            self._multi_search_and_replace(tokens, preview_only=True,
                                           bare_keys=bare_keys,
                                           name_consts=frozenset({old}))
            self._rename_species_in_trainers_json(old, new, write=False)
            return sorted({(f.replace(os.sep, "/"), n, t)
                           for f, n, t in self._text_kept})
        finally:
            self._text_kept = saved if isinstance(saved, list) else []

    def preview_patch_plan(self, old_const: str, new_const: str, display_name: str) -> List[PreviewEntry]:
        """Build a patch plan without queuing and return as preview entries.

        Includes all JSON cache files that will be updated on Save so the
        shown count matches what apply_pending actually does.
        """
        plan = self._build_patch_plan(old_const, new_const, display_name)
        previews: List[PreviewEntry] = []
        for f in plan.get("files", []):
            for e in f.get("edits", []):
                previews.append((f["path"], e["line"], e["before"], e["after"]))

        root = self.util.repo_root()
        old_base = old_const[len("SPECIES_"):] if old_const.startswith("SPECIES_") else old_const
        new_base = new_const[len("SPECIES_"):] if new_const.startswith("SPECIES_") else new_const
        old_camel = self._real_graphics_camel(old_base)
        new_camel = self._camel(display_name or new_base)

        # species_graphics.json — one preview entry per renamed key
        sg_path = os.path.join(root, "src", "data", "species_graphics.json")
        if os.path.isfile(sg_path):
            try:
                with open(sg_path, "r", encoding="utf-8") as f:
                    sg = json.load(f)
                rel = os.path.relpath(sg_path, root).replace("\\", "/")
                # Anchored exactly as _rename_in_species_graphics_json
                # writes it: a key is rewritten only when it ENDS in
                # ``_<old_camel>``. A substring test here reported keys the
                # save would never touch -- renaming Pika listed
                # gMonFrontPic_Pikachu (2026-11-08).
                _suffix = "_" + old_camel
                for k in sg:
                    if k.endswith(_suffix):
                        previews.append((
                            rel, 0, k, k[: -len(old_camel)] + new_camel))
            except Exception:
                pass

        # src/data/starters.json — flag each affected starter entry
        starters_path = os.path.join(root, "src", "data", "starters.json")
        if os.path.isfile(starters_path):
            try:
                with open(starters_path, "r", encoding="utf-8") as f:
                    starters = json.load(f)
                rel = os.path.relpath(starters_path, root).replace("\\", "/")
                if isinstance(starters, list):
                    for i, entry in enumerate(starters):
                        if isinstance(entry, dict) and entry.get("species") == old_const:
                            previews.append((rel, i + 1, old_const, new_const))
            except Exception:
                pass

        # src/data/evolutions.json — key rename + targetSpecies references
        evo_path = os.path.join(root, "src", "data", "evolutions.json")
        if os.path.isfile(evo_path):
            try:
                with open(evo_path, "r", encoding="utf-8") as f:
                    evos = json.load(f)
                rel = os.path.relpath(evo_path, root).replace("\\", "/")
                if isinstance(evos, dict):
                    if old_const in evos:
                        previews.append((rel, 0, old_const, new_const))
                    for evlist in evos.values():
                        if isinstance(evlist, list):
                            for evo in evlist:
                                if isinstance(evo, dict) and evo.get("targetSpecies") == old_const:
                                    previews.append((rel, 0, f"targetSpecies: {old_const}", f"targetSpecies: {new_const}"))
            except Exception:
                pass

        # src/data/moves.json — species_moves key
        moves_path = os.path.join(root, "src", "data", "moves.json")
        if os.path.isfile(moves_path):
            try:
                with open(moves_path, "r", encoding="utf-8") as f:
                    mv = json.load(f)
                rel = os.path.relpath(moves_path, root).replace("\\", "/")
                sm = mv.get("species_moves") if isinstance(mv, dict) else None
                if isinstance(sm, dict) and old_const in sm:
                    previews.append((rel, 0, old_const, new_const))
            except Exception:
                pass

        return previews

    def queue_species_name(self, const: str, display_name: str) -> None:
        """Stage a NAME-only change for a species, to be written on Save.

        This is not a rename. On Save it writes the display name where the
        game and the app keep it (see ``_force_species_display_name``) and
        nothing else: no token sweep, no graphics symbol or folder, no cache
        re-keying, no rename-history entry, and no project reload — the
        caller has already put the name into the editor's data.
        """
        for p in self.pending:
            if p.get("op") == "rename_species" and p.get("old") == const:
                # A full rename of this species is already staged, and it
                # carries the name. Give it the newer one instead of staging
                # a second operation against a constant that will be gone.
                p["display"] = display_name
                p["plan"] = self._build_patch_plan(
                    p.get("old"), p.get("new"), display_name)
                return
        self.pending = [
            p for p in self.pending
            if not (p.get("op") == "set_species_name" and p.get("old") == const)
        ]
        self.pending.append({
            "op": "set_species_name",
            "old": const,
            "new": const,
            "display": display_name,
        })

    # ── staging ──────────────────────────────────────────────────────────
    # A constant rename is STAGED here and applied to the files at the end of
    # File > Save. Nothing in memory is re-keyed before then: the editors and
    # the project data keep the OLD constant, so every writer that runs during
    # Save finds what it expects on disk, and one step converts everything.
    # (Re-keying first is what made Save blank a renamed move's battle data.)

    _RENAME_OPS = {
        "species": "rename_species",
        "move": "rename_move",
        "ability": "rename_ability",
        "item": "rename_item",
        "trainer": "rename_trainer",
    }

    def _stage(self, op: dict) -> None:
        """Queue *op*, replacing an earlier staged rename of the same entry.

        The editors keep the old constant until Save, so renaming one entry
        twice before saving arrives twice with the same ``old``. The later
        choice wins; applying both would rename the entry and then look for a
        constant that no longer exists.
        """
        self.pending = [
            p for p in self.pending
            if not (p.get("op") == op.get("op") and p.get("old") == op.get("old"))
        ]
        self.pending.append(op)

    def staged_op(self, kind: str, old_const: str) -> dict | None:
        """The staged rename of *old_const*, or None."""
        op_name = self._RENAME_OPS.get(kind)
        for p in reversed(self.pending):
            if p.get("op") == op_name and p.get("old") == old_const:
                return p
        return None

    def staged_rename(self, kind: str, old_const: str) -> str | None:
        """The constant *old_const* is staged to become, or None."""
        op = self.staged_op(kind, old_const)
        return op.get("new") if op else None

    def unstage_rename(self, kind: str, old_const: str) -> bool:
        """Drop a staged rename. Touches nothing else: no file, no editor
        data, and no other staged operation. Returns whether one was staged."""
        op_name = self._RENAME_OPS.get(kind)
        kept = [p for p in self.pending
                if not (p.get("op") == op_name and p.get("old") == old_const)]
        dropped = len(kept) != len(self.pending)
        self.pending = kept
        return dropped

    def staged_rename_count(self) -> int:
        """How many staged operations are real RENAMES.

        A name-only change (``queue_species_name``) is not one: nothing is
        re-keyed and nothing is reloaded for it, so Save must not treat the
        project as mid-rename — and hold back the Pokedex order — because of
        it.
        """
        return sum(1 for p in self.pending
                   if p.get("op") != "set_species_name")

    def queue_species_rename(self, old_const: str, new_const: str, display_name: str, plan: dict | None = None) -> None:
        if plan is None:
            plan = self._build_patch_plan(old_const, new_const, display_name)
        self._stage({
            "op": "rename_species",
            "old": old_const,
            "new": new_const,
            "display": display_name,
            "plan": plan,
        })

    def rename_item(self, old_const: str, new_const: str, display_name: str, preview: bool = False) -> List[PreviewEntry]:
        self.collision_preflight(
            old_const, new_const,
            self._family_siblings("src/data/items.json", "ITEM_"),
            kind="item")
        previews = self._search_and_replace(old_const, new_const, True)
        # Queue for Save — but NOT while previewing. The rename dialog calls
        # this on every keystroke, so an unguarded append queued one rename per
        # character typed. Same guard as rename_ability / rename_trainer.
        if not preview:
            self._stage({"op": "rename_item", "old": old_const, "new": new_const, "display": display_name})
        return previews

    def rename_move(self, old_const: str, new_const: str, display_name: str, preview: bool = False) -> List[PreviewEntry]:
        # C1: refuse before anything is read or queued. Measured hazard —
        # renaming MOVE_THUNDER rewrote four other moves.
        self.collision_preflight(
            old_const, new_const,
            self._family_siblings("src/data/moves.json", "MOVE_"),
            kind="move")
        previews = self._search_and_replace(old_const, new_const, True)
        # Queue for Save — but NOT while previewing. The rename dialog calls
        # this on EVERY KEYSTROKE, and this method was missing the guard its
        # three siblings have (rename_item / rename_ability / rename_trainer),
        # so typing a ten-character name queued ten pending renames. Found
        # 2026-10-31 while wiring the collision preflight.
        if not preview:
            self._stage({"op": "rename_move", "old": old_const, "new": new_const, "display": display_name})
        return previews

    @staticmethod
    def _move_description_symbol(move_const: str) -> str:
        """The description variable a move's text lives in. Derived exactly
        the way the moves writer derives it (PokemonMoves.parse_to_c_code),
        because that writer decides "existing move or new move?" by looking
        for this name."""
        suffix = move_const[len("MOVE_"):] if move_const.startswith("MOVE_") else move_const
        return "gMoveDescription_" + "".join(part.capitalize() for part in suffix.split("_"))

    def _rename_move_description_symbol(self, old: str, new: str) -> bool:
        """Rename a move's description variable along with its constant.

        The moves writer finds a description by the variable name it derives
        from the constant. If the constant is renamed and the variable is
        not, the next move save cannot find it, treats the move as NEW, and
        appends a second variable and a second pointer-table line for the
        same move. Skipped when the project has no such variable, or when the
        new name is already taken (never merge two variables).
        """
        old_sym = self._move_description_symbol(old)
        new_sym = self._move_description_symbol(new)
        if old_sym == new_sym:
            return False
        path = os.path.join(self.util.repo_root(), "src", "move_descriptions.c")
        try:
            with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
                text = f.read()
        except OSError:
            return False
        if not _bounded(old_sym).search(text) or _bounded(new_sym).search(text):
            return False
        self._search_and_replace(old_sym, new_sym, preview_only=False)
        if self._logger:
            self._logger(f"Renamed description symbol {old_sym} -> {new_sym}")
        return True

    def _rename_token_in_json_caches(self, old: str, new: str) -> List[str]:
        """Rewrite one constant inside the app's own JSON caches, in place.

        The project sweep skips these files on purpose (a Pokemon rename
        must not treat them as free text). A MOVE_ / ITEM_ / ABILITY_ /
        TRAINER_ constant or an ``sParty_`` symbol is an unambiguous token,
        so a bounded replace is exactly right for it. For a move it reaches
        the key in ``moves``, the key in ``move_descriptions`` and every
        learnset reference in ``species_moves``; for an item, evolution
        items, held items and trainer bags; for an ability, each species'
        ability list. The file's shape and formatting are left alone.
        Returns the files it changed.
        """
        root = self.util.repo_root()
        changed: List[str] = []
        for rel in sorted(_SWEEP_SKIP_JSON):
            if rel.endswith("rename_history.json"):
                continue
            path = os.path.join(root, *rel.split("/"))
            if not os.path.isfile(path):
                continue
            hits: List[PreviewEntry] = []
            self._rename_in_file(path, old, new, hits)
            if hits:
                changed.append(rel)
        return changed

    def _trainer_to_party_symbol(self, trainer_const: str) -> str:
        """Convert a TRAINER_* constant to its sParty_* C symbol.

        E.g. TRAINER_RIVAL_OAKS_LAB_BULBASAUR -> sParty_RivalOaksLabBulbasaur
        """
        base = trainer_const[len("TRAINER_"):] if trainer_const.startswith("TRAINER_") else trainer_const
        return "sParty_" + self._camel(base)

    def rename_ability(self, old_const: str, new_const: str, display_name: str, preview: bool = False) -> List[PreviewEntry]:
        """Rename an ability constant across the whole repo.

        Updates:
        - The ABILITY_* constant in abilities.h, battle_util.c, species_info.h, etc.
        - The display name in src/data/text/abilities.h (gAbilityNames entry)
        - The description variable name (sXxxDescription → sNewDescription)
        - The src/data/abilities.json key
        """
        self.collision_preflight(
            old_const, new_const,
            self._family_siblings("src/data/abilities.json", "ABILITY_"),
            kind="ability")
        old_base = old_const[len("ABILITY_"):] if old_const.startswith("ABILITY_") else old_const
        new_base = new_const[len("ABILITY_"):] if new_const.startswith("ABILITY_") else new_const
        old_desc_var = "s" + self._camel(old_base) + "Description"
        new_desc_var = "s" + self._camel(new_base) + "Description"

        previews: List[PreviewEntry] = []
        previews.extend(self._search_and_replace(old_const, new_const, preview_only=True))
        if old_desc_var != new_desc_var:
            previews.extend(self._search_and_replace(old_desc_var, new_desc_var, preview_only=True))

        if not preview:
            self._stage({
                "op": "rename_ability",
                "old": old_const,
                "new": new_const,
                "display": display_name,
                "old_desc_var": old_desc_var,
                "new_desc_var": new_desc_var,
            })

        return previews

    def rename_trainer(self, old_const: str, new_const: str, preview: bool = False) -> List[PreviewEntry]:
        """Rename a trainer constant across the whole repo.

        Updates:
        - The TRAINER_* constant itself in opponents.h, trainers.h, scripts, maps, etc.
        - The derived sParty_* party symbol in trainer_parties.h and trainers.h
        - The src/data/trainers.json key
        """
        # C1: the worst-exposed family in this project — 192 of 743 trainer
        # constants contain another one as a substring.
        self.collision_preflight(
            old_const, new_const,
            self._family_siblings("src/data/trainers.json", "TRAINER_"),
            kind="trainer")
        old_party = self._trainer_to_party_symbol(old_const)
        new_party = self._trainer_to_party_symbol(new_const)

        previews: List[PreviewEntry] = []
        # Collect preview hits for both the constant and the party symbol
        for a, b in ((old_const, new_const), (old_party, new_party)):
            if a != b:
                previews.extend(self._search_and_replace(
                    a, b, preview_only=True, extra_scan=_TRAINER_EXTRA_SCAN))

        if not preview:
            # Staged like every other rename. This used to call
            # apply_pending() on the spot, which wrote EVERY staged rename to
            # the files without a Save; no caller relied on it.
            self._stage({
                "op": "rename_trainer",
                "old": old_const,
                "new": new_const,
                "old_party": old_party,
                "new_party": new_party,
            })

        return previews

    def rename_out_of_reach(self, old: str,
                            previews: List[PreviewEntry]) -> List[Tuple[str, int]]:
        """(file, line) of every source line naming *old* that is not in
        *previews*, i.e. that the rename will not change. Reads only."""
        root = self.util.repo_root()
        covered = {(p[0], p[1]) for p in previews}
        pat = _bounded(old)
        left: List[Tuple[str, int]] = []
        for dirpath, dirs, files in os.walk(root):
            # Hidden folders (.git) and build output are not source.
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and not (dirpath == root and d.startswith("build"))]
            for name in files:
                if not name.endswith(_SOURCE_EXTS):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, root)
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                if old not in text:
                    continue
                left.extend((rel, i) for i, ln in enumerate(text.split("\n"), 1)
                            if (rel, i) not in covered and pat.search(ln))
        return left

    def _apply_trainer_rename(self, op: dict) -> str:
        """Write one staged trainer rename: all of it, or none of it.

        Every file it changes is opened for writing first, so a read-only
        file stops the rename before anything is written; an error part-way
        puts the files already written back. Returns "" when it was applied,
        otherwise what went wrong, in words for the user.
        """
        root = self.util.repo_root()
        old, new = op["old"], op["new"]
        old_party = op.get("old_party") or self._trainer_to_party_symbol(old)
        new_party = op.get("new_party") or self._trainer_to_party_symbol(new)
        pairs = [(a, b) for a, b in ((old, new), (old_party, new_party)) if a != b]
        trainers_json = os.path.join(root, "src", "data", "trainers.json")

        paths = {os.path.join(root, *rel.split("/")) for rel in _SWEEP_SKIP_JSON
                 if not rel.endswith("rename_history.json")}
        for a, b in pairs:
            for entry in self._search_and_replace(
                    a, b, preview_only=True, extra_scan=_TRAINER_EXTRA_SCAN):
                paths.add(os.path.normpath(os.path.join(root, entry[0])))
        originals: dict[str, bytes] = {}
        blocked = []
        for path in sorted(p for p in paths if os.path.isfile(p)):
            try:
                with open(path, "r+b") as fh:
                    originals[path] = fh.read()
            except OSError:
                blocked.append(os.path.relpath(path, root).replace("\\", "/"))
        if blocked:
            return (f"Trainer rename {old} → {new} was not applied, because "
                    f"these files could not be written: {', '.join(blocked)}. "
                    "Nothing was renamed, and the rename is still waiting for "
                    "the next Save")
        try:
            for a, b in pairs:
                self._search_and_replace(a, b, preview_only=False,
                                         extra_scan=_TRAINER_EXTRA_SCAN)
            self._rename_in_json(trainers_json, old, new, None)
            # The trainer's entry still names the OLD party symbol in its
            # `party` field, and other caches may name the constant.
            for a, b in pairs:
                self._rename_token_in_json_caches(a, b)
        except Exception as exc:
            logging.exception("trainer rename %s -> %s failed", old, new)
            stuck = []
            for path, data in originals.items():
                try:
                    with open(path, "rb") as fh:
                        if fh.read() == data:
                            continue
                    with open(path, "wb") as fh:
                        fh.write(data)
                except OSError:
                    stuck.append(os.path.relpath(path, root).replace("\\", "/"))
            if stuck:
                return (f"Trainer rename {old} → {new} stopped part-way "
                        f"({exc}), and these files could not be put back: "
                        f"{', '.join(stuck)}. They may already use the new "
                        "constant. The rename is still waiting for the next "
                        "Save")
            return (f"Trainer rename {old} → {new} was not applied ({exc}). "
                    "The files were put back as they were, and the rename is "
                    "still waiting for the next Save")
        if self._logger:
            self._logger(f"Renamed trainer constant {old} -> {new}")
            if old_party != new_party:
                self._logger(f"Renamed party symbol {old_party} -> {new_party}")
        self._record("trainers", old, new)
        return ""

    def apply_pending(self, logger=None):
        """Apply all queued rename operations to disk. Called on File > Save.

        Returns the operations that were applied. ``rename_problems`` then
        holds one message for each that was not; those stay staged.
        """
        self.rename_problems: List[str] = []
        if not self.pending:
            return []
        root = self.util.repo_root()
        ops = self.pending
        self.pending = []
        self._logger = logger
        self._changed_files = set()
        applied = []
        names_written = False   # a name-only change is not an applied RENAME

        held = []               # not applied, so still staged afterwards

        for i, op in enumerate(ops):
            # If an operation raises, the ones after it are still staged.
            self.pending = held + ops[i + 1:]
            kind = op.get("op")
            old = op.get("old")
            new = op.get("new")
            display = op.get("display")
            if kind == "rename_species":
                plan = op.get("plan") or self._build_patch_plan(old, new, display)
                failures = []
                # Phase 1: validate and prepare updated buffers
                prepared: dict[str, list[str]] = {}
                for f in plan.get("files", []):
                    abs_path = os.path.join(root, f["path"]) if not os.path.isabs(f["path"]) else f["path"]
                    try:
                        with open(abs_path, "r", encoding="utf-8") as fh:
                            lines = fh.readlines()
                    except OSError:
                        failures.append(f["path"])
                        continue
                    new_lines = list(lines)
                    for e in f.get("edits", []):
                        idx = e["line"] - 1
                        if idx < 0 or idx >= len(new_lines):
                            failures.append(f["path"]) ; continue
                        if new_lines[idx].rstrip("\n") != e["before"]:
                            failures.append(f["path"]) ; continue
                        new_lines[idx] = e["after"] + "\n"
                    if f["path"] not in failures:
                        prepared[abs_path] = new_lines
                if failures:
                    if self._logger:
                        self._logger("Plan files changed since preview (skipping plan writes): " + ", ".join(sorted(set(failures))))
                    prepared = {}  # skip plan file writes, but still run token replacements below
                # Phase 2: backup and write
                backups: dict[str, list[str]] = {}
                try:
                    for abs_path, buf in prepared.items():
                        try:
                            with open(abs_path, "r", encoding="utf-8") as fh:
                                backups[abs_path] = fh.readlines()
                            with open(abs_path, "w", encoding="utf-8", newline=_file_newline(abs_path)) as fh:
                                fh.writelines(buf)
                            rel = os.path.relpath(abs_path, root)
                            self._changed_files.add(rel)
                            if self._logger:
                                self._logger(f"Updated {rel}")
                        except OSError:
                            raise
                except Exception:
                    # Roll back plan file writes, but still proceed with token replacements
                    for abs_path, original in backups.items():
                        try:
                            with open(abs_path, "w", encoding="utf-8", newline=_file_newline(abs_path)) as fh:
                                fh.writelines(original)
                        except Exception:
                            pass
                    if self._logger:
                        self._logger("Rolled back plan file writes — token replacements will still run")
                old_base = old[len("SPECIES_") :] if old.startswith("SPECIES_") else old
                new_base = new[len("SPECIES_") :] if new.startswith("SPECIES_") else new
                old_camel = self._real_graphics_camel(old_base)
                new_camel = self._camel(display or new_base)
                old_slug = self._slug(old_base)
                new_slug = self._slug(new_base)  # constant, not display (see _build_tokens)
                # The folder the sprites ACTUALLY live in (may be a foreign folder
                # like nidoran_f/ that doesn't match old_slug — an earlier setup
                # never moved it). Used as the real move source + INCBIN-path token.
                actual_old_slug = self._species_graphics_slug(old_camel, old_slug)
                tokens, bare_keys = self._species_sweep_tokens(old, new, display)
                self._text_kept = []
                self._multi_search_and_replace(tokens, preview_only=False,
                                               bare_keys=bare_keys,
                                               name_consts=frozenset({old}))

                # Re-assert the human-readable display name LAST. The
                # (old_base.upper() -> new_base.upper()) token above is needed
                # for bare-base references (trainer constants etc.) but it also
                # rewrites the NAME STRING _("SEEL") -> _("SNOWPUP"), capping it.
                # Force the name back to the exact display the user typed so it
                # is never left ALL-CAPS. Single source of truth for the name.
                if display:
                    self._force_species_display_name(new, display)

                # names file covered by plan

                # 2b) src/data/trainers.json — _search_and_replace only walks
                # data/ for .json and src/ for .c/.h, so src/data/trainers.json
                # is never reached.  Trainer constants embed the species base name
                # (e.g. TRAINER_RIVAL_OAKS_LAB_BULBASAUR) and must be updated so
                # parse_to_c_code regenerates trainers.h with the right constants.
                if self._rename_species_in_trainers_json(old, new):
                    if self._logger:
                        self._logger("Updated src/data/trainers.json")

                # 3) Rename graphics folder now — move the folder the sprites
                # ACTUALLY live in (foreign folder included), not the constant slug.
                old_dir = os.path.join(root, "graphics", "pokemon", actual_old_slug)
                new_dir = os.path.join(root, "graphics", "pokemon", new_slug)
                # A destination that holds real files (another species'
                # sprites, the user's own art) is never deleted or moved into.
                _dest_keep = (_non_build_files(new_dir)
                              if os.path.isdir(new_dir) else [])
                if _dest_keep and os.path.isdir(old_dir) and old_dir != new_dir:
                    logging.warning("Not moving %s: %s already holds %s",
                                    old_dir, new_dir, ", ".join(_dest_keep[:5]))
                    if self._logger:
                        self._logger(
                            f"Graphics folder NOT moved: "
                            f"{os.path.relpath(new_dir, root)} already exists "
                            f"and holds files that are not build output")
                elif os.path.isdir(old_dir) and old_dir != new_dir:
                    # Remove a stale destination holding only build output
                    # (gitignored compiled artifacts that survived git clean).
                    if os.path.isdir(new_dir):
                        try:
                            import shutil as _shutil
                            _shutil.rmtree(new_dir)
                        except OSError:
                            logging.exception("Could not remove existing dir: %s", new_dir)
                    try:
                        import shutil as _shutil
                        _shutil.move(old_dir, new_dir)
                    except OSError:
                        logging.exception("Folder rename failed: %s -> %s", old_dir, new_dir)
                    else:
                        rel_old = os.path.relpath(old_dir, root)
                        rel_new = os.path.relpath(new_dir, root)
                        if self._logger:
                            self._logger(f"Moved {rel_old} -> {rel_new}")

                # 3b) Rename slug-named files and folders across all graphics/ and
                #     sound/ asset trees, excluding graphics/pokemon/ (handled above).
                #     Uses topdown=False so children are renamed before parents.
                _pokemon_gfx = os.path.join(root, "graphics", "pokemon") + os.sep
                for _asset_root in (
                    os.path.join(root, "graphics"),
                    os.path.join(root, "sound"),
                ):
                    if not os.path.isdir(_asset_root):
                        continue
                    for _dirpath, _dirnames, _filenames in os.walk(_asset_root, topdown=False):
                        # Skip graphics/pokemon/ — already renamed as a folder above
                        if (_dirpath + os.sep).startswith(_pokemon_gfx):
                            continue
                        # Rename files whose name uses old_slug as a WHOLE
                        # segment — NOT as the prefix of a longer name. The
                        # trailing (?![a-z0-9_]) means "dodrio.png" and
                        # "cry_dodrio.aif" rename, but "dodrio_berry_picking"
                        # (a separate minigame that merely starts with the
                        # species slug) is left completely alone. Renaming that
                        # folder broke the build (gbagfx couldn't find
                        # graphics/dodrio_berry_picking/berries.png).
                        # Leading (?<![a-z0-9]) protects a slug that is the END of
                        # a longer name (kadabra must not match via its "abra"
                        # tail); trailing (?![a-z0-9_]) protects the FRONT
                        # (dodrio_berry_picking). Underscore is allowed on the
                        # leading side so cry_<slug> still renames.
                        _slug_re = re.compile(
                            rf'(?<![a-z0-9]){re.escape(old_slug)}(?![a-z0-9_])')
                        for _fname in _filenames:
                            _new_fname = _slug_re.sub(new_slug, _fname)
                            if _new_fname == _fname:
                                continue
                            _old_fp = os.path.join(_dirpath, _fname)
                            _new_fp = os.path.join(_dirpath, _new_fname)
                            try:
                                os.rename(_old_fp, _new_fp)
                                if self._logger:
                                    _r = os.path.relpath(_old_fp, root).replace("\\", "/")
                                    self._logger(f"Renamed {_r} -> {_new_fname}")
                            except OSError:
                                logging.exception("Asset file rename failed: %s -> %s", _old_fp, _new_fp)
                        # Rename the directory itself only if old_slug is a
                        # whole segment of its name (same boundary rule as the
                        # files above — a folder that merely starts with the
                        # slug, like dodrio_berry_picking, is NOT touched).
                        _dname = os.path.basename(_dirpath)
                        _new_dname = _slug_re.sub(new_slug, _dname)
                        if _new_dname != _dname:
                            _new_dirpath = os.path.join(os.path.dirname(_dirpath), _new_dname)
                            try:
                                os.rename(_dirpath, _new_dirpath)
                                if self._logger:
                                    _r = os.path.relpath(_dirpath, root).replace("\\", "/")
                                    self._logger(f"Renamed dir {_r} -> {_new_dname}")
                            except OSError:
                                logging.exception("Asset dir rename failed: %s -> %s", _dirpath, _new_dirpath)

                # 4) species.json & pokedex.json now
                sp_json = os.path.join(root, "src", "data", "species.json")
                self._rename_in_json(sp_json, old, new, display)
                if self._logger:
                    self._logger(f"Updated src/data/species.json")
                # pokedex.json adjust species and dex_constant only
                dex_path = os.path.join(root, "src", "data", "pokedex.json")
                if os.path.isfile(dex_path):
                    try:
                        with open(dex_path, "r", encoding="utf-8") as f:
                            dex = json.load(f)
                    except Exception:
                        dex = None
                    if isinstance(dex, dict):
                        changed = False
                        for key in ("national_dex", "regional_dex"):
                            lst = dex.get(key)
                            if isinstance(lst, list):
                                for entry in lst:
                                    if not isinstance(entry, dict):
                                        continue
                                    if entry.get("species") == old:
                                        entry["species"] = new
                                        changed = True
                                    dc = entry.get("dex_constant")
                                    if dc == f"NATIONAL_DEX_{old_base}":
                                        entry["dex_constant"] = f"NATIONAL_DEX_{new_base}"
                                        changed = True
                        if changed:
                            try:
                                with open(dex_path, "w", encoding="utf-8", newline=_file_newline(dex_path)) as f:
                                    json.dump(dex, f, indent=2)
                            except Exception:
                                logging.exception("Failed writing %s", dex_path)
                            else:
                                if self._logger:
                                    self._logger("Updated src/data/pokedex.json")

                # 5) src/data/species_graphics.json — graphic symbol keys and path strings
                sg_path = os.path.join(root, "src", "data", "species_graphics.json")
                if self._rename_in_species_graphics_json(sg_path, old_camel, new_camel, old_slug, new_slug):
                    if self._logger:
                        self._logger("Updated src/data/species_graphics.json")

                # 6) src/data/starters.json — SPECIES_ constant in starter entries
                starters_path = os.path.join(root, "src", "data", "starters.json")
                if self._rename_in_starters_json(starters_path, old, new):
                    if self._logger:
                        self._logger("Updated data/starters.json")

                # 7) src/data/evolutions.json — species key + targetSpecies references
                evo_path = os.path.join(root, "src", "data", "evolutions.json")
                if self._rename_in_evolutions_json(evo_path, old, new):
                    if self._logger:
                        self._logger("Updated src/data/evolutions.json")

                # 8) src/data/moves.json — species_moves key
                moves_path_json = os.path.join(root, "src", "data", "moves.json")
                if self._rename_in_moves_json(moves_path_json, old, new):
                    if self._logger:
                        self._logger("Updated src/data/moves.json species_moves")

                if self._text_kept:
                    kept_lines = sorted(set(self._text_kept))
                    logging.info("Rename %s -> %s left %d line(s) of game text "
                                 "unchanged: %s", old, new, len(kept_lines),
                                 "; ".join(f"{f}:{n}" for f, n, _t in kept_lines))
                    if self._logger:
                        self._logger(
                            f"Not changed (dialogue / game text): {len(kept_lines)} "
                            f"line(s) still say the old name")
                        for f, n, t in kept_lines[:20]:
                            self._logger(f"  {f.replace(os.sep, '/')}:{n}  {t.strip()}")
                        if len(kept_lines) > 20:
                            self._logger(f"  ...and {len(kept_lines) - 20} more")
                self._record("species", old, new)
                applied.append(op)

            elif kind == "set_species_name":
                # A name-only change (see queue_species_name). Deliberately
                # not recorded in the rename history and not appended to
                # `applied`: nothing was renamed, so there is nothing for the
                # caller to report or reload.
                if display:
                    self._force_species_display_name(old, display)
                    names_written = True
                    if self._logger:
                        self._logger(f"Updated the display name of {old}")

            elif kind == "rename_item":
                # tokens across code
                self._search_and_replace(old, new, preview_only=False)
                if self._rename_item_in_items_json(
                        os.path.join(root, "src", "data", "items.json"),
                        old, new, op.get("display")):
                    if self._logger:
                        self._logger("Updated src/data/items.json")
                # Every other cache that names the item: evolution items,
                # held items, trainer bags. Left stale, the next ordinary
                # save regenerates a header from them with a constant that
                # no longer exists.
                self._rename_token_in_json_caches(old, new)
                self._record("items", old, new)
                applied.append(op)
            elif kind == "rename_move":
                self._search_and_replace(old, new, preview_only=False)
                # The JSON caches the sweep skips (moves.json above all: the
                # key, its description, and every learnset that teaches it).
                self._rename_token_in_json_caches(old, new)
                # Lists and tables that name the move without its MOVE_, and
                # the TUTOR_MOVE_* constant TUTOR(MOVE_*) expands to.
                from core.teaching import rename_move_names
                rename_move_names(root, old, new)
                self._search_and_replace("TUTOR_" + old, "TUTOR_" + new,
                                         preview_only=False)
                # The description variable, so the next move save still finds
                # this move's text instead of adding a duplicate.
                self._rename_move_description_symbol(old, new)
                # Update the in-game display name in move_names.h
                display = op.get("display")
                if display:
                    names_h = os.path.join(root, "src", "data", "text", "move_names.h")
                    if os.path.isfile(names_h):
                        try:
                            with open(names_h, "r", encoding="utf-8") as fh:
                                text = fh.read()
                            # The constant was already renamed by _search_and_replace,
                            # so look for the new constant and update the string value.
                            text = re.sub(
                                r'(\[' + re.escape(new) + r'\]\s*=\s*_\(")[^"]*(")',
                                lambda m: m.group(1) + display + m.group(2),
                                text,
                            )
                            with open(names_h, "w", encoding="utf-8", newline=_file_newline(names_h)) as fh:
                                fh.write(text)
                            if self._logger:
                                self._logger(f"Updated move name in move_names.h: {display}")
                        except Exception:
                            logging.exception("Failed updating move_names.h")
                self._record("moves", old, new)
                applied.append(op)
            elif kind == "rename_ability":
                # Replace the ABILITY_* constant everywhere
                self._search_and_replace(old, new, preview_only=False)
                # Replace the description variable name
                old_dv = op.get("old_desc_var", "")
                new_dv = op.get("new_desc_var", "")
                if old_dv and new_dv and old_dv != new_dv:
                    self._search_and_replace(old_dv, new_dv, preview_only=False)
                # Update display name in gAbilityNames in src/data/text/abilities.h
                ab_display = op.get("display")
                if ab_display:
                    text_h = os.path.join(root, "src", "data", "text", "abilities.h")
                    if os.path.isfile(text_h):
                        try:
                            with open(text_h, "r", encoding="utf-8") as fh:
                                text = fh.read()
                            text = re.sub(
                                r'(\[' + re.escape(new) + r'\]\s*=\s*_\(")[^"]*(")',
                                lambda m: m.group(1) + ab_display + m.group(2),
                                text,
                            )
                            with open(text_h, "w", encoding="utf-8", newline=_file_newline(text_h)) as fh:
                                fh.write(text)
                            if self._logger:
                                self._logger(f"Updated ability name in abilities.h: {ab_display}")
                        except Exception:
                            logging.exception("Failed updating abilities.h display name")
                # Update abilities.json key
                ab_json = os.path.join(root, "src", "data", "abilities.json")
                self._rename_in_json(ab_json, old, new, ab_display)
                # ...and the caches that reference it (each species' abilities).
                self._rename_token_in_json_caches(old, new)
                if self._logger:
                    self._logger(f"Renamed ability {old} -> {new}")
                self._record("abilities", old, new)
                applied.append(op)
            elif kind == "rename_trainer":
                problem = self._apply_trainer_rename(op)
                if problem:
                    self.rename_problems.append(problem)
                    held.append(op)
                    self.pending = held + ops[i + 1:]
                    if self._logger:
                        self._logger(problem)
                else:
                    applied.append(op)
        # A rename changes the display name the dex search sorts by, so the
        # derived sort arrays in pokedex_orders.h must be re-derived from the
        # just-written name table. Never blocks the rename on failure.
        if applied or names_written:
            try:
                from core import pokedex_orders as _pokedex_orders
                _pokedex_orders.regenerate_pokedex_orders(root)
            except Exception:
                logging.exception("pokedex_orders.h regeneration failed")
        # Summary log
        if self._logger and self._changed_files:
            self._logger(f"Saved {len(self._changed_files)} source files")
        self._logger = None
        return applied

    def preview_changes(self, old_const: str, new_const: str) -> List[PreviewEntry]:
        return self._search_and_replace(old_const, new_const, True)
