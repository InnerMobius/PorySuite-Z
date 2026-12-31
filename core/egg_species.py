"""Optional per-species egg table: which species an egg hatches as.

Stock pokefirered finds an egg's species in ``GetEggSpecies``
(``src/daycare.c``) by stepping backwards through the evolution table: up
to ``EVOS_PER_MON`` times it moves to the lowest-numbered species with ANY
evolution row that targets the current one. The method is never looked at,
so a project that adds devolution or circular transformation rows makes the
walk bounce and eggs hatch as the wrong species.

This module is the generic, OPTIONAL alternative. When a project installs it
(through the Engine Patches window), ``GetEggSpecies`` reads
``gEggSpeciesTable`` from ``src/data/pokemon/egg_species.h``: one designated
entry per species whose eggs hatch as another species. A species with no
entry hatches as itself. Nothing else about breeding changes — which parent
counts as the mother, compatibility, gender, the Ditto rule, the incense
step and egg-move inheritance all stay as the project wrote them, because
only the body of ``GetEggSpecies`` is replaced.

A project that does not install it keeps its own ``GetEggSpecies``
untouched; PorySuite detects which one the project has from its source
(:func:`status`), never from settings. The table's contents are the
project's own data: they live in the project's file, and PorySuite only
edits the entries the user changes (:class:`EggTable`).

No Qt here.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

TABLE_REL = ("src", "data", "pokemon", "egg_species.h")
DAYCARE_REL = ("src", "daycare.c")
TABLE_NAME = "gEggSpeciesTable"
SIGNATURE = "PORYSUITE-EGG-SPECIES"
INCLUDE_LINE = '#include "data/pokemon/egg_species.h"'
_INCLUDE_AFTER = '#include "data/pokemon/egg_moves.h"'

# States (the same words the Engine Patches registry uses).
INSTALLED = "installed"
INSTALLED_BY_HAND = "installed_by_hand"
NOT_INSTALLED = "not_installed"
PARTIAL = "partial"
NOT_APPLICABLE = "not_applicable"

#: Stock pokefirered's GetEggSpecies, byte for byte (comment included). The
#: patch replaces exactly this text, and Remove puts exactly this back.
STOCK_FUNCTION = """\
// Determines what the species of an Egg would be based on the given species.
// It determines this by working backwards through the evolution chain of the
// given species.
static u16 GetEggSpecies(u16 species)
{
    int i, j, k;
    bool8 found;

    // Working backwards up to 5 times seems arbitrary, since the maximum number
    // of times would only be 3 for 3-stage evolutions.
    for (i = 0; i < EVOS_PER_MON; i++)
    {
        found = FALSE;
        for (j = 1; j < NUM_SPECIES; j++)
        {
            for (k = 0; k < EVOS_PER_MON; k++)
            {
                if (gEvolutionTable[j][k].targetSpecies == species)
                {
                    species = j;
                    found = TRUE;
                    break;
                }
            }

            if (found)
                break;
        }

        if (j == NUM_SPECIES)
            break;
    }

    return species;
}"""

PATCHED_FUNCTION = """\
// PORYSUITE-EGG-SPECIES: the species an Egg hatches as is read from
// gEggSpeciesTable (src/data/pokemon/egg_species.h), one entry per species,
// edited with PorySuite-Z's Egg Species dropdown. A species with no entry
// (or past the end of the table) hatches as itself. Evolution rows are no
// longer walked, so devolution and transformation rows cannot change an
// egg's species.
static u16 GetEggSpecies(u16 species)
{
    if (species < ARRAY_COUNT(gEggSpeciesTable)
     && gEggSpeciesTable[species] != SPECIES_NONE)
        return gEggSpeciesTable[species];
    return species;
}"""

_TABLE_HEADER = """\
// The species an Egg hatches as, by the species of the parent that decides
// it (the mother, or the parent that is not the Ditto-like species).
// A species with no entry here hatches as itself.
// Written by PorySuite-Z's Egg Species dropdown; edits by hand are kept.
// The table is as long as its highest entry, so species numbered above
// NUM_SPECIES can have an entry too.
"""
_KEEP_NONEMPTY = ("    [SPECIES_NONE] = SPECIES_NONE, "
                  "// keeps the table from being empty\n")

_ENTRY = re.compile(
    r"^(?P<indent>[ \t]*)\[\s*(?P<key>SPECIES_\w+)\s*\]\s*=\s*"
    r"(?P<value>[^,/\n]+?)\s*(?P<comma>,?)(?P<tail>[ \t]*(//.*)?)$")
_OPEN = re.compile(r"\b" + TABLE_NAME + r"\s*\[[^\]]*\]\s*=")


@dataclass(frozen=True)
class Status:
    state: str
    detail: str

    @property
    def active(self) -> bool:
        """The project's engine reads the table (by PorySuite or by hand)."""
        return self.state in (INSTALLED, INSTALLED_BY_HAND)


