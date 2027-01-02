"""Species data as JSON: export, validate, preview and import.

Schema ``porysuite-z.species-data``, version 2 (version 1 files are still
read). The full description of the
format is ``docs/SPECIES_JSON_SCHEMA.md``; keep the two in step.

What this module does
---------------------
* ``export_species`` turns the editor's IN-MEMORY species data (unsaved edits
  included) into one JSON document: every field the Pokemon editor can save,
  per species and per form, plus reference tables (moves, abilities, items,
  types, evolution methods, type effectiveness, TM/HM and tutor lists) and the
  engine limits read from the open project.
* ``plan_import`` reads such a document and checks ALL of the selected data
  against the open project before anything is touched. It returns an
  ``ImportPlan``: the exact changes, every problem (with the reason), and
  warnings. Nothing is changed by planning.
* ``apply_import`` writes a plan that has no errors into the same in-memory
  structures the editor's own widgets write to. The project files are only
  written later, by the normal File > Save; F5 throws the import away like
  any other unsaved edit.

Rules it keeps (they are the user's requirements, not preferences)
-----------------------------------------------------------------
* Missing field or group = leave unchanged. An explicitly empty list = clear.
* Nothing is truncated, substituted, corrected or silently skipped: a value
  the project cannot hold is an error that names the field and the reason.
* One error anywhere in the selection blocks the whole import.
* A value that is the same as the project's current value is never an error
  and never a change, so exporting and importing unchanged data is lossless.
* Identities (constant, name, species ID, Pokedex constant / number, base
  species of a form) must match the project. The import never renames species and never
  changes asset references; those groups are read-only.
* Limits come from the open project's own headers (struct field sizes,
  ``EVOS_PER_MON``, ``MAX_LEVEL``, the charmap, ...), never from one game.
* A group whose project data changed since the export, and which the file
  would change, is a conflict (an error unless the caller allows it).

No Qt in here: the Pokemon editor drives it, and the tests call it directly.
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import logging
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

from core import learnset_limits
from core.teaching import load_teaching

log = logging.getLogger(__name__)

SCHEMA_ID = "porysuite-z.species-data"
SCHEMA_VERSION = 2
#: Versions plan_import accepts. Version 2 only added information: numeric
#: species IDs, Regional Dex membership, form data, ``derived`` and
#: ``unsupported``, and innates without ``ABILITY_NONE`` padding.
READABLE_VERSIONS = (1, 2)

# ── groups ──────────────────────────────────────────────────────────────────
#: species_info fields, grouped. Object groups: ``{field: value}``.
INFO_OBJECT_GROUPS: dict[str, tuple[str, ...]] = {
    "base_stats": ("baseHP", "baseAttack", "baseDefense", "baseSpeed",
                   "baseSpAttack", "baseSpDefense"),
    "ev_yield": ("evYield_HP", "evYield_Attack", "evYield_Defense",
                 "evYield_Speed", "evYield_SpAttack", "evYield_SpDefense"),
    "catch_and_exp": ("catchRate", "expYield"),
    "held_items": ("itemCommon", "itemRare"),
    "breeding": ("genderRatio", "eggCycles", "eggGroups"),
    "growth": ("growthRate", "friendship"),
    "appearance": ("bodyColor", "noFlip"),
    "safari": ("safariZoneFleeRate",),
}
#: species_info list fields exported as the group value itself.
INFO_LIST_GROUPS: dict[str, str] = {
    "types": "types",
    "abilities": "abilities",
    "innates": "innates",
}
POKEDEX_ENTRY_FIELDS = ("categoryName", "description")
POKEDEX_SIZE_FIELDS = ("height", "weight", "pokemonScale", "pokemonOffset",
                       "trainerScale", "trainerOffset")
LEARNSET_GROUPS = ("level_up_moves", "tm_hm_moves", "tutor_moves", "egg_moves")
_LEARNSET_METHODS = {
    "level_up_moves": frozenset({"LEVEL"}),
    "tm_hm_moves": frozenset({"TM", "HM"}),
    "tutor_moves": frozenset({"TUTOR"}),
    "egg_moves": frozenset({"EGG"}),
}
_ALL_LEARN_METHODS = frozenset().union(*_LEARNSET_METHODS.values())

#: Groups the import can change, in document order.
EDITABLE_GROUPS: tuple[str, ...] = (
    "base_stats", "types", "abilities", "innates", "ev_yield",
    "catch_and_exp", "held_items", "breeding", "growth", "appearance",
    "safari", "evolutions", "level_up_moves", "tm_hm_moves", "tutor_moves",
    "egg_moves", "pokedex_entry", "pokedex_size", "dex_membership",
    "egg_species",
)
#: Groups exported for information only. The import compares them and never
#: writes them.
READ_ONLY_GROUPS: tuple[str, ...] = (
    "form_data", "other_learnset_entries", "other_properties", "assets",
    "record_extras",
)
ALL_GROUPS = EDITABLE_GROUPS + READ_ONLY_GROUPS

#: Plain-English names for the preview.
GROUP_LABELS = {
    "base_stats": "Base stats", "types": "Types", "abilities": "Abilities",
    "innates": "Innate abilities", "ev_yield": "EV yield",
    "catch_and_exp": "Catch rate and EXP yield",
    "held_items": "Wild held items", "breeding": "Breeding (gender, egg)",
    "growth": "Growth rate and friendship",
    "appearance": "Body colour and sprite flip",
    "safari": "Safari Zone flee rate", "evolutions": "Evolutions",
    "level_up_moves": "Level-up moves", "tm_hm_moves": "TM/HM moves",
    "tutor_moves": "Tutor moves", "egg_moves": "Egg moves",
    "pokedex_entry": "Pokedex category and description",
    "pokedex_size": "Pokedex height, weight and scale",
    "dex_membership": "Regional Pokedex membership",
    "egg_species": "Egg species (what its eggs hatch as)",
    "form_data": "Forms and form tables (read-only)",
    "other_learnset_entries": "Other learnset entries (read-only)",
    "other_properties": "Other species properties (read-only)",
    "assets": "Graphics references (read-only)",
    "record_extras": "Other record data (read-only)",
}

#: species_info keys handled somewhere other than ``other_properties``.
_INFO_HANDLED = (set().union(*map(set, INFO_OBJECT_GROUPS.values()))
                 | set(INFO_LIST_GROUPS.values())
                 | {"speciesName", "evolutions", "categoryName", "description"})
_RECORD_HANDLED = {"species_info", "forms", "name", "dex_num", "dex_constant",
                   "pokedex"}
_FORM_RECORD_HANDLED = {"species_info", "name"}

_TOP_KEYS = {"schema", "schema_version", "generator", "exported_at", "project",
             "scope", "engine_limits", "reference", "reference_fingerprints",
             "species", "notes", "unsupported", "source_check"}
#: ``derived`` and ``unsupported`` are information for the reader: the import
#: never reads them (BST is recalculated from the stats, and so on).
_INFO_ONLY_RECORD_KEYS = {"derived", "unsupported"}
_RECORD_KEYS = ({"identity", "fingerprints", "notes"} | set(ALL_GROUPS)
                | _INFO_ONLY_RECORD_KEYS)
_IDENTITY_KEYS = {"constant", "name", "species_id", "national_dex_constant",
                  "national_dex_number", "form_of"}

# Evolution method families. These mirror the Pokemon editor's own sets
# (ui/mainwindow.py MainWindow._EVO_*_METHODS); tests/test_species_json_*.py
# fails if the two drift apart.
EVO_ITEM_METHODS = frozenset({"EVO_ITEM", "EVO_TRADE_ITEM"})
EVO_NO_PARAM_METHODS = frozenset({
    "EVO_FRIENDSHIP", "EVO_FRIENDSHIP_DAY", "EVO_FRIENDSHIP_NIGHT", "EVO_TRADE",
})
EVO_LEVEL_METHODS = frozenset({
    "EVO_LEVEL", "EVO_LEVEL_ATK_GT_DEF", "EVO_LEVEL_ATK_EQ_DEF",
    "EVO_LEVEL_ATK_LT_DEF", "EVO_LEVEL_SILCOON", "EVO_LEVEL_CASCOON",
    "EVO_LEVEL_NINJASK", "EVO_LEVEL_SHEDINJA",
})
EVO_BEAUTY_METHODS = frozenset({"EVO_BEAUTY"})

#: Lines a Pokedex description may have, as the editors enforce it
#: (ui/dex_description_edit.py users pass 3).
DEX_DESCRIPTION_MAX_LINES = 3


# ── small helpers ───────────────────────────────────────────────────────────

def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def fingerprint(value) -> str:
    """Stable short hash of a JSON value (key order ignored)."""
    return hashlib.sha256(_canon(value).encode("utf-8")).hexdigest()[:16]


def _same(a, b) -> bool:
    return _canon(a) == _canon(b)


def _is_int(v) -> bool:
    return type(v) is int  # bool is not a number here


def _read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _camel_move(const: str) -> str:
    return _camel(const.removeprefix("MOVE_"))


def _camel(const: str) -> str:
    base = const[len("SPECIES_"):] if const.startswith("SPECIES_") else const
    return "".join(p.capitalize() for p in base.lower().split("_") if p)


# ── what the open project allows ────────────────────────────────────────────

@dataclass
class CField:
    """One field of a C struct, as declared in the project's header."""
    name: str
    ctype: str
    bits: int | None = None        # bitfield width
    array: int | None = None       # array length
    pointer: bool = False

    def range(self, allow_wrap: bool = False):
        """(lo, hi) a value may take, or None when the type is unknown."""
        widths = {"u8": (8, False), "s8": (8, True), "u16": (16, False),
                  "s16": (16, True), "u32": (32, False), "s32": (32, True),
                  "bool8": (8, False), "bool16": (16, False),
                  "bool32": (32, False)}
        if self.pointer or self.ctype not in widths:
            return None
        width, signed = widths[self.ctype]
        if self.bits:
            width = self.bits
        if signed:
            return (-(1 << (width - 1)), (1 << (width - 1)) - 1)
        lo = -(1 << (width - 1)) if (allow_wrap and not self.bits) else 0
        return (lo, (1 << width) - 1)

    def describe(self) -> str:
        t = self.ctype + ("*" if self.pointer else "")
        if self.bits:
            t += f":{self.bits}"
        if self.array:
            t += f"[{self.array}]"
        return t


def parse_c_struct(text: str, name: str, defines: dict) -> dict[str, CField]:
    """Fields of ``struct <name>`` in *text* ({} when it is not there)."""
    m = re.search(r"\bstruct\s+" + re.escape(name) + r"\s*\{(.*?)\}\s*;",
                  _strip_comments(text), re.S)
    if not m:
        return {}
    out: dict[str, CField] = {}
    decl = re.compile(
        r"^(?:const\s+)?(?:struct\s+)?(\w+)\s*(\*?)\s*(?:const\s+)?(\w+)\s*"
        r"(?:\[\s*([\w\s+\-*]+?)\s*\])?\s*(?::\s*(\d+))?$")
    for raw in m.group(1).split(";"):
        part = " ".join(raw.split())
        if not part:
            continue
        d = decl.match(part)
        if not d:
            continue
        ctype, star, fname, arr, bits = d.groups()
        arr_n = None
        if arr:
            arr_n = _eval_int(arr, defines)
        out[fname] = CField(fname, ctype, int(bits) if bits else None, arr_n,
                            bool(star))
    return out


