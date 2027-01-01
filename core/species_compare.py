"""What changed between two species data exports, species by species.

Both sides are species data documents (``core/species_json.py``): two
exported files, or an exported file and the open project. Read only, no Qt.
Groups and fields are compared as they stand in the documents, so a group
this module has never heard of is still compared and shown.
"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Mapping, Optional, Tuple

from core.dex_overview import display_name, nice_name
from core.move_distribution import _plain as plain_cell
from core.species_json import (ALL_GROUPS, GROUP_LABELS, SCHEMA_ID,
                               describe_value)

__all__ = ["Difference", "SpeciesChange", "Comparison", "compare",
           "check_documents", "to_csv", "to_json", "to_markdown"]

ADDED, REMOVED, CHANGED, RENAMED = "added", "removed", "changed", "renamed"

#: Parts of a species record that are worked out from the rest.
_NOT_COMPARED = frozenset({"fingerprints", "derived", "identity",
                           "unsupported"})
#: reference table -> (title, prefix of its constants)
_TABLES = {
    "moves": ("Move", "MOVE_"), "abilities": ("Ability", "ABILITY_"),
    "items": ("Item", "ITEM_"), "types": ("Type", "TYPE_"),
    "tm_hm": ("TM/HM", ""), "tutor_moves": ("Tutor move", "MOVE_"),
}
_MISSING = object()


@dataclass
class Difference:
    group: str          # the group's key in the document
    label: str          # what the group is called
    what: str           # the field, or "" for the whole group
    before: str
    after: str

    @property
    def text(self) -> str:
        if not self.before:
            change = f"added {self.after}"
        elif not self.after:
            change = f"removed {self.before}"
        else:
            change = f"{self.before} → {self.after}"
        return f"{self.what}: {change}" if self.what else change


@dataclass
class SpeciesChange:
    species: str                # its constant on the newer side
    name: str
    kind: str
    was: str = ""               # the older constant, when it was renamed
    differences: List[Difference] = field(default_factory=list)

    def groups(self) -> List[str]:
        return list(dict.fromkeys(d.label for d in self.differences))


@dataclass
class Comparison:
    species: List[SpeciesChange]
    #: changes of the moves, abilities, machines... themselves
    tables: List[SpeciesChange]
    before_count: int = 0
    after_count: int = 0

    def counts(self) -> Counter:
        return Counter(c.kind for c in self.species)


def check_documents(*docs: Mapping) -> Optional[str]:
    """Why one of *docs* cannot be compared, or None."""
    for doc in docs:
        if not isinstance(doc, Mapping) or doc.get("schema") != SCHEMA_ID \
                or not isinstance(doc.get("species"), Mapping):
            return "It is not a PorySuite species data export."
    return None


class _Names:
    def __init__(self, *docs: Mapping):
        self.docs = docs

    def _find(self, table: str, const: str, prefix: str) -> str:
        for doc in self.docs:
            rows = (doc.get("reference") or {}).get(table) or {}
            if const in rows:
                return display_name(rows, const, prefix)
        return nice_name(const, prefix)

    def value(self, v) -> str:
        """A readable text for any value of a document."""
        if isinstance(v, str):
            for prefix, table in (("MOVE_", "moves"),
                                  ("ABILITY_", "abilities"),
                                  ("ITEM_", "items"), ("TYPE_", "types")):
                if v.startswith(prefix):
                    return self._find(table, v, prefix)
            if v.startswith("SPECIES_"):
                for doc in self.docs:
                    rec = doc["species"].get(v)
                    if rec:
                        return (rec.get("identity") or {}).get("name") \
                            or nice_name(v, "SPECIES_")
                return nice_name(v, "SPECIES_")
        return describe_value(v, 200)

    def entry(self, e) -> str:
        """One entry of a list: a level-up move, a machine, an evolution..."""
        if not isinstance(e, Mapping):
            return self.value(e)
        rest = dict(e)
        move = rest.pop("move", None)
        parts = []
        if move is not None:
            parts.append(self.value(move))
            if "level" in rest:
                parts.append(f"(level {rest.pop('level')})")
            if "machine" in rest:
                parts.append(f"({rest.pop('machine')})")
        elif "targetSpecies" in rest:
            parts.append(self.value(rest.pop("targetSpecies")))
            how = [str(rest.pop("method", ""))]
            param = rest.pop("param", None)
            if param not in (None, 0, "0"):
                how.append(self.value(param))
            parts.append(f"({' '.join(how).strip()})")
        parts += [f"{k} {self.value(v)}" for k, v in rest.items()]
        return " ".join(parts)


def _canon(v) -> str:
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def _list_differences(group, label, before, after, names):
    """Entries of a list that were added or removed. A move whose level
    changed is one change."""
    old, new = Counter(map(_canon, before)), Counter(map(_canon, after))
    gone = [json.loads(k) for k in (old - new).elements()]
    come = [json.loads(k) for k in (new - old).elements()]
    out = []
    for e in list(gone):
        if not isinstance(e, Mapping) or "level" not in e:
            continue
        rest = {k: v for k, v in e.items() if k != "level"}
        for f in come:
            if isinstance(f, Mapping) and rest == {
                    k: v for k, v in f.items() if k != "level"}:
                out.append(Difference(group, label, names.value(e["move"])
                                      if "move" in e else "",
                                      f"level {e['level']}",
                                      f"level {f.get('level')}"))
                gone.remove(e)
                come.remove(f)
                break
    out += [Difference(group, label, "", names.entry(e), "") for e in gone]
    out += [Difference(group, label, "", "", names.entry(e)) for e in come]
    if not out and _canon(before) != _canon(after):
        out.append(Difference(group, label, "Order",
                              ", ".join(map(names.entry, before)),
                              ", ".join(map(names.entry, after))))
    return out


def _differences(group: str, label: str, before, after, names: _Names
                 ) -> List[Difference]:
    if before is not _MISSING and after is not _MISSING \
            and _canon(before) == _canon(after):
        return []
    if isinstance(before, list) and isinstance(after, list):
        # Few, ordered slots read better whole than as added and removed.
        if group in ("types", "abilities", "innates"):
            show = (lambda v: ", ".join(map(names.entry, v)) or "none")
            return [Difference(group, label, "", show(before), show(after))]
        return _list_differences(group, label, before, after, names)
    if isinstance(before, Mapping) and isinstance(after, Mapping):
        out = []
        for k in dict.fromkeys([*before, *after]):
            b, a = before.get(k, _MISSING), after.get(k, _MISSING)
            if b is _MISSING or a is _MISSING or _canon(b) != _canon(a):
                out.append(Difference(
                    group, label, str(k),
                    "(not there)" if b is _MISSING else names.value(b),
                    "(not there)" if a is _MISSING else names.value(a)))
        return out
    return [Difference(
        group, label, "",
        "(not there)" if before is _MISSING else names.value(before),
        "(not there)" if after is _MISSING else names.value(after))]


def _pairs(old: Mapping, new: Mapping, key) -> List[Tuple[Any, Any]]:
    """(older constant, newer constant) of the same thing. One whose constant
    changed is recognised by its number, if nothing else took either name."""
    ids = {key(v): k for k, v in old.items()
           if k not in new and key(v) is not None}
    out, paired = [], set()
    for k, v in new.items():
        if k in old:
            out.append((k, k))
            continue
        was = ids.get(key(v))
        out.append((was, k))
        if was is not None:
            paired.add(was)
    out += [(k, None) for k in old if k not in new and k not in paired]
    return out


def _name_of(rec: Mapping, const: str) -> str:
    return (rec.get("identity") or {}).get("name") \
        or nice_name(const, "SPECIES_")


def _compare_species(old: Mapping, new: Mapping, names: _Names
                     ) -> List[SpeciesChange]:
    out = []
    for was, now in _pairs(old, new, lambda r: (
            r.get("identity") or {}).get("species_id")):
        if now is None:
            out.append(SpeciesChange(was, _name_of(old[was], was), REMOVED))
            continue
        if was is None:
            out.append(SpeciesChange(now, _name_of(new[now], now), ADDED))
            continue
        b, a = old[was], new[now]
        diffs = _differences("identity", "Name and number", {
            k: v for k, v in (b.get("identity") or {}).items()
            if k != "constant"}, {
            k: v for k, v in (a.get("identity") or {}).items()
            if k != "constant"}, names)
        keys = [g for g in ALL_GROUPS if g in b or g in a] + [
            g for g in dict.fromkeys([*b, *a])
            if g not in ALL_GROUPS and g not in _NOT_COMPARED]
        for g in keys:
            diffs += _differences(g, GROUP_LABELS.get(g, g).replace(
                " (read-only)", ""), b.get(g, _MISSING), a.get(g, _MISSING),
                names)
        if diffs or was != now:
            out.append(SpeciesChange(
                now, _name_of(a, now), CHANGED if was == now else RENAMED,
                "" if was == now else was, diffs))
    return out


def _compare_tables(before: Mapping, after: Mapping, names: _Names
                    ) -> List[SpeciesChange]:
    out = []
    for table in dict.fromkeys([*before, *after]):
        b, a = before.get(table), after.get(table)
        if b is None or a is None or _canon(b) == _canon(a):
            continue        # a table only one side holds says nothing
        title, prefix = _TABLES.get(table, (nice_name(table), ""))
        if isinstance(b, list) and isinstance(a, list):
            diffs = _list_differences(table, title, b, a, names)
            if diffs:
                out.append(SpeciesChange(table, title, CHANGED, "", diffs))
            continue
        if not (isinstance(b, Mapping) and isinstance(a, Mapping)):
            out.append(SpeciesChange(table, title, CHANGED, "", _differences(
                table, title, b, a, names)))
            continue
        for const in dict.fromkeys([*b, *a]):
            x, y = b.get(const, _MISSING), a.get(const, _MISSING)
            if x is not _MISSING and y is not _MISSING \
                    and _canon(x) == _canon(y):
                continue
            label = f"{title} {names.value(const)}"
            kind = (ADDED if x is _MISSING else REMOVED if y is _MISSING
                    else CHANGED)
            out.append(SpeciesChange(
                const, label, kind, "",
                _differences(table, title, x, y, names)
                if kind == CHANGED else []))
    return out


def compare(before: Mapping, after: Mapping) -> Comparison:
    """Every difference between two documents, older first."""
    problem = check_documents(before, after)
    if problem:
        raise ValueError(problem)
    names = _Names(after, before)
    return Comparison(
        _compare_species(before["species"], after["species"], names),
        _compare_tables(before.get("reference") or {},
                        after.get("reference") or {}, names),
        len(before["species"]), len(after["species"]))


# ── reports ─────────────────────────────────────────────────────────────────

def _lines(change: SpeciesChange) -> Iterable[Tuple[str, str, str, str]]:
    if change.was:
        yield "Constant", "", change.was, change.species
    for d in change.differences:
        yield d.label, d.what, d.before, d.after


def to_csv(result: Comparison) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Part", "Constant", "Name", "Change", "Group", "Field",
                "Before", "After"])
    for part, changes in (("Species", result.species),
                          ("Project", result.tables)):
        for c in changes:
            for row in list(_lines(c)) or [("", "", "", "")]:
                w.writerow([part, c.species, plain_cell(c.name), c.kind,
                            *map(plain_cell, row)])
    return out.getvalue()


def to_json(result: Comparison) -> str:
    def rows(changes):
        return [{"constant": c.species, "name": c.name, "change": c.kind,
                 **({"was": c.was} if c.was else {}),
                 "differences": [{
                     "group": d.group, "field": d.what, "before": d.before,
                     "after": d.after} for d in c.differences]}
                for c in changes]
    return json.dumps({"schema": "porysuite-z.species-comparison",
                       "schema_version": 1,
                       "species_before": result.before_count,
                       "species_after": result.after_count,
                       "species": rows(result.species),
                       "project": rows(result.tables)},
                      indent=1, ensure_ascii=False)


def to_markdown(result: Comparison, before: str = "Before",
                after: str = "After") -> str:
    n = result.counts()
    out = ["# Species data comparison", "",
           f"- Before: {before} ({result.before_count} species)",
           f"- After: {after} ({result.after_count} species)",
           f"- {n[CHANGED]} changed, {n[ADDED]} added, {n[REMOVED]} removed, "
           f"{n[RENAMED]} with a new constant", ""]
    for title, changes in (("Species", result.species),
                           ("Moves, abilities and other tables",
                            result.tables)):
        if not changes:
            continue
        out += [f"## {title}", ""]
        for c in changes:
            extra = "" if c.kind == CHANGED else f" ({c.kind})"
            out.append(f"### {c.name}{extra}")
            out.append("")
            if c.was:
                out.append(f"- Constant: {c.was} → {c.species}")
            group = None
            for d in c.differences:
                if d.label != group:
                    group = d.label
                    out.append(f"- **{group}**")
                out.append(f"  - {d.text}")
            out.append("")
    return "\n".join(out)