# ── file helpers ────────────────────────────────────────────────────────────

def _path(root: str, rel) -> str:
    return os.path.join(root or "", *rel)


def _read(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    return data.decode("utf-8", errors="surrogateescape")


def _write(path: str, text: str) -> None:
    """Atomic write that keeps the text's own bytes (line endings, any
    non-UTF-8 bytes read through surrogateescape)."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(text.encode("utf-8", errors="surrogateescape"))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _function_span(text: str, name: str = "GetEggSpecies"
                   ) -> Optional[Tuple[int, int]]:
    """(start, end) of the function's definition, from its return type to
    its closing brace. Comments in the body are skipped when matching
    braces."""
    m = re.search(r"^[ \t]*(?:static\s+)?\w+\s+" + name
                  + r"\s*\([^;{)]*\)\s*\{", text, flags=re.M)
    if not m:
        return None
    depth, i = 1, m.end()
    while i < len(text) and depth:
        if text.startswith("//", i):
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = len(text) if j < 0 else j + 2
            continue
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return m.start(), i


def _nl(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _with_nl(block: str, nl: str) -> str:
    return block.replace("\n", nl)


# ── detection ───────────────────────────────────────────────────────────────

def status(root: str) -> Status:
    """Whether the project's ``GetEggSpecies`` reads the egg table."""
    daycare = _read(_path(root, DAYCARE_REL))
    if daycare is None:
        return Status(NOT_APPLICABLE, "src/daycare.c was not found.")
    span = _function_span(daycare)
    if span is None:
        return Status(NOT_APPLICABLE,
                      "GetEggSpecies was not found in src/daycare.c.")
    func = daycare[span[0]:span[1]]
    has_file = os.path.isfile(_path(root, TABLE_REL))
    if TABLE_NAME in _strip_comments(func):
        if not has_file:
            return Status(PARTIAL, "GetEggSpecies reads gEggSpeciesTable, "
                          "but src/data/pokemon/egg_species.h is missing, so "
                          "the game will not build.")
        if SIGNATURE in daycare:
            return Status(INSTALLED, "Eggs hatch as the species set in the "
                          "Egg Species table.")
        return Status(INSTALLED_BY_HAND, "GetEggSpecies reads "
                      "gEggSpeciesTable (not written by PorySuite).")
    if _stock_start(daycare) is not None:
        return Status(NOT_INSTALLED, "Stock behaviour: an egg's species is "
                      "found by stepping back through the evolution table.")
    return Status(NOT_APPLICABLE, "GetEggSpecies has been changed in this "
                  "project, so PorySuite leaves it alone.")


def _stock_start(daycare: str) -> Optional[int]:
    """Where the stock function (comment included) starts, or None. Line
    endings do not matter."""
    i = daycare.find(_with_nl(STOCK_FUNCTION, _nl(daycare)))
    return None if i < 0 else i


def is_active(root: str) -> bool:
    return status(root).active


# ── the table file ──────────────────────────────────────────────────────────

class EggTable:
    """The table file's text with its entries, edited in place.

    Only entry lines (``[SPECIES_X] = SPECIES_Y,``) are read; every other
    line — comments, ``#if`` blocks, blank lines — is kept as it is, and an
    unchanged table renders to exactly the bytes it was read from."""

    def __init__(self, text: str):
        self._orig = text
        self._nl = _nl(text)
        self.lines: List[str] = text.split(self._nl)
        self._open: Optional[int] = None
        self._close: Optional[int] = None
        for i, line in enumerate(self.lines):
            if self._open is None and _OPEN.search(line):
                self._open = i
            elif (self._open is not None and self._close is None
                  and line.strip().startswith("};")):
                self._close = i
        self.problem = ("" if self._open is not None and self._close
                        is not None else
                        f"{TABLE_NAME} could not be read from the table file")

    @classmethod
    def load(cls, root: str) -> Optional["EggTable"]:
        text = _read(_path(root, TABLE_REL))
        return None if text is None else cls(text)

    def _entries(self) -> List[Tuple[int, str, str]]:
        out = []
        if self.problem:
            return out
        for i in range(self._open + 1, self._close):
            m = _ENTRY.match(self.lines[i])
            if m:
                out.append((i, m.group("key"), m.group("value").strip()))
        return out

    def mapping(self) -> Dict[str, str]:
        """``{species: what its eggs hatch as}`` for every entry (the last
        one wins, as in C)."""
        return {k: v for _i, k, v in self._entries()
                if k != "SPECIES_NONE"}

    def get(self, species: str) -> Optional[str]:
        return self.mapping().get(species)

    def set(self, species: str, target: Optional[str]) -> bool:
        """Set what *species*' eggs hatch as; None or the species itself
        removes the entry. Returns True when the text changed."""
        if self.problem:
            raise ValueError(self.problem)
        if target in (None, "", "SPECIES_NONE", species):
            target = None
        lines = [(i, v) for i, k, v in self._entries() if k == species]
        if target is None:
            if not lines:
                return False
            for i, _v in reversed(lines):
                del self.lines[i]
                self._close -= 1
            return True
        if lines:
            i, value = lines[-1]
            if value == target:
                return False
            m = _ENTRY.match(self.lines[i])
            self.lines[i] = (f"{m.group('indent')}[{species}] = {target}"
                             f"{m.group('comma') or ','}{m.group('tail')}")
            return True
        self.lines.insert(self._close, f"    [{species}] = {target},")
        self._close += 1
        return True

    def text(self) -> str:
        new = self._nl.join(self.lines)
        return self._orig if new == self._orig else new

    def changed(self) -> bool:
        return self.text() != self._orig


def table_text(mapping: Mapping[str, str],
               order: Optional[Iterable[str]] = None) -> str:
    """A new table file holding *mapping* (entries in *order*)."""
    keys = [k for k in (order or mapping) if k in mapping]
    keys += [k for k in mapping if k not in keys]
    body = "".join(f"    [{k}] = {mapping[k]},\n" for k in keys
                   if mapping[k] and mapping[k] != k)
    return (_TABLE_HEADER + "\n"
            f"const u16 {TABLE_NAME}[] =\n{{\n{_KEEP_NONEMPTY}{body}}};\n")


# ── install / remove ────────────────────────────────────────────────────────

class EggPatchError(RuntimeError):
    """User-facing reason the patch could not be applied or removed."""


def install(root: str, mapping: Mapping[str, str],
            order: Optional[Iterable[str]] = None) -> str:
    """Make ``GetEggSpecies`` read the table. Writes the table file with
    *mapping* unless the project already has one (then that file is used as
    it is). Everything is checked before anything is written."""
    st = status(root)
    if st.active:
        return "The Egg Species table is already in use — nothing to do."
    if st.state != NOT_INSTALLED:
        raise EggPatchError(st.detail + " Nothing was changed.")
    dpath = _path(root, DAYCARE_REL)
    daycare = _read(dpath)
    nl = _nl(daycare)
    start = _stock_start(daycare)
    new = (daycare[:start] + _with_nl(PATCHED_FUNCTION, nl)
           + daycare[start + len(_with_nl(STOCK_FUNCTION, nl)):])
    new = _add_include(new, nl)
    tpath = _path(root, TABLE_REL)
    table = None
    if not os.path.isfile(tpath):
        table = table_text(mapping, order)
        if not os.path.isdir(os.path.dirname(tpath)):
            raise EggPatchError("src/data/pokemon was not found. Nothing "
                                "was changed.")
    if table is not None:
        _write(tpath, table)
    _write(dpath, new)
    kept = "" if table is not None else (
        " The project's existing src/data/pokemon/egg_species.h is used "
        "as it is.")
    return ("GetEggSpecies now reads the Egg Species table "
            f"(src/data/pokemon/egg_species.h).{kept}\n\n"
            "Rebuild the game for it to take effect.")


def _add_include(text: str, nl: str) -> str:
    if INCLUDE_LINE in text:
        return text
    line = INCLUDE_LINE + f" // {SIGNATURE}"
    i = text.find(_INCLUDE_AFTER)
    if i >= 0:
        end = text.find(nl, i)
        end = len(text) if end < 0 else end
        return text[:end] + nl + line + text[end:]
    span = _function_span(text)
    # Right before the function's own comment block.
    start = text.rfind(nl + nl, 0, span[0])
    start = span[0] if start < 0 else start + len(nl)
    return text[:start] + line + nl + nl + text[start:]


def remove(root: str) -> str:
    """Put stock ``GetEggSpecies`` back. The table file is the project's
    data and is kept (an unused header changes nothing in the build)."""
    st = status(root)
    if st.state != INSTALLED:
        raise EggPatchError(
            "Only a table PorySuite installed can be removed here. "
            + st.detail + " Nothing was changed.")
    dpath = _path(root, DAYCARE_REL)
    daycare = _read(dpath)
    nl = _nl(daycare)
    patched = _with_nl(PATCHED_FUNCTION, nl)
    i = daycare.find(patched)
    if i < 0:
        raise EggPatchError("GetEggSpecies has been changed since PorySuite "
                            "installed the table, so it is left alone. "
                            "Nothing was changed.")
    new = daycare[:i] + _with_nl(STOCK_FUNCTION, nl) + daycare[i + len(patched):]
    new = new.replace(INCLUDE_LINE + f" // {SIGNATURE}" + nl, "", 1)
    _write(dpath, new)
    return ("Stock GetEggSpecies is back: eggs are found through the "
            "evolution table again. src/data/pokemon/egg_species.h is kept "
            "(it is your data and is no longer used).\n\n"
            "Rebuild the game for it to take effect.")


# ── starting mappings from the Evo Family stages ───────────────────────────

@dataclass
class StartingMappings:
    mapping: Dict[str, str] = field(default_factory=dict)
    #: families flagged for the user to choose: (family, its first stages,
    #: why it is flagged)
    ambiguous: List[Tuple[object, List[str], str]] = field(
        default_factory=list)


#: Why a family has no single answer (FamilyAnswer.why).
WHY_SEVERAL_FIRSTS = "more than one first stage"
WHY_LOOP_GUESS = ("a circular transformation, so its stages are only a guess "
                  "(set them on the Members & Links page, or choose here)")


@dataclass(frozen=True)
class FamilyAnswer:
    """What a family's eggs should hatch as, from its Evo Family stages."""
    #: the one first stage, or None when the family has no single answer
    first: Optional[str]
    #: the members on the lowest stage
    firsts: Tuple[str, ...]
    #: "" when *first* is set, else WHY_SEVERAL_FIRSTS / WHY_LOOP_GUESS
    why: str = ""

    @property
    def stages_guessed(self) -> bool:
        return self.why == WHY_LOOP_GUESS


def family_answer(network, fam) -> FamilyAnswer:
    """The Evo Family tab's stages, read for breeding. A family with exactly
    one first stage has that species as its answer. It has none when it has
    more than one first stage, or when its stages are only the Evo Family
    tab's guess for a circular transformation or a loop (no stage of it set
    by hand)."""
    from core.family_config import KIND_AMBIGUOUS, KIND_CYCLIC
    inside = set(fam.members)
    low = min(fam.stages.get(m, 0) for m in fam.members)
    firsts = tuple(m for m in fam.members if fam.stages.get(m, 0) == low)
    if len(firsts) != 1:
        return FamilyAnswer(None, firsts, WHY_SEVERAL_FIRSTS)
    loop = any(ln.kind in (KIND_CYCLIC, KIND_AMBIGUOUS)
               and not ln.excluded and ln.parent in inside
               and ln.child in inside for ln in network.links)
    if loop and not inside & set(network.config.stages()):
        return FamilyAnswer(None, firsts, WHY_LOOP_GUESS)
    return FamilyAnswer(firsts[0], firsts)


def starting_mappings(network) -> StartingMappings:
    """What each species' eggs should hatch as, from the Evo Family
    families (a ``core.family_config.FamilyNetwork``): its balancing groups,
    excluded links and stages are the user's, so this follows them. A family
    with exactly one first stage maps every member to it; one without a
    single answer (:func:`family_answer`) is flagged for the user."""
    out = StartingMappings()
    for fam in network.families:
        if len(fam.members) < 2:
            continue
        ans = family_answer(network, fam)
        if ans.first is None:
            out.ambiguous.append((fam, list(ans.firsts), ans.why))
            continue
        for m in fam.members:
            if m != ans.first:
                out.mapping[m] = ans.first
    return out


# ── where the table and the families disagree ──────────────────────────────
#
# The table is the user's data: nothing here changes it. These describe the
# places where it no longer matches the Evo Family families (after an
# evolution edit, a regrouping, a stage change or a deleted species), so the
# editor can warn at the edit and the Balance Report can list what is left.

#: The species has no entry (hatches as itself) but its family starts with
#: another species.
ISSUE_NO_ENTRY = "no_entry"
#: The species has no entry, is not a first stage, and its family has no
#: single first stage to suggest.
ISSUE_NEEDS_CHOICE = "needs_choice"
#: The entry names a member of the species' own family that is not its
#: first stage.
ISSUE_NOT_FIRST = "not_first"
#: The entry names a species outside the species' family.
ISSUE_OTHER_FAMILY = "other_family"
#: The entry names a species the project no longer has (the game will not
#: build).
ISSUE_TARGET_GONE = "target_gone"
#: An entry for a species the project no longer has (the game will not
#: build).
ISSUE_KEY_GONE = "key_gone"

#: The kinds that stop the game building: they cannot be kept as they are.
BLOCKING = (ISSUE_TARGET_GONE, ISSUE_KEY_GONE)


@dataclass(frozen=True)
class EggIssue:
    species: str
    kind: str
    #: what its eggs hatch as now (the species itself when it has no entry)
    current: str
    #: the family's first stage; the species itself means "remove the entry
    #: (hatch as itself)"; None when there is no single answer to suggest
    suggested: Optional[str]
    #: the family's first stages (for the user to choose among)
    firsts: Tuple[str, ...] = ()
    #: the members of its family, itself included
    family: Tuple[str, ...] = ()

    @property
    def key(self) -> Tuple[str, str, str, Optional[str]]:
        return (self.species, self.kind, self.current, self.suggested)

    @property
    def blocking(self) -> bool:
        return self.kind in BLOCKING


def egg_issues(network, mapping: Mapping[str, str],
               kept: Optional[Mapping[str, Sequence]] = None,
               known: Optional[Iterable[str]] = None) -> List[EggIssue]:
    """Where *mapping* (the Egg Species table) disagrees with *network*'s
    families. *kept* is the user's "keep it as it is" list
    (``FamilyConfig.egg_kept()``): an issue the user kept in exactly this
    state is left out. *known* is every species constant the project has
    (forms included); the network's species when not given."""
    known = set(known) if known is not None else set(network.species)
    known.update(network.species)
    kept = kept or {}
    out: List[EggIssue] = []
    for sp in network.species:
        fam = network.family_of(sp)
        members: Tuple[str, ...] = tuple(fam.members) if fam else (sp,)
        ans = (family_answer(network, fam) if fam and len(members) > 1
               else FamilyAnswer(sp, (sp,)))
        entry = mapping.get(sp)
        cur = entry or sp
        issue = None
        if entry is not None and entry not in known:
            issue = (ISSUE_TARGET_GONE, ans.first)
        elif entry is not None and entry not in members:
            issue = (ISSUE_OTHER_FAMILY, ans.first)
        elif ans.first is not None:
            if cur != ans.first:
                issue = (ISSUE_NOT_FIRST if entry is not None
                         else ISSUE_NO_ENTRY, ans.first)
        elif not ans.stages_guessed and cur not in ans.firsts:
            # More than one first stage and this one hatches as a later
            # stage (with or without an entry): pick a first stage.
            issue = (ISSUE_NOT_FIRST if entry is not None
                     else ISSUE_NEEDS_CHOICE, None)
        if issue is None:
            continue
        it = EggIssue(sp, issue[0], cur, issue[1], ans.firsts, members)
        if not it.blocking and _is_kept(kept, it):
            continue
        out.append(it)
    for sp, target in mapping.items():
        if sp not in known:
            out.append(EggIssue(sp, ISSUE_KEY_GONE, target, None))
    return out


def _is_kept(kept: Mapping[str, Sequence], it: EggIssue) -> bool:
    row = kept.get(it.species)
    return (isinstance(row, (list, tuple)) and len(row) == 2
            and row[0] == it.current and row[1] == it.suggested)


def new_issues(before: Sequence[EggIssue], after: Sequence[EggIssue]
               ) -> List[EggIssue]:
    """The issues in *after* that *before* did not have (an issue whose
    suggestion changed counts as new)."""
    old = {i.key for i in before}
    return [i for i in after if i.key not in old]


def network_with(network, evolutions: Optional[Mapping[str, Sequence]] = None,
                 config=None, without: Iterable[str] = ()):
    """*network* rebuilt with some species' evolution rows replaced, another
    family config, or some species removed (to see what an edit would do
    before it is made). *network* itself is not changed."""
    from core.family_config import FamilyNetwork
    gone = set(without)
    rows = {s: list(r) for s, r in network.evolution_rows.items()}
    for s, r in (evolutions or {}).items():
        rows[s] = list(r or [])
    rows = {s: [x for x in r if (x or {}).get("targetSpecies") not in gone]
            for s, r in rows.items() if s not in gone}
    return FamilyNetwork([s for s in network.species if s not in gone], rows,
                         config if config is not None else network.config,
                         network.names)


# ── the editor's live copy ──────────────────────────────────────────────────

class EggSpeciesModel:
    """The open project's table as the editor holds it: edits stay here until
    Save (:meth:`flush`); F5 reloads (:meth:`load`)."""

    def __init__(self):
        self.root = ""
        self.status = Status(NOT_APPLICABLE, "No project is open.")
        self.table: Optional[EggTable] = None

    def load(self, root: str) -> None:
        self.root = root or ""
        self.status = status(self.root) if root else Status(
            NOT_APPLICABLE, "No project is open.")
        self.table = EggTable.load(self.root) if self.status.active else None
        if self.table is not None and self.table.problem:
            self.status = Status(PARTIAL, self.table.problem + ".")
            self.table = None

    @property
    def editable(self) -> bool:
        return self.table is not None

    def egg_species(self, species: str) -> str:
        """What *species*' eggs hatch as (itself when it has no entry)."""
        if self.table is None:
            return species
        return self.table.get(species) or species

    def mapping(self) -> Dict[str, str]:
        return self.table.mapping() if self.table is not None else {}

    def set(self, species: str, target: Optional[str]) -> bool:
        if self.table is None:
            raise ValueError(self.status.detail)
        return self.table.set(species, target)

    def dirty(self) -> bool:
        return self.table is not None and self.table.changed()

    def flush(self) -> List[str]:
        """Write the table if it changed. Returns problems (the edits are
        kept in memory when the write fails)."""
        if not self.dirty():
            return []
        path = _path(self.root, TABLE_REL)
        on_disk = _read(path)
        if on_disk != self.table._orig:
            return ["Egg species were not saved: "
                    "src/data/pokemon/egg_species.h changed on disk since it "
                    "was read. Press F5 to reload it, then make the change "
                    "again."]
        text = self.table.text()
        try:
            _write(path, text)
        except OSError as e:
            return [f"Egg species were not saved: {e}"]
        self.table = EggTable(text)
        return []


_ATTR = "_porysuite_egg_species"


def attach(manager, model: EggSpeciesModel) -> None:
    """Give the data manager the editor's live table, so the species JSON
    export/import and the analysis see unsaved edits."""
    try:
        setattr(manager, _ATTR, model)
    except Exception:
        pass


def attached(manager, root: str = "") -> EggSpeciesModel:
    """The live table attached to *manager*, or one read from *root*."""
    model = getattr(manager, _ATTR, None)
    if isinstance(model, EggSpeciesModel) and (not root or model.root == root):
        return model
    model = EggSpeciesModel()
    model.load(root)
    # Later readers of this manager see the same edits.
    attach(manager, model)
    return model