def _eval_int(expr: str, defines: dict):
    expr = expr.strip()
    try:
        return int(expr, 0)
    except ValueError:
        pass
    val = defines.get(expr)
    return val if isinstance(val, int) else None


def _read_defines(*texts: str) -> dict:
    out: dict = {}
    pat = re.compile(r"^\s*#define\s+(\w+)\s+\(?\s*(-?(?:0x[0-9A-Fa-f]+|\d+))"
                     r"\s*\)?\s*(?://.*|/\*.*)?$", re.M)
    for text in texts:
        for m in pat.finditer(text):
            try:
                out.setdefault(m.group(1), int(m.group(2), 0))
            except ValueError:
                pass
    return out


def _eval_c_expr(expr: str, values: dict):
    """Value of a simple C integer expression (numbers, names already in
    *values*, + - * and parentheses), or None."""
    import ast
    expr = _strip_comments(expr).strip()
    if not expr or not re.fullmatch(r"[\w\s()+\-*]+", expr):
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and _is_int(n.value):
            return n.value
        if isinstance(n, ast.Name):
            v = values.get(n.id)
            if not _is_int(v):
                raise KeyError(n.id)
            return v
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.BinOp) and isinstance(
                n.op, (ast.Add, ast.Sub, ast.Mult)):
            a, b = ev(n.left), ev(n.right)
            return a + b if isinstance(n.op, ast.Add) else (
                a - b if isinstance(n.op, ast.Sub) else a * b)
        raise ValueError(type(n).__name__)
    try:
        return ev(tree)
    except (KeyError, ValueError, TypeError):
        return None


def read_species_ids(text: str) -> dict[str, int]:
    """Every ``#define NAME expr`` of ``include/constants/species.h`` that
    evaluates to a number (SPECIES_* ids, NUM_SPECIES, ...), resolving names
    defined from other names (``SPECIES_X (NUM_SPECIES + 3)``)."""
    raw = {}
    for m in re.finditer(r"^\s*#define\s+(\w+)[ \t]+([^\n]+)$", text, re.M):
        raw.setdefault(m.group(1), m.group(2))
    out: dict[str, int] = {}
    for _ in range(8):  # a few passes settle chains of names
        grew = False
        for name, expr in raw.items():
            if name in out:
                continue
            v = _eval_c_expr(expr, out)
            if v is not None:
                out[name] = v
                grew = True
        if not grew:
            break
    return out


def read_form_tables(root: str) -> tuple[dict, dict]:
    """``(species_tables, change_tables)`` of a project with the form system:
    ``{table name: [member SPECIES_*]}`` from form_species_tables.h and
    ``{table name: [{method, target, param[, extra]}]}`` from
    form_change_tables.h. Empty dicts when the files are not there."""
    base = os.path.join(root or "", "src", "data", "pokemon")
    species_tables: dict[str, list] = {}
    text = _strip_comments(_read_text(os.path.join(
        base, "form_species_tables.h")))
    for m in re.finditer(r"\b(\w+)\s*\[\s*\]\s*=\s*\{(.*?)\}\s*;", text,
                         re.S):
        species_tables[m.group(1)] = [
            s for s in re.findall(r"\bSPECIES_\w+", m.group(2))
            if s not in ("SPECIES_END", "FORM_SPECIES_END")]
    change_tables: dict[str, list] = {}
    text = _read_text(os.path.join(base, "form_change_tables.h"))
    if text:
        try:
            from core.append_species import _fc_rows
        except Exception:
            log.exception("form change tables could not be read")
            return species_tables, change_tables
        for name in re.findall(r"\b(\w+)\s*\[\s*\]\s*=",
                               _strip_comments(text)):
            _span, rows, _other = _fc_rows(text, name)
            entries = []
            for parts in rows:
                e = {"method": parts[0],
                     "target": parts[1] if len(parts) > 1 else "",
                     "param": parts[2] if len(parts) > 2 else "0"}
                if len(parts) > 3:
                    e["extra"] = parts[3:]
                entries.append(e)
            change_tables[name] = entries
    return species_tables, change_tables


def dex_description_line_limit(root: str) -> int:
    """Characters per Pokedex description line, measured from the project's
    own ``pokedex_text_fr.h``: the longest line length that appears at least
    20 times (between 20 and 64). 42 when the file gives no answer.

    The Pokemon editor's description boxes use this same function, so the
    import never accepts a line the editor would mark as too long.
    """
    limit = 42
    path = os.path.join(root or "", "src", "data", "pokemon",
                        "pokedex_text_fr.h")
    if not root or not os.path.isfile(path):
        return limit
    counts: Counter = Counter()
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                s = raw.strip()
                if not (s.startswith('"') and '"' in s[1:]):
                    continue
                try:
                    body = s[s.index('"') + 1:s.rindex('"')]
                except ValueError:
                    continue
                if body.endswith(r"\n"):
                    body = body[:-2]
                if body:
                    counts[len(body)] += 1
    except OSError:
        return limit
    common = [n for n, c in counts.items() if c >= 20 and 20 <= n <= 64]
    return max(common) if common else limit


class ProjectFacts:
    """Everything the import checks against, read from the open project."""

    def __init__(self, root: str):
        self.root = root or ""
        j = lambda *p: os.path.join(self.root, *p)  # noqa: E731
        pokemon_h = _read_text(j("include", "pokemon.h"))
        pokedex_h = _read_text(j("include", "pokedex.h"))
        const_pokemon = _read_text(j("include", "constants", "pokemon.h"))
        global_h = _read_text(j("include", "constants", "global.h"))
        daycare_h = _read_text(j("include", "constants", "daycare.h"))
        items_h = _read_text(j("include", "constants", "items.h"))
        self.defines = _read_defines(const_pokemon, global_h, daycare_h,
                                     pokemon_h, pokedex_h)
        self.species_struct = parse_c_struct(pokemon_h, "SpeciesInfo",
                                             self.defines)
        self.dex_struct = parse_c_struct(pokedex_h, "PokedexEntry",
                                         self.defines)
        self.evo_struct = parse_c_struct(pokemon_h, "Evolution", self.defines)
        d = self.defines
        self.evos_per_mon = d.get("EVOS_PER_MON")
        self.max_level = d.get("MAX_LEVEL")
        self.name_length = d.get("POKEMON_NAME_LENGTH")
        self.level_up_readers = learnset_limits.read_limits(self.root, d)
        self.egg_moves_array_count = d.get("EGG_MOVES_ARRAY_COUNT")
        move_mask = d.get("LEVEL_UP_MOVE_ID")
        lv_mask = d.get("LEVEL_UP_MOVE_LV")
        self.level_up_move_id_max = move_mask if move_mask else None
        self.level_up_level_max = None
        if lv_mask:
            shift = (lv_mask & -lv_mask).bit_length() - 1
            self.level_up_level_max = lv_mask >> shift
        cat = self.dex_struct.get("categoryName")
        self.category_bytes = (cat.array - 1) if cat and cat.array else None
        self.body_colors = {
            m.group(1): int(m.group(2), 0) for m in re.finditer(
                r"^\s*#define\s+(BODY_COLOR_\w+)\s+(\d+|0x[0-9A-Fa-f]+)",
                const_pokemon, re.M)}
        # Every move / ability / item constant the source defines
        self.defined = {
            kind: {k: v for k, v in read_species_ids(_read_text(
                j("include", "constants", header))).items()
                if k.startswith(prefix)}
            for kind, header, prefix in (("moves", "moves.h", "MOVE_"),
                                         ("abilities", "abilities.h",
                                          "ABILITY_"),
                                         ("items", "items.h", "ITEM_"))}
        # Items whose text the item template takes from the move they teach
        self.item_text_from_move = bool(re.search(
            r"gMoveDescription_\{\{\s*item\.moveId\s*\}\}",
            _read_text(j("src", "data", "items.json.txt"))))
        # TM/HM and tutor moves, however this project stores them
        teaching = load_teaching(self.root)
        self.machines: dict[str, str] = teaching.move_of
        self.tutor_table: list[str] = list(teaching.tutor_moves)
        self.tutor_readable = teaching.tutor_readable
        # The species that can be given machines / tutor moves. None: every
        # one, because a species without a row can simply be given one.
        self.tmhm_species = teaching.machine_table.writable_species()
        self.tutor_species = teaching.tutor_table.writable_species()
        self.level_up_species = set(re.findall(
            r"\[(SPECIES_\w+)\]\s*=", _read_text(
                j("src", "data", "pokemon", "level_up_learnset_pointers.h"))))
        # species_info.h: which species have a block the writer can patch
        self.info_blocks: set[str] = set()
        self.info_macros: dict[str, str] = {}
        for m in re.finditer(r"\[(SPECIES_\w+)\]\s*=\s*([^\n]*)",
                             _read_text(j("src", "data", "pokemon",
                                          "species_info.h"))):
            rest = m.group(2).strip()
            if rest.startswith("{"):
                self.info_blocks.add(m.group(1))
            else:
                self.info_macros[m.group(1)] = rest.rstrip(",").strip()
        self.dex_line_chars = dex_description_line_limit(self.root)
        self.dex_max_lines = DEX_DESCRIPTION_MAX_LINES
        try:
            from core.gba_text_bytes import load_text_bytes
            self.text_bytes = (load_text_bytes(self.root)
                               if os.path.isfile(j("charmap.txt")) else None)
        except Exception:
            log.exception("charmap could not be read")
            self.text_bytes = None
        try:
            from core import innate_patch
            self.supports_innates = bool(self.root) and \
                innate_patch.supports_innates(self.root)
            self.innate_slots = innate_patch.get_num_innate_slots(self.root)
            self.form_consts = innate_patch.form_species_consts(self.root)
            self.no_innate_row = innate_patch.species_without_innate_row(
                self.root)
        except Exception:
            log.exception("innate support could not be read")
            self.supports_innates, self.innate_slots = False, 3
            self.form_consts = self.no_innate_row = set()
        self.type_effectiveness, self.type_multipliers = \
            self._read_type_effectiveness()
        # numeric species IDs, and how many rows the evolution table has
        self.species_ids = read_species_ids(_read_text(
            j("include", "constants", "species.h")))
        self.num_species = self.species_ids.get("NUM_SPECIES")
        evo_text = _strip_comments(_read_text(
            j("src", "data", "pokemon", "evolution.h")))
        em = re.search(r"\bgEvolutionTable\s*\[([^\]]+)\]", evo_text)
        self.evo_table_dim = em.group(1).strip() if em else None
        self.evo_table_rows = (_eval_c_expr(self.evo_table_dim,
                                            self.species_ids)
                               if em else None)
        # Species without a level-up row can be given one, as long as the
        # table is big enough for their id: File > Save adds the row.
        ptr = re.search(r"\bgLevelUpLearnsets\s*\[([^\]]*)\]\s*=",
                        _strip_comments(_read_text(
                            j("src", "data", "pokemon",
                              "level_up_learnset_pointers.h"))))
        if ptr:
            dim = ptr.group(1).strip()
            rows = _eval_c_expr(dim, self.species_ids) if dim else None
            if rows is not None or not dim:
                self.level_up_species |= {
                    sp for sp, i in self.species_ids.items()
                    if sp.startswith("SPECIES_")
                    and (rows is None or i < rows)}
        self.form_species_tables, self.form_change_tables = \
            read_form_tables(self.root)

    def _read_type_effectiveness(self):
        main_h = _read_text(os.path.join(self.root, "include",
                                         "battle_main.h"))
        muls = {m.group(1): int(m.group(2), 0) for m in re.finditer(
            r"^\s*#define\s+(TYPE_MUL_\w+)\s+(\d+)", main_h, re.M)}
        normal = muls.get("TYPE_MUL_NORMAL") or 10
        src = _strip_comments(_read_text(os.path.join(
            self.root, "src", "battle_main.c")))
        m = re.search(r"gTypeEffectiveness\s*\[[^\]]*\]\s*=\s*\{(.*?)\}\s*;",
                      src, re.S)
        if not m:
            return None, muls
        toks = [t.strip() for t in m.group(1).split(",") if t.strip()]
        rows, foresight = [], False
        for i in range(0, len(toks) - 2, 3):
            a, b, mul = toks[i:i + 3]
            if a == "TYPE_ENDTABLE":
                break
            if a == "TYPE_FORESIGHT":
                foresight = True
                continue
            val = muls.get(mul)
            rows.append({
                "attacker": a, "defender": b, "multiplier": mul,
                "factor": (val / normal) if isinstance(val, int) else None,
                "ignored_after_foresight": foresight,
            })
        return rows, muls

    def limits(self, wrap_fields: Iterable[str] = ()) -> dict:
        """The engine limits, as exported in ``engine_limits``.

        *wrap_fields*: Pokedex fields the project already stores negative
        values in (see ``negative_dex_fields``)."""
        wrap_fields = set(wrap_fields)

        def fields(struct, wrap=()):
            out = {}
            for name, f in struct.items():
                if f.pointer:
                    continue
                r = f.range(name in wrap)
                out[name] = {"c_type": f.describe(),
                             "min": r[0] if r else None,
                             "max": r[1] if r else None}
                if f.array:
                    out[name]["length"] = f.array
            return out
        return {
            "evos_per_mon": self.evos_per_mon,
            "max_level": self.max_level,
            "pokemon_name_length": self.name_length,
            "category_name_max_bytes": self.category_bytes,
            "dex_description_max_lines": self.dex_max_lines,
            "dex_description_line_chars": self.dex_line_chars,
            "max_level_up_moves_relearnable": self.level_up_readers.relearner,
            "egg_moves_array_count": self.egg_moves_array_count,
            "level_up_level_max": self.level_up_level_max,
            "level_up_move_id_max": self.level_up_move_id_max,
            "innate_slots": (self.innate_slots if self.supports_innates
                             else None),
            "species_info_fields": fields(self.species_struct),
            "pokedex_entry_fields": fields(self.dex_struct, wrap_fields),
            "evolution_fields": fields(self.evo_struct),
        }


# ── reading the editor's data ───────────────────────────────────────────────

def negative_dex_fields(natdex) -> set[str]:
    """Pokedex size fields the project already stores a negative number in.

    Those fields are unsigned in C, and a negative initialiser wraps (vanilla
    writes ``trainerOffset = -2``). Where the project itself does that, a
    negative import value is accepted down to -(2^(bits-1)); elsewhere the
    unsigned range applies.
    """
    out = set()
    for e in natdex or []:
        if isinstance(e, dict):
            for k in POKEDEX_SIZE_FIELDS:
                if _is_int(e.get(k)) and e[k] < 0:
                    out.add(k)
    return out


class _Data:
    """Uniform access to the editor's data manager (``source_data``)."""

    def __init__(self, manager):
        self.m = manager
        self.species = manager.get_pokemon_data()
        # const -> (base, form or None)
        self.index: dict[str, tuple[str, str | None]] = {}
        for base, rec in self.species.items():
            if not isinstance(rec, dict) or not base.startswith("SPECIES_"):
                continue
            self.index.setdefault(base, (base, None))
            for fc, frec in (rec.get("forms") or {}).items():
                if isinstance(frec, dict) and fc.startswith("SPECIES_"):
                    self.index.setdefault(fc, (base, fc))
        pe = manager.data.get("pokemon_evolutions")
        self.evo_table = pe.data if (pe is not None and isinstance(
            getattr(pe, "data", None), dict)) else None
        pm = manager.data.get("pokemon_moves")
        pmd = getattr(pm, "data", None) if pm is not None else None
        self.moves_data = pmd if isinstance(pmd, dict) else {}
        self.species_moves = self.moves_data.get("species_moves")
        if not isinstance(self.species_moves, dict):
            self.species_moves = None
        self.moves = manager.get_pokemon_moves() or {}
        self.abilities = manager.get_pokemon_abilities() or {}
        raw_items = manager.get_pokemon_items() or {}
        if isinstance(raw_items, list):
            self.items = {e.get("itemId"): e for e in raw_items
                          if isinstance(e, dict) and e.get("itemId")}
        else:
            self.items = dict(raw_items)
        get_const = getattr(manager, "get_constant", None)
        cget = (lambda k: (get_const(k) or {})) if callable(get_const) \
            else (lambda k: {})
        self.types = cget("types")
        self.evo_methods = cget("evolution_types")
        self.egg_groups = cget("egg_groups")
        self.growth_rates = cget("growth_rates")
        sg = manager.data.get("species_graphics")
        self.graphics = getattr(sg, "data", None) or {}
        pd = manager.data.get("pokedex")
        pdd = getattr(pd, "data", None) if pd is not None else None
        self.natdex = pdd.get("national_dex") if isinstance(pdd, dict) else None
        self.pokedex = pdd if isinstance(pdd, dict) else None
        # The Regional Pokedex: the engine's Hoenn ordering and how many of
        # its entries are in the dex (the model the Regional Dex tab and the
        # species page's "In Regional Dex" tick both edit).
        order = (pdd or {}).get("hoenn_order") if isinstance(pdd, dict) \
            else None
        count = (pdd or {}).get("regional_count") if isinstance(pdd, dict) \
            else None
        self.hoenn = ((order, count) if isinstance(order, list) and order
                      and _is_int(count) else None)
        self.hoenn_error = (pdd or {}).get("hoenn_dex_error") \
            if isinstance(pdd, dict) else None

    def record(self, const):
        base, form = self.index[const]
        rec = self.species[base]
        return rec if form is None else rec["forms"][form]

    def info(self, const) -> dict:
        si = self.record(const).get("species_info")
        return si if isinstance(si, dict) else {}

    def dex_entry(self, const):
        if self.index.get(const, (None, "x"))[1] is not None:
            return None
        for e in self.natdex or []:
            if isinstance(e, dict) and e.get("species") == const:
                return e
        return None

    def evolutions(self, const):
        return self.m.get_evolutions(const) or []

    def has_evo_row(self, const) -> bool:
        if self.evo_table is not None:
            return const in self.evo_table
        return "evolutions" in self.info(const)

    def learnset(self, const):
        if self.species_moves is None:
            return None
        return self.species_moves.get(const)

    def hoenn_index(self, const):
        """Position of a base species in the Hoenn ordering, or None."""
        if self.hoenn is None or self.index.get(const, (None, "x"))[1]:
            return None
        nat = self.record(const).get("dex_constant")
        if not nat:
            return None
        for i, e in enumerate(self.hoenn[0]):
            if isinstance(e, dict) and e.get("dex_constant") == nat:
                return i
        return None


def _identity(d: _Data, const: str, facts: "ProjectFacts | None" = None
              ) -> dict:
    base, form = d.index[const]
    rec = d.record(const)
    si = d.info(const)
    name = si.get("speciesName")
    if not isinstance(name, str) or not name:
        name = rec.get("name")
    ident = {"constant": const, "name": name}
    sid = facts.species_ids.get(const) if facts is not None else None
    if sid is not None:
        ident["species_id"] = sid
    if form is None:
        if rec.get("dex_constant") is not None:
            ident["national_dex_constant"] = rec.get("dex_constant")
        if rec.get("dex_num") is not None:
            ident["national_dex_number"] = rec.get("dex_num")
    else:
        ident["form_of"] = base
    return ident


def _learnset_sections(entries) -> dict:
    """Split one species' stored learnset into the exported sections."""
    out = {g: [] for g in LEARNSET_GROUPS}
    out["other_learnset_entries"] = []
    for e in entries or []:
        if not isinstance(e, dict):
            out["other_learnset_entries"].append(copy.deepcopy(e))
            continue
        method = str(e.get("method") or "").upper()
        extras = {k: copy.deepcopy(v) for k, v in e.items()
                  if k not in ("move", "method", "value")}
        if method == "LEVEL":
            out["level_up_moves"].append(
                {"level": e.get("value"), "move": e.get("move"), **extras})
        elif method in ("TM", "HM"):
            obj = {"machine": e.get("value"), "move": e.get("move")}
            mach = str(e.get("value") or "")
            if not mach.upper().startswith(method) or \
                    e.get("method") != method:
                obj["method"] = e.get("method")
            out["tm_hm_moves"].append({**obj, **extras})
        elif method in ("TUTOR", "EGG"):
            group = "tutor_moves" if method == "TUTOR" else "egg_moves"
            obj = {"move": e.get("move")}
            if e.get("value") != "" or e.get("method") != method:
                obj["value"] = e.get("value")
            if e.get("method") != method:
                obj["method"] = e.get("method")
            out[group].append({**obj, **extras})
        else:
            out["other_learnset_entries"].append(copy.deepcopy(e))
    return out


def _entry_from_object(group: str, obj: dict) -> dict:
    """The stored learnset entry an exported object stands for."""
    rest = {k: v for k, v in obj.items()
            if k not in ("move", "level", "machine", "method", "value")}
    if group == "level_up_moves":
        entry = {"move": obj.get("move"), "method": "LEVEL",
                 "value": obj.get("level")}
    elif group == "tm_hm_moves":
        mach = obj.get("machine")
        method = obj.get("method") or (
            "HM" if str(mach or "").upper().startswith("HM") else "TM")
        entry = {"move": obj.get("move"), "method": method, "value": mach}
    else:
        method = obj.get("method") or (
            "TUTOR" if group == "tutor_moves" else "EGG")
        entry = {"move": obj.get("move"), "method": method,
                 "value": obj.get("value", "")}
    entry.update(rest)
    return entry


def _assets(d: _Data, const: str) -> dict:
    name = _camel(const)
    out = {}
    for key, prefix in (("front_pic", "gMonFrontPic_"),
                        ("back_pic", "gMonBackPic_"),
                        ("palette", "gMonPalette_"),
                        ("shiny_palette", "gMonShinyPalette_"),
                        ("icon", "gMonIcon_"),
                        ("footprint", "gMonFootprint_")):
        sym = prefix + name
        info = d.graphics.get(sym)
        if isinstance(info, dict):
            out[key] = {"symbol": sym, **copy.deepcopy(info)}
    return out


def clean_innates(value) -> list:
    """The innates a species really has: its slots without ``ABILITY_NONE``.

    The editor keeps at least three slots in memory, padding with
    ``ABILITY_NONE``; the game's innate table holds only the real ones (and no
    row at all for a species with none). So ``[]`` means "no innates"."""
    return [a for a in (value if isinstance(value, list) else [])
            if a and a != "ABILITY_NONE"]


def project_unsupported(d: _Data, facts: ProjectFacts) -> dict:
    """Editable groups the whole PROJECT cannot have, with the reason."""
    out = {}
    if not facts.supports_innates:
        out["innates"] = ("this project has no innate ability system "
                          "(NUM_INNATE_SLOTS / GetBattlerInnate)")
    egg = _egg_model(d, facts)
    if not egg.editable:
        out["egg_species"] = ("this project has no Egg Species table, so "
                              "its eggs follow its own GetEggSpecies: "
                              + egg.status.detail)
    if d.hoenn is None:
        out["dex_membership"] = (
            "the game's Regional Pokedex could not be read"
            + (f": {d.hoenn_error}" if d.hoenn_error else ""))
    return out


def _egg_model(d: _Data, facts: ProjectFacts):
    """The editor's live Egg Species table (unsaved edits included)."""
    model = getattr(d, "_egg", None)
    if model is None:
        from core import egg_species as es
        model = d._egg = es.attached(d.m, facts.root)
    return model


def _innate_reason(d: _Data, facts: ProjectFacts, const: str):
    base, form = d.index[const]
    if not facts.supports_innates:
        return None   # project-wide, reported once at the top
    if form is not None:
        return (f"alternate forms use their base species' innates "
                f"({base}); the innate table has rows for base species only")
    if const in facts.no_innate_row:
        sid = facts.species_ids.get(const)
        return ("its species ID" + (f" ({sid})" if sid is not None else "")
                + " is past the end of the innate table, which has one row "
                "per species up to NUM_SPECIES"
                + (f" ({facts.num_species})" if facts.num_species else ""))
    return False


def _evo_reason(d: _Data, facts: ProjectFacts, const: str):
    """False when the species can have evolutions, else why not."""
    if d.has_evo_row(const):
        return False
    sid = facts.species_ids.get(const)
    rows = facts.evo_table_rows
    if sid is not None and rows is not None:
        if sid < rows:
            return False
        return (f"its species ID ({sid}) is past the end of the game's "
                f"evolution table, gEvolutionTable[{facts.evo_table_dim}] "
                f"({rows} rows)")
    base, form = d.index[const]
    if form is None and const not in facts.form_consts:
        return False
    return "it has no row in the game's evolution table"


def _dex_reason(d: _Data, const: str):
    base, form = d.index[const]
    if form is not None:
        return (f"alternate forms share their base species' Pokedex entry "
                f"({base})")
    if d.dex_entry(const) is None:
        return "it is not in the National Pokedex"
    return False


def _membership_reason(d: _Data, const: str):
    if d.hoenn is None:
        return None   # project-wide
    reason = _dex_reason(d, const)
    if reason:
        return reason
    if d.hoenn_index(const) is None:
        return "it has no place in the game's Hoenn (Regional) Pokedex order"
    return False


def _form_data(d: _Data, facts: ProjectFacts, const: str) -> dict:
    """How a species is tied to its forms: the forms the editor keeps under
    a base species, and the game's form species / form change tables."""
    base, form = d.index[const]
    rec = d.record(const)
    si = d.info(const)
    out: dict = {}
    if form is None:
        forms = [fc for fc, fr in (rec.get("forms") or {}).items()
                 if isinstance(fr, dict)] if isinstance(
                     rec.get("forms"), dict) else []
        if forms:
            out["forms"] = forms
    name = si.get("formSpeciesIdTable")
    if not isinstance(name, str) or not name:
        name = next((t for t, members in facts.form_species_tables.items()
                     if const in members), None)
    if name:
        out["form_species_table"] = {
            "name": name,
            "members": copy.deepcopy(facts.form_species_tables.get(name))}
    name = si.get("formChangeTable")
    if isinstance(name, str) and name:
        out["form_change_table"] = {
            "name": name,
            "entries": copy.deepcopy(facts.form_change_tables.get(name))}
    return out


def record_unsupported(d: _Data, facts: ProjectFacts, const: str) -> dict:
    """Editable groups this species cannot have (beyond what the whole
    project lacks), with the reason, so a missing group is never mistaken
    for an empty one."""
    out = {}
    for g, reason in (("innates", _innate_reason(d, facts, const)),
                      ("evolutions", _evo_reason(d, facts, const)),
                      ("pokedex_entry", _dex_reason(d, const)),
                      ("pokedex_size", _dex_reason(d, const)),
                      ("dex_membership", _membership_reason(d, const))):
        if reason:
            out[g] = reason
    if d.species_moves is not None and d.learnset(const) is None:
        for g in LEARNSET_GROUPS:
            out[g] = "it has no learnset in the project data"
    return out


def record_derived(d: _Data, const: str, groups: dict) -> dict:
    """Read-only figures worked out from the data (never imported)."""
    out: dict = {}
    stats = groups.get("base_stats") or {}
    vals = [stats.get(k) for k in INFO_OBJECT_GROUPS["base_stats"]]
    if all(_is_int(v) for v in vals):
        out["base_stat_total"] = sum(vals)
    base, form = d.index[const]
    if form is None:
        out["in_national_dex"] = d.dex_entry(const) is not None
        idx = d.hoenn_index(const)
        if idx is not None:
            entry = d.hoenn[0][idx]
            out["hoenn_dex_constant"] = entry.get("hoenn_constant")
            out["regional_dex_number"] = (idx + 1 if idx < d.hoenn[1]
                                          else None)
    return out


def _record_groups(d: _Data, facts: ProjectFacts, const: str) -> dict:
    """Every group of one species/form, as exported (current values)."""
    base, form = d.index[const]
    si = d.info(const)
    rec = d.record(const)
    groups: dict = {}
    for g, keys in INFO_OBJECT_GROUPS.items():
        obj = {k: copy.deepcopy(si[k]) for k in keys if k in si}
        if obj:
            groups[g] = obj
    for g, key in INFO_LIST_GROUPS.items():
        if g == "innates":
            if _innate_reason(d, facts, const) is False:
                groups[g] = clean_innates(si.get("innates"))
            continue
        if key in si:
            groups[g] = copy.deepcopy(si[key])
    if _evo_reason(d, facts, const) is False:
        groups["evolutions"] = copy.deepcopy(d.evolutions(const))
    entries = d.learnset(const)
    if entries is not None:
        sections = _learnset_sections(entries)
        groups.update({g: sections[g] for g in LEARNSET_GROUPS})
        if sections["other_learnset_entries"]:
            groups["other_learnset_entries"] = \
                sections["other_learnset_entries"]
    entry = d.dex_entry(const)
    if entry is not None:
        cat = si.get("categoryName")
        if not (isinstance(cat, str) and cat.strip()):
            cat = entry.get("categoryName")
        desc = si.get("description")
        if not (isinstance(desc, str) and desc.strip()):
            desc = entry.get("descriptionText")
        pe = {}
        if cat is not None:
            pe["categoryName"] = cat
        if desc is not None:
            pe["description"] = desc
        if pe:
            groups["pokedex_entry"] = pe
        size = {k: copy.deepcopy(entry[k]) for k in POKEDEX_SIZE_FIELDS
                if k in entry}
        if size:
            groups["pokedex_size"] = size
    if _membership_reason(d, const) is False:
        idx = d.hoenn_index(const)
        groups["dex_membership"] = {"regional_dex": idx < d.hoenn[1]}
    egg = _egg_model(d, facts)
    if egg.editable:
        groups["egg_species"] = egg.egg_species(const)
    fd = _form_data(d, facts, const)
    if fd:
        groups["form_data"] = fd
    other = {k: copy.deepcopy(v) for k, v in si.items()
             if k not in _INFO_HANDLED}
    if other:
        groups["other_properties"] = other
    assets = _assets(d, const)
    if assets:
        groups["assets"] = assets
    handled = _RECORD_HANDLED if form is None else _FORM_RECORD_HANDLED
    # A base record's "pokedex" is the Pokedex cache copy; its fields are
    # exported through the pokedex_* groups, so it is in _RECORD_HANDLED.
    extras = {k: copy.deepcopy(v) for k, v in rec.items() if k not in handled}
    if extras:
        groups["record_extras"] = extras
    return groups


# ── export ──────────────────────────────────────────────────────────────────

def current_groups(manager, root: str, species: Iterable[str],
                   facts: ProjectFacts | None = None) -> dict:
    """``{species: {group: value}}`` for *species*, read exactly as the
    export reads them (the editor's in-memory data, unsaved edits included).
    Species the project lacks are left out. Reads only."""
    facts = facts or ProjectFacts(root)
    d = _Data(manager)
    return {c: _record_groups(d, facts, c) for c in species if c in d.index}


def species_constants(manager) -> list[str]:
    """Every species and form constant, in the project's own order."""
    d = _Data(manager)
    return [c for c in d.index if c != "SPECIES_NONE"]


def _move_number(d: _Data, facts: ProjectFacts, const):
    """The game's number for a move. The editor's own ids count from 1."""
    if const in facts.defined["moves"]:
        return facts.defined["moves"][const]
    info = d.moves.get(const)
    num = info.get("id") if isinstance(info, dict) else None
    return num - 1 if _is_int(num) else None


def _reference(d: _Data, facts: ProjectFacts) -> dict:
    moves = {}
    for const, info in d.moves.items():
        entry = copy.deepcopy(info) if isinstance(info, dict) else {"value": info}
        if "id" in entry:
            entry["id"] = _move_number(d, facts, const)
        entry["description"] = d.m.get_move_description(const) or \
            entry.get("description", "")
        moves[const] = entry
    items = copy.deepcopy(d.items)
    if facts.item_text_from_move:
        by_id = {_camel_move(m): e["description"] for m, e in moves.items()}
        for entry in items.values():
            if isinstance(entry, dict) and entry.get("moveId") in by_id:
                key = ("description_english" if "description_english" in entry
                       else "description")
                entry[key] = by_id[entry["moveId"]]
    return {
        "types": copy.deepcopy(d.types),
        "type_effectiveness": copy.deepcopy(facts.type_effectiveness),
        "type_effectiveness_multipliers": dict(facts.type_multipliers),
        "evolution_methods": copy.deepcopy(d.evo_methods),
        "egg_groups": copy.deepcopy(d.egg_groups),
        "growth_rates": copy.deepcopy(d.growth_rates),
        "body_colors": dict(facts.body_colors),
        "abilities": copy.deepcopy(d.abilities),
        "moves": moves,
        "items": items,
        "tm_hm": dict(facts.machines),
        "tutor_moves": list(facts.tutor_table),
    }


def source_drift(manager) -> dict[str, list[str]]:
    """What changed in the project's files after it was opened and is not in
    the editor yet: ``{"moves": [names], ...}``. Empty = up to date.

    Unsaved edits are not drift, and neither is what PorySuite saved."""
    from core.pokemon_data import PokemonItems
    out: dict[str, list[str]] = {}

    def compare(label, loaded, loaded_now, held, held_now):
        names = [k for k in dict.fromkeys([*loaded_now, *loaded])
                 if k != "SPECIES_NONE"     # never exported; its tables are
                 # often another species' own
                 and not _same(loaded.get(k), loaded_now.get(k))
                 and not _same(held.get(k), held_now.get(k))]
        if names:
            out[label] = names

    for key, plugin in manager.data.items():
        base, held = getattr(plugin, "_c_baseline", None), plugin.data
        extractor = getattr(plugin, "EXTRACTOR", None)
        if extractor is None:
            continue
        if key == "pokemon_items":
            norm = PokemonItems._normalize_items
            try:
                with open(extractor.get_data_file_path(),
                          encoding="utf-8") as fh:
                    disk = norm(json.load(fh))
            except (OSError, ValueError):
                continue
            base, held = norm(base), norm(held)
            if disk and base and held:
                compare("items", base, disk, held, disk)
            continue
        if not isinstance(base, dict) or not isinstance(held, dict):
            continue
        base_now = extractor.refreshed(base)
        if base_now is base:
            continue
        held_now = extractor.refreshed(held)
        parts = _DRIFT_PARTS.get(key)
        if key == "species_data":
            base, base_now, held, held_now = (
                {c: _without_copies(manager, rec) for c, rec in x.items()}
                for x in (base, base_now, held, held_now))
        if parts is None:
            compare(key.removeprefix("pokemon_"), base, base_now, held,
                    held_now)
            continue
        for part, label in parts.items():
            compare(label, *({e.get("species"): e for e in v}
                             if isinstance(v, list) else v
                             for v in (x.get(part) or {} for x in
                                       (base, base_now, held, held_now))))
    return out


def _without_copies(manager, rec):
    """A species record without its second copies of the Pokedex entry and
    the evolutions. They are filled in when the files are read and do not
    follow an edit; both are compared through the data they are copied from."""
    if not isinstance(rec, dict):
        return rec
    rec = {k: v for k, v in rec.items() if k != "pokedex"}
    info = rec.get("species_info")
    if isinstance(info, dict) and "pokemon_evolutions" in manager.data:
        rec["species_info"] = {k: v for k, v in info.items()
                               if k != "evolutions"}
    if isinstance(rec.get("forms"), dict):
        rec["forms"] = {c: _without_copies(manager, f)
                        for c, f in rec["forms"].items()}
    return rec


def drift_for(d: _Data, drift: dict, species: Iterable[str]) -> dict:
    """The part of *drift* that concerns *species*: what changed for other
    species is left out. Shared tables (moves, items...) always count."""
    mine = set(species)
    mine |= {d.index[c][0] for c in mine if c in d.index}   # a form's base
    out = {label: [n for n in names
                   if not str(n).startswith("SPECIES_") or n in mine]
           for label, names in drift.items()}
    return {label: names for label, names in out.items() if names}


#: Editor data made of several tables: table -> name in the report.
_DRIFT_PARTS = {
    "pokemon_moves": {"moves": "moves",
                      "move_descriptions": "move_descriptions",
                      "species_moves": "learnsets"},
    "pokemon_constants": {"types": "types",
                          "evolution_types": "evolution_methods",
                          "egg_groups": "egg_groups",
                          "growth_rates": "growth_rates"},
    "pokedex": {"national_dex": "pokedex"},
}


def _source_check(d: _Data, facts: ProjectFacts, reference: dict,
                  records: dict, drift: dict | None) -> dict:
    """What the reader of an export has to know about its completeness."""
    counts, no_entry, undefined = {}, {}, {}
    for kind, defined in facts.defined.items():
        table = reference[kind]
        counts[kind] = len(table)
        have = {defined[c] for c in table if c in defined}
        # Two names for one number are one thing; 0xFFFF is "no such move".
        gone = [c for c, n in defined.items()
                if n not in have and n != 0xFFFF]
        extra = [c for c in table if defined and c not in defined]
        if gone:
            no_entry[kind] = gone
        if extra:
            undefined[kind] = extra
    used = {"moves": list(reference["tm_hm"].values())
            + list(reference["tutor_moves"] or []),
            "abilities": [], "items": []}
    for rec in records.values():
        for g in LEARNSET_GROUPS:
            used["moves"] += [e.get("move") for e in rec.get(g) or []]
        for g in ("abilities", "innates"):
            used["abilities"] += rec.get(g) or []
        used["items"] += (rec.get("held_items") or {}).values()
        used["items"] += [e.get("param") for e in rec.get("evolutions") or []]
    missing = {}
    for kind, names in used.items():
        prefix = {"moves": "MOVE_", "abilities": "ABILITY_",
                  "items": "ITEM_"}[kind]
        gone = [n for n in dict.fromkeys(names) if isinstance(n, str)
                and n.startswith(prefix) and n not in reference[kind]
                and n != prefix + "NONE"]
        if gone:
            missing[kind] = gone
    return {
        "complete": not (missing or drift or "moves" in no_entry
                         or "abilities" in no_entry),
        "exported": counts,
        "used_but_not_listed": missing,
        "changed_since_opening": drift,
        "defined_without_data": no_entry,
        "not_defined_in_source": undefined,
    }


def source_check_text(check: dict) -> str:
    """Plain-English warning for an export that is not complete, or ""."""
    def names(table):
        return "\n".join(
            f"  {k.replace('_', ' ')}: {len(v)} ("
            + ", ".join(map(str, v[:4])) + (", ..." if len(v) > 4 else "")
            + ")" for k, v in table.items())
    parts = []
    if check["changed_since_opening"]:
        parts.append("The project's files changed after it was opened, and "
                     "the editor still holds the older data. Press F5 first "
                     "(save your edits before that).\n"
                     + names(check["changed_since_opening"]))
    if check["used_but_not_listed"]:
        parts.append("Used by the exported data, but the project's lists "
                     "have no entry for them:\n"
                     + names(check["used_but_not_listed"]))
    hollow = {k: v for k, v in check["defined_without_data"].items()
              if k != "items"}     # unused item numbers are normal
    if hollow:
        parts.append("Defined by the project, but without data:\n"
                     + names(hollow))
    return "\n\n".join(parts)


def export_species(manager, root: str, species: Iterable[str] | None = None,
                   *, app_version: str = "", project_name: str = "",
                   family: bool = False,
                   facts: ProjectFacts | None = None,
                   check_source: bool = True) -> dict:
    """The export document for *species* (None = the whole roster).
    *family*: they are one evolution family, which the file then says.

    *check_source*: also compare the editor's data with the files on disk as
    they are now (``source_check`` in the document).

    Reads only. Unknown constants raise ValueError before anything is built.
    """
    facts = facts or ProjectFacts(root)
    d = _Data(manager)
    every = [c for c in d.index if c != "SPECIES_NONE"]
    chosen = every if species is None else list(species)
    unknown = [c for c in chosen if c not in d.index]
    if unknown:
        raise ValueError("Not species of this project: " + ", ".join(unknown))
    records = {}
    for const in chosen:
        groups = _record_groups(d, facts, const)
        rec = {"identity": _identity(d, const, facts)}
        rec.update({g: groups[g] for g in ALL_GROUPS if g in groups})
        derived = record_derived(d, const, groups)
        if derived:
            rec["derived"] = derived
        unsupported = record_unsupported(d, facts, const)
        if unsupported:
            rec["unsupported"] = unsupported
        rec["fingerprints"] = {g: fingerprint(groups[g])
                               for g in ALL_GROUPS if g in groups}
        records[const] = rec
    reference = _reference(d, facts)
    scope = ("all" if species is None else
             "single" if len(chosen) == 1 else
             "family" if family else "selection")
    doc = {
        "schema": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "generator": {"application": "PorySuite-Z", "version": app_version},
        "exported_at": datetime.datetime.now().astimezone().isoformat(
            timespec="seconds"),
        "project": {"name": project_name},
        "scope": scope,
        "engine_limits": facts.limits(negative_dex_fields(d.natdex)),
    }
    unsupported = project_unsupported(d, facts)
    if unsupported:
        doc["unsupported"] = unsupported
    doc.update({
        "source_check": _source_check(
            d, facts, reference, records,
            drift_for(d, source_drift(manager), chosen)
            if check_source else None),
        "reference": reference,
        "reference_fingerprints": {k: fingerprint(v)
                                   for k, v in reference.items()},
        "species": records,
    })
    return doc


def dumps(doc: dict) -> str:
    """The document as readable JSON text (2-space indent, UTF-8)."""
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def write_export(doc: dict, path: str) -> None:
    """Write the document to *path* (a file the user chose, never the
    project): to a temporary file first, then moved into place."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dumps(doc))
    os.replace(tmp, path)


# ── import: reading the file ────────────────────────────────────────────────

class ImportFileError(ValueError):
    """The file is not a species data document this version can read."""


def load_document(path: str) -> dict:
    """Parse *path*. Raises ImportFileError with a plain-English reason."""
    def no_dupes(pairs):
        seen = {}
        for k, v in pairs:
            if k in seen:
                raise ImportFileError(
                    f'the key "{k}" appears twice in one object; JSON readers '
                    "would silently keep only one of them")
            seen[k] = v
        return seen
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except UnicodeDecodeError as exc:
        raise ImportFileError(f"the file is not UTF-8 text ({exc})") from exc
    except OSError as exc:
        raise ImportFileError(f"the file could not be read ({exc})") from exc
    try:
        doc = json.loads(text, object_pairs_hook=no_dupes)
    except ImportFileError:
        raise
    except ValueError as exc:
        raise ImportFileError(f"the file is not valid JSON ({exc})") from exc
    return doc


# ── import: planning ────────────────────────────────────────────────────────

@dataclass
class Problem:
    species: str
    group: str
    path: str
    message: str

    def text(self) -> str:
        where = " > ".join(p for p in (self.species, self.path) if p)
        return f"{where}: {self.message}" if where else self.message


@dataclass
class Change:
    species: str
    group: str
    path: str
    before: Any
    after: Any


@dataclass
class ImportPlan:
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    #: species -> group -> the value to apply
    _apply: dict = field(default_factory=dict)
    #: species -> group -> fingerprint of the current value the plan was
    #: made against (apply refuses when it no longer holds)
    _basis: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def changed_species(self) -> list[str]:
        return list(self._apply)

    def changed_groups(self, species: str) -> list[str]:
        return list(self._apply.get(species, {}))


class _Checker:
    """Validation for one plan: collects problems, never raises."""

    def __init__(self, d: _Data, facts: ProjectFacts, plan: ImportPlan):
        self.d, self.f, self.plan = d, facts, plan
        self.species_set = set(d.index)
        self.move_set = {m for m in d.moves if isinstance(m, str)}
        self.item_set = {i for i in d.items if isinstance(i, str)}
        self.ability_set = {a for a in d.abilities if isinstance(a, str)}
        self.known_consts = (self.species_set | self.move_set | self.item_set
                             | self.ability_set | set(d.types))
        self.evo_keys = {"method", "param", "targetSpecies"}
        if d.evo_table is not None:
            for rows in d.evo_table.values():
                for r in rows or []:
                    if isinstance(r, dict):
                        self.evo_keys |= set(r)
        self.learn_extra = set()
        for rows in (d.species_moves or {}).values():
            for e in rows or []:
                if isinstance(e, dict):
                    self.learn_extra |= set(e)
        self.learn_extra -= {"move", "method", "value"}

    def err(self, sp, group, path, msg):
        self.plan.errors.append(Problem(sp, group, path, msg))

    def warn(self, sp, group, path, msg):
        self.plan.warnings.append(Problem(sp, group, path, msg))

    # ── numbers ──
    def number(self, sp, group, path, value, cfield: CField | None,
               allow_wrap=False, lo=None, hi=None) -> bool:
        if not _is_int(value):
            self.err(sp, group, path, f"must be a whole number, not "
                     f"{json.dumps(value, ensure_ascii=False)}")
            return False
        rng = (lo, hi) if lo is not None else (
            cfield.range(allow_wrap) if cfield else None)
        if rng is None:
            self.err(sp, group, path, "the project's header does not say how "
                     "big this field is, so the value cannot be checked and "
                     "was not imported")
            return False
        if not (rng[0] <= value <= rng[1]):
            what = ("the usable range" if lo is not None
                    else "the range the game can store here")
            self.err(sp, group, path, f"{value} is outside {what} "
                     f"({rng[0]}..{rng[1]})")
            return False
        return True

    def const_in(self, sp, group, path, value, valid, what) -> bool:
        if not isinstance(value, str) or not value:
            self.err(sp, group, path, f"must be {what} constant name, not "
                     f"{json.dumps(value, ensure_ascii=False)}")
            return False
        if value not in valid:
            self.err(sp, group, path, f'"{value}" is not {what} defined in '
                     "this project")
            return False
        return True

    def const_fits(self, sp, group, path, value, table, cfield) -> bool:
        """The constant's numeric value must fit the C field it goes in."""
        info = table.get(value) if isinstance(table, dict) else None
        num = None
        if isinstance(info, dict):
            num = info.get("value", info.get("id"))
        if cfield is None or not _is_int(num):
            return True
        rng = cfield.range()
        if rng and not (rng[0] <= num <= rng[1]):
            self.err(sp, group, path, f"{value} has the value {num}, which "
                     f"does not fit this field ({cfield.describe()}, "
                     f"{rng[0]}..{rng[1]})")
            return False
        return True

    # ── text ──
    def text(self, sp, group, path, value, *, max_bytes=None,
             multiline=False, line_chars=None, max_lines=None) -> bool:
        if not isinstance(value, str):
            self.err(sp, group, path, "must be text")
            return False
        if "\r" in value:
            self.err(sp, group, path, "contains a carriage return; use \\n "
                     "for a new line")
            return False
        if not multiline and "\n" in value:
            self.err(sp, group, path, "must be a single line")
            return False
        for bad in ('"', "\\"):
            if bad in value:
                self.err(sp, group, path, f"contains {bad}, which cannot be "
                         "written into the game's text source as it is")
                return False
        tb = self.f.text_bytes
        if tb is None:
            self.err(sp, group, path, "the project's charmap.txt could not be "
                     "read, so the characters cannot be checked")
            return False
        lines = value.split("\n")
        for ln in lines:
            i = 0
            while i < len(ln):
                ch = ln[i]
                if ch == "{":
                    close = ln.find("}", i + 1)
                    tok = ln[i:close + 1] if close > 0 else ln[i:]
                    if close < 0 or tb.encoded_len(tok) is None:
                        self.err(sp, group, path, f'"{tok}" is not a text code '
                                 "this project's charmap defines")
                        return False
                    i = close + 1
                    continue
                if tb.encoded_len(ch) is None:
                    self.err(sp, group, path, f'the character "{ch}" is not in '
                             "this project's charmap, so the game cannot show "
                             "it")
                    return False
                i += 1
        if max_bytes is not None:
            used = tb.encoded_len(value)
            if used is None or used > max_bytes:
                self.err(sp, group, path, f"is {used} bytes long; the game "
                         f"holds at most {max_bytes}")
                return False
        if max_lines is not None and len(lines) > max_lines:
            self.err(sp, group, path, f"has {len(lines)} lines; the Pokedex "
                     f"shows at most {max_lines}")
            return False
        if line_chars is not None:
            for n, ln in enumerate(lines, 1):
                if len(ln) > line_chars:
                    self.err(sp, group, path, f"line {n} has {len(ln)} "
                             f"characters; this project's descriptions fit "
                             f"{line_chars} per line")
                    return False
        return True


def _check_info_field(c: _Checker, sp, group, key, value, current) -> bool:
    """Validate one species_info field value."""
    f = c.f.species_struct.get(key)
    path = f"{group}.{key}"
    d = c.d
    if key in ("itemCommon", "itemRare"):
        return c.const_in(sp, group, path, value, c.item_set, "an item")
    if key == "growthRate":
        return (c.const_in(sp, group, path, value, d.growth_rates,
                           "a growth rate")
                and c.const_fits(sp, group, path, value, d.growth_rates, f))
    if key == "bodyColor":
        if not c.f.body_colors:
            c.err(sp, group, path, "the project's BODY_COLOR_ list could not "
                  "be read, so the value cannot be checked")
            return False
        return (c.const_in(sp, group, path, value, c.f.body_colors,
                           "a body colour")
                and c.const_fits(sp, group, path, value,
                                 {k: {"value": v} for k, v in
                                  c.f.body_colors.items()}, f))
    if key == "noFlip":
        if value not in ("TRUE", "FALSE"):
            c.err(sp, group, path, 'must be "TRUE" or "FALSE"')
            return False
        return True
    if key in ("types", "eggGroups"):
        table = d.types if key == "types" else d.egg_groups
        what = "a type" if key == "types" else "an egg group"
        return _check_fixed_list(c, sp, group, path, value, current, f,
                                 table, what)
    return c.number(sp, group, path, value, f)


def _check_fixed_list(c, sp, group, path, value, current, f, table, what):
    if not isinstance(value, list):
        c.err(sp, group, path, "must be a list")
        return False
    want = len(current) if isinstance(current, list) else (
        f.array if f else None)
    if want is None:
        c.err(sp, group, path, "the number of slots could not be read from "
              "the project, so the list cannot be checked")
        return False
    if len(value) != want:
        c.err(sp, group, path, f"must have exactly {want} entries (it has "
              f"{len(value)}); the slots are fixed")
        return False
    ok = True
    for i, v in enumerate(value):
        p = f"{path}[{i}]"
        ok = (c.const_in(sp, group, p, v, table, what)
              and c.const_fits(sp, group, p, v, table, f)) and ok
    return ok


def _check_ability_list(c, sp, group, value, current, cfield, slots_hint):
    path = group
    if not isinstance(value, list):
        c.err(sp, group, path, "must be a list")
        return False
    if group == "abilities":
        want = len(current) if isinstance(current, list) else (
            cfield.array if cfield else None)
        if want is None:
            c.err(sp, group, path, "the number of ability slots could not be "
                  "read from the project")
            return False
        if len(value) != want:
            c.err(sp, group, path, f"must have exactly {want} entries (it has "
                  f"{len(value)}); the slots are fixed")
            return False
    else:
        cap = max(slots_hint or 0, len(current) if isinstance(current, list)
                  else 0)
        if len(value) > cap:
            c.err(sp, group, path, f"has {len(value)} entries; this project "
                  f"has {cap} innate slots")
            return False
    ok = True
    for i, v in enumerate(value):
        p = f"{path}[{i}]"
        ok = (c.const_in(sp, group, p, v, c.ability_set, "an ability")
              and c.const_fits(sp, group, p, v, c.d.abilities, cfield)) and ok
    return ok


def _check_evolutions(c: _Checker, sp, value, current) -> bool:
    g = "evolutions"
    if not isinstance(value, list):
        c.err(sp, g, g, "must be a list (use [] for no evolutions)")
        return False
    ok = True
    cap = c.f.evos_per_mon
    if cap is None:
        c.err(sp, g, g, "EVOS_PER_MON could not be read from the project, so "
              "the number of evolutions cannot be checked")
        ok = False
    elif len(value) > cap:
        c.err(sp, g, g, f"has {len(value)} evolutions; the game has room for "
              f"{cap} (EVOS_PER_MON)")
        ok = False
    existing = [r for r in current or [] if isinstance(r, dict)]
    param_f = c.f.evo_struct.get("param")
    for i, row in enumerate(value):
        p = f"{g}[{i}]"
        if not isinstance(row, dict):
            c.err(sp, g, p, "must be an object with method, param and "
                  "targetSpecies")
            ok = False
            continue
        if any(_same(row, e) for e in existing):
            continue  # already in the project exactly as it is
        extra = set(row) - c.evo_keys
        if extra:
            c.err(sp, g, p, "has fields this project's evolutions do not use: "
                  + ", ".join(sorted(extra)))
            ok = False
            continue
        missing = [k for k in ("method", "param", "targetSpecies")
                   if k not in row]
        if missing:
            c.err(sp, g, p, "is missing " + ", ".join(missing))
            ok = False
            continue
        method, param, target = row["method"], row["param"], row["targetSpecies"]
        if not c.const_in(sp, g, p + ".targetSpecies", target,
                          c.species_set - {"SPECIES_NONE"}, "a species"):
            ok = False
        if not c.const_in(sp, g, p + ".method", method, c.d.evo_methods,
                          "an evolution method"):
            ok = False
            continue
        pp = p + ".param"
        if method in EVO_NO_PARAM_METHODS:
            if not (_is_int(param) or isinstance(param, str) and param):
                c.err(sp, g, pp, "must be a number (the game ignores it for "
                      f"{method}; use 0)")
                ok = False
            elif _is_int(param):
                ok = c.number(sp, g, pp, param, param_f) and ok
        elif method in EVO_ITEM_METHODS:
            ok = c.const_in(sp, g, pp, param, c.item_set - {"ITEM_NONE"},
                            "an item") and ok
        elif method in EVO_LEVEL_METHODS or method in EVO_BEAUTY_METHODS:
            if method in EVO_LEVEL_METHODS:
                if c.f.max_level is None:
                    c.err(sp, g, pp, "MAX_LEVEL could not be read from the "
                          "project")
                    ok = False
                    continue
                lo, hi = 1, c.f.max_level
            else:
                lo, hi = 0, 255
            ok = c.number(sp, g, pp, param, None, lo=lo, hi=hi) and ok
        else:
            # A method PorySuite has no rule for: a number that fits the
            # field, or a constant the project defines.
            if _is_int(param):
                ok = c.number(sp, g, pp, param, param_f) and ok
            elif isinstance(param, str) and param in c.known_consts:
                pass
            else:
                c.err(sp, g, pp, f"{json.dumps(param, ensure_ascii=False)} is "
                      "neither a number nor a constant this project defines")
                ok = False
    return ok


def _check_learnset(c: _Checker, sp, group, value, current_objs) -> bool:
    if not isinstance(value, list):
        c.err(sp, group, group, "must be a list (use [] to clear it)")
        return False
    present = {
        "level_up_moves": c.f.level_up_species,
        "tm_hm_moves": c.f.tmhm_species,
        "tutor_moves": c.f.tutor_species,
    }.get(group)
    if present is not None and sp not in present:
        if group == "level_up_moves":
            c.err(sp, group, group, "the game's level-up learnset table has "
                  "no room for this species, so PorySuite cannot write it")
        else:
            c.err(sp, group, group, "this species has no entry in the game's "
                  f"{'TM/HM' if group == 'tm_hm_moves' else 'tutor'} "
                  "learnset table, so PorySuite cannot write it")
        return False
    ok = True
    allowed = {"level_up_moves": {"level", "move"},
               "tm_hm_moves": {"machine", "move", "method"},
               "tutor_moves": {"move", "value", "method"},
               "egg_moves": {"move", "value", "method"}}[group] | c.learn_extra
    seen = set()
    for i, obj in enumerate(value):
        p = f"{group}[{i}]"
        if not isinstance(obj, dict):
            c.err(sp, group, p, "must be an object")
            ok = False
            continue
        unknown = set(obj) - allowed
        if unknown:
            c.err(sp, group, p, "has fields this project's learnsets do not "
                  "use: " + ", ".join(sorted(unknown)))
            ok = False
            continue
        key = (obj.get("move"), obj.get("machine")) if group != \
            "level_up_moves" else None
        if key is not None:
            if key in seen:
                c.err(sp, group, p, f"{obj.get('move')} is listed twice; the "
                      "game stores this list as a set")
                ok = False
                continue
            seen.add(key)
        if any(_same(obj, o) for o in current_objs):
            continue  # already in the project exactly as it is
        move = obj.get("move")
        if not c.const_in(sp, group, p + ".move", move,
                          c.move_set - {"MOVE_NONE"}, "a move"):
            ok = False
            continue
        if group == "level_up_moves":
            if "level" not in obj:
                c.err(sp, group, p, "is missing level")
                ok = False
                continue
            hi = c.f.max_level
            if c.f.level_up_level_max is not None and hi is not None:
                hi = min(hi, c.f.level_up_level_max)
            if hi is None:
                c.err(sp, group, p + ".level", "MAX_LEVEL could not be read "
                      "from the project")
                ok = False
                continue
            ok = c.number(sp, group, p + ".level", obj["level"], None,
                          lo=0, hi=hi) and ok
            mid = _move_number(c.d, c.f, move)
            cap = c.f.level_up_move_id_max
            if _is_int(mid) and cap is not None and mid > cap:
                c.err(sp, group, p + ".move", f"{move} has the id {mid}; a "
                      f"level-up learnset entry holds ids up to {cap}")
                ok = False
        elif group == "tm_hm_moves":
            mach = obj.get("machine")
            if mach not in c.f.machines:
                c.err(sp, group, p + ".machine", f"{json.dumps(mach)} is not a "
                      "TM or HM this project defines")
                ok = False
                continue
            if c.f.machines[mach] != move:
                c.err(sp, group, p, f"{mach} teaches {c.f.machines[mach]}, not "
                      f"{move}")
                ok = False
                continue
            if "method" in obj and obj["method"] != mach[:2]:
                c.err(sp, group, p + ".method", f"must be {mach[:2]} for "
                      f"{mach}")
                ok = False
        elif group == "tutor_moves":
            if not c.f.tutor_readable:
                c.err(sp, group, p, "the project's tutor move table "
                      "could not be read")
                ok = False
            elif move not in c.f.tutor_table:
                c.err(sp, group, p + ".move", f"{move} is not in this "
                      "project's tutor move table")
                ok = False
            if obj.get("value", "") != "" or "method" in obj:
                c.err(sp, group, p, "value/method are only kept for entries "
                      "already in the project")
                ok = False
        elif group == "egg_moves":
            if obj.get("value", "") != "" or "method" in obj:
                c.err(sp, group, p, "value/method are only kept for entries "
                      "already in the project")
                ok = False
    if group == "egg_moves" and c.f.egg_moves_array_count is not None \
            and len(value) > c.f.egg_moves_array_count:
        c.err(sp, group, group, f"has {len(value)} egg moves; the game reads "
              f"at most {c.f.egg_moves_array_count} (EGG_MOVES_ARRAY_COUNT)")
        ok = False
    if group == "level_up_moves":
        for note in learnset_limits.notes(
                [o.get("move") for o in value if isinstance(o, dict)],
                c.f.level_up_readers):
            c.warn(sp, group, group,
                   f"has {len(value)} level-up moves. {note}")
    return ok


def plan_import(manager, root: str, doc: Any, *,
                species: Iterable[str] | None = None,
                groups: Iterable[str] | None = None,
                allow_conflicts: bool = False,
                facts: ProjectFacts | None = None,
                drift: dict | None = None) -> ImportPlan:
    """Check *doc* against the open project and work out the changes.

    *species* / *groups* limit the import (None = everything in the file /
    every editable group). *drift*: what ``source_drift`` found, to warn
    that the check ran against older data. Nothing is modified.
    """
    plan = ImportPlan()
    E = lambda msg, sp="", grp="", path="": plan.errors.append(  # noqa: E731
        Problem(sp, grp, path, msg))
    if not isinstance(doc, dict):
        E("the file does not contain a JSON object")
        return plan
    if doc.get("schema") != SCHEMA_ID:
        E(f'this is not a PorySuite-Z species data file (its "schema" is '
          f'{json.dumps(doc.get("schema"))}, expected "{SCHEMA_ID}")')
        return plan
    ver = doc.get("schema_version")
    if not _is_int(ver):
        E('"schema_version" must be a whole number')
        return plan
    if ver not in READABLE_VERSIONS:
        E(f"the file uses schema version {ver}; this version of PorySuite-Z "
          "reads versions " + ", ".join(map(str, READABLE_VERSIONS)))
        return plan
    unknown_top = set(doc) - _TOP_KEYS
    if unknown_top:
        E("the file has top-level keys this schema does not define: "
          + ", ".join(sorted(unknown_top)))
    recs = doc.get("species")
    if not isinstance(recs, dict):
        E('"species" must be an object keyed by species constant')
        return plan

    want_groups = list(EDITABLE_GROUPS) if groups is None else list(groups)
    bad_groups = [g for g in want_groups if g not in EDITABLE_GROUPS]
    if bad_groups:
        E("not importable groups: " + ", ".join(bad_groups))
    want_groups = [g for g in want_groups if g in EDITABLE_GROUPS]
    chosen = list(recs) if species is None else list(species)
    missing = [s for s in chosen if s not in recs]
    if missing:
        E("these species are not in the file: " + ", ".join(missing))
    chosen = [s for s in chosen if s in recs]

    facts = facts or ProjectFacts(root)
    d = _Data(manager)
    c = _Checker(d, facts, plan)

    for kind, names in drift_for(d, drift or {}, chosen).items():
        c.warn("", "", "reference", f"{len(names)} {kind.replace('_', ' ')} "
               "changed in the project's files after it was opened; press F5 "
               "and import again to check against them")
    # Reference tables changed since the export: informational.
    ref_fps = doc.get("reference_fingerprints")
    if isinstance(ref_fps, dict) and chosen:
        current_ref = _reference(d, facts)
        for k, fp in ref_fps.items():
            if k in current_ref and fp != fingerprint(current_ref[k]):
                c.warn("", "", "reference", f'the project\'s "{k}" table has '
                       "changed since the export; the import is checked "
                       "against the project as it is now")
    proj = doc.get("project")
    here = (getattr(manager, "project_info", None) or {}).get("name")
    if isinstance(proj, dict) and proj.get("name") and \
            here not in (None, "", proj.get("name")):
        c.warn("", "", "project", f'the file was exported from the project '
               f'"{proj.get("name")}"')

    for sp in chosen:
        rec = recs[sp]
        if not isinstance(rec, dict):
            c.err(sp, "", "", "must be an object")
            continue
        unknown = set(rec) - _RECORD_KEYS
        if unknown:
            c.err(sp, "", "", "has keys this schema does not define: "
                  + ", ".join(sorted(unknown)))
        if sp not in d.index:
            c.err(sp, "", "identity", "this species does not exist in the open "
                  "project (the import never creates or renames species)")
            continue
        _check_identity(c, sp, rec.get("identity"))
        current = _record_groups(d, facts, sp)
        why_not = {**project_unsupported(d, facts),
                   **record_unsupported(d, facts, sp)}
        fps = rec.get("fingerprints")
        if fps is not None and not isinstance(fps, dict):
            c.err(sp, "", "fingerprints", "must be an object")
            fps = {}
        fps = fps or {}
        # read-only groups: compared, never written
        for g in READ_ONLY_GROUPS:
            if g not in rec or _same(rec[g], current.get(g)):
                continue
            if fps.get(g) == fingerprint(rec[g]):
                c.warn(sp, g, g, "changed in the project since the export; "
                       "read-only, so the file's copy is ignored")
            else:
                c.err(sp, g, g, "is read-only and differs from the project. "
                      + _READ_ONLY_HINT[g])
        for g in want_groups:
            if g not in rec:
                continue
            new = rec[g]
            if g not in current:
                reason = why_not.get(g)
                c.err(sp, g, g, (f"cannot be imported: {reason}" if reason
                                 else "this species has no such data in the "
                                 "project, so it cannot be imported"))
                continue
            cur = current[g]
            value_changes = _group_changes(c, sp, g, new, cur, d, facts)
            if value_changes is None or not value_changes:
                continue
            # conflict: the project changed this group since the export
            fp = fps.get(g)
            if fp is None:
                c.warn(sp, g, g, "the file has no fingerprint for this group, "
                       "so changes made in the project since the export "
                       "cannot be detected")
            elif fp != fingerprint(cur) and not (
                    g == "innates" and fp == fingerprint(
                        d.info(sp).get("innates"))):
                # (version 1 files fingerprinted the padded innate list)
                msg = ("was changed in the project after the file was "
                       "exported; importing would overwrite that change")
                if allow_conflicts:
                    c.warn(sp, g, g, msg + " (allowed)")
                else:
                    c.err(sp, g, g, msg)
            plan.changes.extend(value_changes)
            plan._apply.setdefault(sp, {})[g] = copy.deepcopy(new)
            plan._basis.setdefault(sp, {})[g] = fingerprint(cur)
    return plan


_READ_ONLY_HINT = {
    "other_learnset_entries": "These entries use learn methods the editor "
                              "does not edit.",
    "other_properties": "PorySuite does not write these fields to the game; "
                        "change them in the source.",
    "assets": "Graphics are changed in the Graphics tab; the import never "
              "moves or re-points assets.",
    "record_extras": "This is project data PorySuite keeps but does not edit "
                     "here.",
    "form_data": "Forms are added, linked and given form changes with the "
                 "Pokemon editor's form tools.",
}


def _check_identity(c: _Checker, sp, ident):
    if not isinstance(ident, dict):
        c.err(sp, "", "identity", '"identity" is required (constant and name)')
        return
    unknown = set(ident) - _IDENTITY_KEYS
    if unknown:
        c.err(sp, "", "identity", "has keys this schema does not define: "
              + ", ".join(sorted(unknown)))
    cur = _identity(c.d, sp, c.f)
    if ident.get("constant") != sp:
        c.err(sp, "", "identity.constant", f"is "
              f"{json.dumps(ident.get('constant'))}, but the record is keyed "
              f"{sp}")
    if "name" not in ident:
        c.err(sp, "", "identity.name", "is required")
    for k in ("name", "species_id", "national_dex_constant",
              "national_dex_number", "form_of"):
        if k in ident and ident[k] != cur.get(k):
            c.err(sp, "", f"identity.{k}", f"is "
                  f"{json.dumps(ident[k], ensure_ascii=False)} in the file but "
                  f"{json.dumps(cur.get(k), ensure_ascii=False)} in the "
                  "project. The import never renames or renumbers species; "
                  "use the Rename tools first")
    if "form_of" not in ident and "form_of" in cur:
        c.err(sp, "", "identity.form_of", f"is missing; this is a form of "
              f"{cur['form_of']}")


def _group_changes(c: _Checker, sp, g, new, cur, d: _Data,
                   facts: ProjectFacts):
    """Validate one group; return its field changes ([] = nothing to do,
    None = invalid)."""
    out: list[Change] = []
    errors_before = len(c.plan.errors)
    base, form = d.index[sp]
    if g in INFO_OBJECT_GROUPS or g in ("pokedex_entry", "pokedex_size"):
        if not isinstance(new, dict):
            c.err(sp, g, g, "must be an object")
            return None
        allowed = (INFO_OBJECT_GROUPS.get(g) or (
            POKEDEX_ENTRY_FIELDS if g == "pokedex_entry"
            else POKEDEX_SIZE_FIELDS))
        unknown = set(new) - set(allowed)
        if unknown:
            c.err(sp, g, g, "has fields this group does not define: "
                  + ", ".join(sorted(unknown)))
            return None
        for k in allowed:
            if k not in new or (k in cur and _same(new[k], cur[k])):
                continue
            if g in INFO_OBJECT_GROUPS and sp not in facts.info_blocks:
                c.err(sp, g, f"{g}.{k}", _no_block_reason(sp, facts))
                continue
            if g == "pokedex_entry":
                if k == "categoryName":
                    c.text(sp, g, f"{g}.{k}", new[k],
                           max_bytes=facts.category_bytes)
                    if facts.category_bytes is None:
                        c.err(sp, g, f"{g}.{k}", "the length of categoryName "
                              "could not be read from include/pokedex.h")
                else:
                    c.text(sp, g, f"{g}.{k}", new[k], multiline=True,
                           line_chars=facts.dex_line_chars,
                           max_lines=facts.dex_max_lines)
            elif g == "pokedex_size":
                c.number(sp, g, f"{g}.{k}", new[k], facts.dex_struct.get(k),
                         allow_wrap=k in negative_dex_fields(d.natdex))
            else:
                _check_info_field(c, sp, g, k, new[k], cur.get(k))
            out.append(Change(sp, g, k, copy.deepcopy(cur.get(k)),
                              copy.deepcopy(new[k])))
    elif g in ("types", "abilities", "innates"):
        if g == "innates":
            if isinstance(new, list) and _same(clean_innates(new),
                                               clean_innates(cur)):
                return []
        elif _same(new, cur):
            return []
        if sp not in facts.info_blocks and g != "innates":
            c.err(sp, g, g, _no_block_reason(sp, facts))
            return None
        f = facts.species_struct.get("types" if g == "types" else "abilities")
        if g == "types":
            _check_fixed_list(c, sp, g, g, new, cur, f, d.types, "a type")
        else:
            _check_ability_list(c, sp, g, new, cur, f, facts.innate_slots)
        out.append(Change(sp, g, "", copy.deepcopy(cur), copy.deepcopy(new)))
    elif g == "dex_membership":
        if not isinstance(new, dict):
            c.err(sp, g, g, "must be an object")
            return None
        unknown = set(new) - {"regional_dex"}
        if unknown:
            c.err(sp, g, g, "has fields this group does not define: "
                  + ", ".join(sorted(unknown)))
            return None
        if "regional_dex" not in new or _same(new["regional_dex"],
                                              cur.get("regional_dex")):
            return []
        if not isinstance(new["regional_dex"], bool):
            c.err(sp, g, f"{g}.regional_dex", "must be true or false")
            return None
        out.append(Change(sp, g, "regional_dex", cur.get("regional_dex"),
                          new["regional_dex"]))
    elif g == "egg_species":
        if _same(new, cur):
            return []
        if not isinstance(new, str) or new not in d.index:
            c.err(sp, g, g, "must be the constant of a species in the open "
                  "project (the species itself means it hatches as itself)")
            return None
        out.append(Change(sp, g, "", cur, new))
    elif g == "evolutions":
        if _same(new, cur):
            return []
        _check_evolutions(c, sp, new, cur)
        out.append(Change(sp, g, "", copy.deepcopy(cur), copy.deepcopy(new)))
    elif g in LEARNSET_GROUPS:
        if isinstance(new, list) and _same(new, cur):
            return []
        _check_learnset(c, sp, g, new, cur or [])
        out.append(Change(sp, g, "", copy.deepcopy(cur), copy.deepcopy(new)))
    if len(c.plan.errors) > errors_before:
        return None
    return out


def _no_block_reason(sp, facts):
    if sp in facts.info_macros:
        return (f"its species_info.h entry is the macro "
                f"{facts.info_macros[sp]}, which PorySuite does not rewrite")
    return ("it has no entry of its own in species_info.h, so PorySuite "
            "cannot write this field")


# ── import: applying ────────────────────────────────────────────────────────

class StaleImportPlan(RuntimeError):
    """The project data changed between planning and applying."""


def apply_import(manager, root: str, plan: ImportPlan, *,
                 facts: ProjectFacts | None = None) -> list[str]:
    """Apply *plan* to the editor's in-memory data. Returns the species
    changed. Refuses (raises) a plan with errors or one made against data
    that has changed since; in both cases nothing is modified."""
    if not plan.ok:
        raise ValueError("the import has errors; nothing was applied")
    facts = facts or ProjectFacts(root)
    d = _Data(manager)
    current = {}
    for sp, groups in plan._apply.items():
        if sp not in d.index:
            raise StaleImportPlan(f"{sp} no longer exists")
        current[sp] = _record_groups(d, facts, sp)
        for g in groups:
            if fingerprint(current[sp].get(g)) != plan._basis[sp][g]:
                raise StaleImportPlan(
                    f"{sp} {g} changed after the preview; preview again")
    _egg_model(d, facts)
    for sp, groups in plan._apply.items():
        for g, new in groups.items():
            _apply_group(d, sp, g, copy.deepcopy(new), current[sp].get(g))
    return list(plan._apply)


def _apply_group(d: _Data, sp: str, g: str, new, cur):
    base, form = d.index[sp]
    m = d.m
    if g in INFO_OBJECT_GROUPS:
        for k, v in new.items():
            if k in cur and _same(cur[k], v):
                continue
            m.set_species_info(base, k, v, form=form)
    elif g == "innates":
        # Stored like the editor stores them: the real innates first, then
        # ABILITY_NONE up to the slots the species already had (at least 3).
        real = clean_innates(new)
        stored = d.info(sp).get("innates")
        width = max(3, len(stored) if isinstance(stored, list) else 0,
                    len(real))
        m.set_species_info(base, "innates",
                           real + ["ABILITY_NONE"] * (width - len(real)),
                           form=form)
    elif g in ("types", "abilities"):
        m.set_species_info(base, INFO_LIST_GROUPS[g], new, form=form)
    elif g == "dex_membership":
        if "regional_dex" in new and not _same(new["regional_dex"],
                                               cur.get("regional_dex")):
            _set_regional(d, sp, new["regional_dex"])
    elif g == "egg_species":
        d._egg.set(sp, new)
    elif g == "evolutions":
        m.set_evolutions(sp, new)
    elif g == "pokedex_entry":
        entry = d.dex_entry(sp)
        for k, v in new.items():
            if k in cur and _same(cur[k], v):
                continue
            m.set_species_info(base, k, v, form=form)
            if entry is not None:
                entry["categoryName" if k == "categoryName"
                      else "descriptionText"] = v
    elif g == "pokedex_size":
        entry = d.dex_entry(sp)
        for k, v in new.items():
            if k in cur and _same(cur[k], v):
                continue
            entry[k] = v
    elif g in LEARNSET_GROUPS:
        _apply_learnset(d, sp, g, new)


def _set_regional(d: _Data, sp: str, include: bool) -> None:
    """Move a species into or out of the Regional Pokedex exactly as the
    species page's "In Regional Dex" tick does: in = moved to the end of the
    included entries, out = moved to just past the boundary. Nothing is
    deleted from the Hoenn ordering and nothing else is reordered."""
    order, count = d.hoenn
    idx = d.hoenn_index(sp)
    order = list(order)
    if include and idx >= count:
        order.insert(count, order.pop(idx))
        count += 1
    elif not include and idx < count:
        order.insert(count - 1, order.pop(idx))
        count -= 1
    else:
        return
    pdd = d.pokedex
    pdd["hoenn_order"] = order
    pdd["regional_count"] = count
    # the flat list is a derived view other readers use; keep it in step
    pdd["regional_dex"] = [{"dex_constant": e.get("dex_constant"),
                            "hoenn_constant": e.get("hoenn_constant")}
                           for e in order[:count]]
    d.hoenn = (order, count)


def _apply_learnset(d: _Data, sp: str, g: str, objs: list):
    old = d.species_moves.get(sp) or []
    methods = _LEARNSET_METHODS[g]

    def in_group(e):
        if not isinstance(e, dict):
            return False
        return str(e.get("method") or "").upper() in methods

    stored = [e for e in old if in_group(e)]
    unused = list(stored)
    new_entries = []
    for obj in objs:
        entry = _entry_from_object(g, obj)
        match = next((e for e in unused if _same(e, entry)), None)
        if match is not None:
            unused.remove(match)
            new_entries.append(match)   # the stored dict, key order and all
        else:
            new_entries.append(entry)
    out, placed = [], False
    for e in old:
        if in_group(e):
            if not placed:
                out.extend(new_entries)
                placed = True
            continue
        out.append(e)
    if not placed:
        out.extend(new_entries)
    d.species_moves[sp] = out


# ── for the preview ─────────────────────────────────────────────────────────

def describe_value(v, limit: int = 80) -> str:
    """Short readable text for a value in the preview."""
    if isinstance(v, str):
        s = v.replace("\n", " / ")
    else:
        s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit - 1] + "…"


def summarise_change(ch: Change, with_label: bool = True) -> str:
    """One line describing a change, with list differences spelled out.
    *with_label* False leaves out the group's name (for a preview that shows
    it in its own column)."""
    label = GROUP_LABELS.get(ch.group, ch.group) if with_label else ""
    if isinstance(ch.before, list) or isinstance(ch.after, list):
        before = ch.before if isinstance(ch.before, list) else []
        after = ch.after if isinstance(ch.after, list) else []
        b = Counter(_canon(x) for x in before)
        a = Counter(_canon(x) for x in after)
        added = sum((a - b).values())
        removed = sum((b - a).values())
        lead = f"{label}: " if label else ""
        if not after:
            return f"{lead}cleared ({len(before)} entries removed)"
        if not added and not removed:
            return f"{lead}same entries, new order"
        return f"{lead}{added} added, {removed} removed"
    what = " ".join(x for x in (label, ch.path) if x)
    return (f"{what}: " if what else "") + (
        f"{describe_value(ch.before)} → {describe_value(ch.after)}")


def conflict_problems(plan: ImportPlan) -> list[Problem]:
    """The errors that are 'changed since export' conflicts."""
    return [p for p in plan.errors if "changed in the project after" in
            p.message]
