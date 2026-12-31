"""core/family_config.py — balancing families for the Family Balance Assistant
(phase 2).

A project's evolution data can describe much more than simple families:
branching lines, devolution, circular transformations, and links between
otherwise separate families. For BALANCING, a designer wants to compare a
smaller group — "this line" — while the move-inheritance analysis still has to
know about every link. This module keeps the two apart:

* **The transformation network** — every link in the evolution data, each
  given a kind: ``evolution``, ``devolution``, ``cyclic`` (part of a loop
  that remains after devolution is set aside) or ``ambiguous`` (a loop in a
  project with no devolution convention). Nothing is ever dropped from it,
  so ``inheritance_sources`` still sees devolution and excluded links (a
  species that devolves keeps the moves it learned).
* **Balancing families** — groups built from the evolution, cyclic and
  ambiguous links the user has not excluded, plus manually defined groups,
  with an evolution stage per member (automatic, or set by the user).

Link kinds come from ``core.stat_balance.classify_evolution_edges``. This
module never changes evolution data: the overrides are a separate document
(``FamilyConfig``), stored per project in ``src/data/family_balance.json``
by ``FamilyConfigStore``, which keeps every key it does not understand.

Pure logic, no Qt.
"""
from __future__ import annotations

import copy
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core.family_profiles import assign_stages, family_components
from core.stat_balance import classify_evolution_edges

_log = logging.getLogger("FamilyBalance")

CONFIG_RELPATH = os.path.join("src", "data", "family_balance.json")
CONFIG_FORMAT_VERSION = 1

KIND_EVOLUTION = "evolution"
KIND_DEVOLUTION = "devolution"
KIND_CYCLIC = "cyclic"
KIND_AMBIGUOUS = "ambiguous"

KIND_LABELS = {
    KIND_EVOLUTION: "Evolution",
    KIND_DEVOLUTION: "Devolution",
    KIND_CYCLIC: "Circular transformation",
    KIND_AMBIGUOUS: "Loop (direction unclear)",
}

#: Kinds that join species into one balancing family unless excluded.
#: Devolution never does: it only mirrors an evolution that already does.
GROUPING_KINDS = (KIND_EVOLUTION, KIND_CYCLIC, KIND_AMBIGUOUS)


# ─────────────────────────────────────────────────────────────────────────────
# Overrides document
# ─────────────────────────────────────────────────────────────────────────────

class FamilyConfig:
    """The user's overrides, as a JSON-shaped document.

    Known keys::

        {"format_version": 1,
         "excluded_links": [["SPECIES_A", "SPECIES_B"], ...],
         "groups": [{"name": "...", "members": ["SPECIES_X", ...]}, ...],
         "stages": {"SPECIES_X": 2, ...},
         "intentional": {"SPECIES_X": ["base_stats", ...], ...},
         "egg_species_kept": {"SPECIES_X": ["SPECIES_Y", "SPECIES_Z"], ...}}

    ``intentional`` marks a species' field as an intentional difference from
    its family (phase 3): the comparison stops highlighting it and
    normalization leaves it alone.

    ``egg_species_kept`` records an Egg Species entry the user chose to keep
    although it disagrees with the family (``core.egg_species.egg_issues``):
    ``[what its eggs hatch as, what was suggested (or null)]``. It only
    silences that exact situation; once either side changes, the warning
    comes back.

    Every other key, and every unknown key inside a group, is kept exactly
    as it was read. Entries naming species the project no longer has are
    kept too (they are reported, never deleted).
    """

    def __init__(self, doc: Optional[Dict] = None):
        self.doc: Dict = copy.deepcopy(doc) if isinstance(doc, dict) else {}

    # -- reading -----------------------------------------------------------

    def excluded_links(self) -> List[Tuple[str, str]]:
        out = []
        for row in self.doc.get("excluded_links") or []:
            if (isinstance(row, list) and len(row) == 2
                    and all(isinstance(x, str) for x in row)):
                out.append((row[0], row[1]))
        return out

    def is_excluded(self, parent: str, child: str) -> bool:
        return (parent, child) in set(self.excluded_links())

    def groups(self) -> List[Dict]:
        """Valid groups only: a dict with a list of species constants."""
        out = []
        for g in self.doc.get("groups") or []:
            if (isinstance(g, dict) and isinstance(g.get("members"), list)
                    and all(isinstance(m, str) for m in g["members"])):
                out.append(g)
        return out

    def stages(self) -> Dict[str, int]:
        raw = self.doc.get("stages")
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items()
                if isinstance(k, str) and isinstance(v, int)
                and not isinstance(v, bool) and v >= 0}

    def intentional(self) -> Dict[str, List[str]]:
        raw = self.doc.get("intentional")
        if not isinstance(raw, dict):
            return {}
        return {k: [f for f in v if isinstance(f, str)]
                for k, v in raw.items()
                if isinstance(k, str) and isinstance(v, list)}

    def is_intentional(self, species: str, field_key: str) -> bool:
        return field_key in self.intentional().get(species, [])

    def egg_kept(self) -> Dict[str, List]:
        raw = self.doc.get("egg_species_kept")
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items()
                if isinstance(k, str) and isinstance(v, list) and len(v) == 2}

    def referenced_species(self) -> List[str]:
        seen: List[str] = []
        for a, b in self.excluded_links():
            seen += [a, b]
        for g in self.groups():
            seen += g["members"]
        seen += list(self.stages())
        seen += list(self.intentional())
        for k, v in self.egg_kept().items():
            seen += [k] + [x for x in v if isinstance(x, str)]
        return list(dict.fromkeys(seen))

    # -- editing (each changes only its own entries) ------------------------

    def set_link_excluded(self, parent: str, child: str,
                          excluded: bool) -> None:
        rows = self.doc.setdefault("excluded_links", [])
        if not isinstance(rows, list):
            rows = self.doc["excluded_links"] = []
        present = [i for i, r in enumerate(rows)
                   if isinstance(r, list) and r == [parent, child]]
        if excluded and not present:
            rows.append([parent, child])
        elif not excluded:
            for i in reversed(present):
                del rows[i]
            if not rows:
                del self.doc["excluded_links"]

    def set_stage(self, species: str, stage: Optional[int]) -> None:
        """A stage of None returns the species to its automatic stage."""
        stages = self.doc.get("stages")
        if not isinstance(stages, dict):
            if stage is None:
                return
            stages = self.doc["stages"] = {}
        if stage is None:
            stages.pop(species, None)
            if not stages:
                del self.doc["stages"]
        else:
            stages[species] = int(stage)

    def set_intentional(self, species: str, field_key: str,
                        on: bool) -> bool:
        """Mark or unmark *field_key* of *species* as an intentional
        difference. Returns False, changing nothing, when the stored entry is
        not in a shape this version understands (it is kept as it is)."""
        raw = self.doc.get("intentional")
        if raw is None:
            if not on:
                return True
            raw = self.doc["intentional"] = {}
        if not isinstance(raw, dict):
            return False
        fields = raw.get(species)
        if fields is None:
            if not on:
                return True
            fields = raw[species] = []
        if not isinstance(fields, list):
            return False
        if on and field_key not in fields:
            fields.append(field_key)
        elif not on:
            fields[:] = [f for f in fields if f != field_key]
            if not fields:
                del raw[species]
            if not raw:
                del self.doc["intentional"]
        return True

    def set_egg_kept(self, species: str, current: Optional[str],
                     suggested: Optional[str] = None) -> bool:
        """Keep *species*' Egg Species entry on purpose (*current* is what
        its eggs hatch as, *suggested* what the check suggested), or forget
        that with *current* None. Returns False, changing nothing, when the
        stored entry is not in a shape this version understands."""
        raw = self.doc.get("egg_species_kept")
        if raw is None:
            if current is None:
                return True
            raw = self.doc["egg_species_kept"] = {}
        if not isinstance(raw, dict):
            return False
        if current is None:
            raw.pop(species, None)
            if not raw:
                del self.doc["egg_species_kept"]
        else:
            raw[species] = [current, suggested]
        return True

    def add_group(self, name: str, members: Sequence[str]) -> None:
        """Define a balancing group. Its members leave any other group (a
        species belongs to one balancing family)."""
        members = list(dict.fromkeys(members))
        groups = self.doc.get("groups")
        if not isinstance(groups, list):
            groups = self.doc["groups"] = []
        for g in groups:
            if isinstance(g, dict) and isinstance(g.get("members"), list):
                g["members"] = [m for m in g["members"] if m not in members]
        groups[:] = [g for g in groups if not (
            isinstance(g, dict) and isinstance(g.get("members"), list)
            and not g["members"])]
        groups.append({"name": name, "members": members})

    def remove_group_of(self, species: str) -> None:
        """Remove the group that has *species* as a member (with all of its
        entries, including ones naming species the project lacks)."""
        groups = self.doc.get("groups")
        if not isinstance(groups, list):
            return
        groups[:] = [g for g in groups if not (
            isinstance(g, dict) and isinstance(g.get("members"), list)
            and species in g["members"])]
        if not groups:
            del self.doc["groups"]

    def is_empty(self) -> bool:
        return not any(k for k in self.doc if k != "format_version")


class FamilyConfigStore:
    """Reads and writes a project's ``src/data/family_balance.json``.

    * A missing file is an empty configuration; it is only created once the
      user has made an override.
    * Writing with no change writes nothing (``save`` compares with the
      bytes it read).
    * An unreadable file is never overwritten: ``load`` reports the problem
      and ``save`` refuses until the file is fixed or moved.
    """

    def __init__(self, project_root: str):
        self.path = os.path.join(project_root, CONFIG_RELPATH)
        self._loaded_text: Optional[str] = None
        self.error: str = ""

    def load(self) -> FamilyConfig:
        self.error = ""
        self._loaded_text = None
        try:
            with open(self.path, "r", encoding="utf-8", newline="") as fh:
                text = fh.read()
        except FileNotFoundError:
            return FamilyConfig()
        except OSError as exc:
            self.error = f"cannot read {CONFIG_RELPATH}: {exc}"
            return FamilyConfig()
        self._loaded_text = text
        try:
            doc = json.loads(text)
        except ValueError as exc:
            self.error = f"{CONFIG_RELPATH} is not valid JSON: {exc}"
            return FamilyConfig()
        if not isinstance(doc, dict):
            self.error = f"{CONFIG_RELPATH} does not hold a JSON object"
            return FamilyConfig()
        return FamilyConfig(doc)

    def render(self, config: FamilyConfig) -> str:
        doc = dict(config.doc)
        if "format_version" not in doc:
            doc = {"format_version": CONFIG_FORMAT_VERSION, **doc}
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        if self._loaded_text and "\r\n" in self._loaded_text:
            text = text.replace("\n", "\r\n")
        return text

    def save(self, config: FamilyConfig) -> Tuple[bool, str]:
        """Write the configuration. Returns ``(written, problem)``."""
        if self.error:
            return False, (f"Family settings were not saved: {self.error}. "
                           f"Fix or move the file, then save again.")
        if self._loaded_text is None and config.is_empty():
            return False, ""
        if self._loaded_text is not None:
            try:
                if json.loads(self._loaded_text) == config.doc:
                    return False, ""
            except ValueError:
                pass
        text = self.render(config)
        if text == self._loaded_text:
            return False, ""
        tmp = self.path + ".porysuite-tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            os.replace(tmp, self.path)
        except OSError as exc:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False, f"Family settings were not saved: {exc}"
        self._loaded_text = text
        return True, ""


# ─────────────────────────────────────────────────────────────────────────────
# The network and its balancing families
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Link:
    parent: str
    child: str
    kind: str
    methods: List[Tuple[str, object]]   # every (method, param) row, in order
    excluded: bool = False              # set aside from balancing by the user


@dataclass
class BalanceFamily:
    key: str                     # stable id: first member, or "group:<first>"
    members: List[str]           # ordered by stage, then species order
    stages: Dict[str, int]
    auto_stages: Dict[str, int]
    manual: bool = False         # a user-defined group
    name: str = ""
    notes: List[str] = field(default_factory=list)

    @property
    def depth(self) -> int:
        return max(self.stages.values()) if self.stages else 0

    def stage_key(self, species: str) -> str:
        """Same form as the vanilla benchmarks: ``"single"`` or
        ``"<stage>/<last stage>"``."""
        if len(self.members) == 1:
            return "single"
        return f"{self.stages[species]}/{self.depth}"


class FamilyNetwork:
    """The project's transformation network and balancing families."""

    def __init__(self, species: Sequence[str],
                 evolutions: Mapping[str, Sequence[Mapping]],
                 config: Optional[FamilyConfig] = None,
                 names: Optional[Mapping[str, str]] = None):
        self.species = list(dict.fromkeys(species))
        # Every species' evolution rows exactly as given (read only), for
        # analyses that follow the engine's own table walks.
        self.evolution_rows: Dict[str, List[Mapping]] = {
            s: list(rows or []) for s, rows in evolutions.items()}
        self.config = config or FamilyConfig()
        self.names = dict(names or {})
        known = set(self.species)
        order = {s: i for i, s in enumerate(self.species)}

        edges = classify_evolution_edges(
            {s: list(rows or []) for s, rows in evolutions.items()})
        reverse = set(edges.reverse)
        cyclic = edges.cyclic_groups
        ambiguous = edges.ambiguous_groups

        links: Dict[Tuple[str, str], Link] = {}
        for src, rows in evolutions.items():
            for row in rows or []:
                tgt = (row or {}).get("targetSpecies")
                if not isinstance(tgt, str) or not tgt or tgt == src:
                    continue
                key = (src, tgt)
                if key not in links:
                    if key in reverse:
                        kind = KIND_DEVOLUTION
                    elif any(src in g and tgt in g for g in ambiguous):
                        kind = KIND_AMBIGUOUS
                    elif any(src in g and tgt in g for g in cyclic):
                        kind = KIND_CYCLIC
                    else:
                        kind = KIND_EVOLUTION
                    links[key] = Link(src, tgt, kind, [],
                                      self.config.is_excluded(src, tgt))
                links[key].methods.append((row.get("method"),
                                           row.get("param")))
        self.links: List[Link] = list(links.values())
        self._links = links

        # Balancing graph: grouping links the user kept, between species
        # the project actually has.
        grouped: Dict[str, Dict] = {}
        for g in self.config.groups():
            for m in g["members"]:
                if m in known:
                    grouped[m] = g
        forward: Dict[str, List[str]] = {}
        for ln in self.links:
            if (ln.kind in GROUPING_KINDS and not ln.excluded
                    and ln.parent in known and ln.child in known):
                forward.setdefault(ln.parent, []).append(ln.child)
        self.balance_forward = forward

        def sub_forward(members: Iterable[str]) -> Dict[str, List[str]]:
            ms = set(members)
            return {p: [c for c in cs if c in ms]
                    for p, cs in forward.items() if p in ms}

        user_stages = self.config.stages()
        self.families: List[BalanceFamily] = []
        free = [s for s in self.species if s not in grouped]
        for comp in family_components(free, sub_forward(free)):
            members = sorted(comp, key=order.get)
            self.families.append(self._family(
                members[0], members, sub_forward(members), user_stages,
                order, manual=False, name=""))
        seen_groups: List[int] = []
        for g in self.config.groups():
            if id(g) in seen_groups:
                continue
            seen_groups.append(id(g))
            members = sorted((m for m in dict.fromkeys(g["members"])
                              if m in known and grouped.get(m) is g),
                             key=order.get)
            if not members:
                continue
            name = str(g.get("name") or "")
            self.families.append(self._family(
                f"group:{members[0]}", members, sub_forward(members),
                user_stages, order, manual=True, name=name))
        self.families.sort(key=lambda f: min(order[m] for m in f.members))
        self._family_of = {m: f for f in self.families for m in f.members}
        self.stale_references = [s for s in self.config.referenced_species()
                                 if s not in known]
        self._annotate()

    def _family(self, key, members, fwd, user_stages, order, manual, name):
        auto = assign_stages(members, fwd)
        stages = {m: user_stages.get(m, auto[m]) for m in members}
        ordered = sorted(members, key=lambda m: (stages[m], order[m]))
        return BalanceFamily(key, ordered, stages, auto, manual, name)

    def _annotate(self) -> None:
        nm = self.display
        for fam in self.families:
            inside = set(fam.members)
            kids: Dict[str, List[str]] = {}
            parents: Dict[str, List[str]] = {}
            for p, cs in self.balance_forward.items():
                for c in cs:
                    if p in inside and c in inside:
                        kids.setdefault(p, []).append(c)
                        parents.setdefault(c, []).append(p)
            for p, cs in kids.items():
                if len(cs) > 1:
                    fam.notes.append(f"{nm(p)} branches into "
                                     f"{', '.join(nm(c) for c in cs)}.")
            for c, ps in parents.items():
                if len(ps) > 1:
                    fam.notes.append(
                        f"{nm(c)} can be reached from "
                        f"{', '.join(nm(p) for p in ps)} — if that joins "
                        f"separate families, exclude the extra links from "
                        f"balancing.")
            kinds = {ln.kind for ln in self.links
                     if ln.parent in inside or ln.child in inside}
            if KIND_DEVOLUTION in kinds:
                fam.notes.append("Has devolution links (not used for "
                                 "balancing; still used for move "
                                 "inheritance).")
            if KIND_CYCLIC in kinds:
                fam.notes.append("Has a circular transformation: stages "
                                 "are a starting guess — set them if "
                                 "needed.")
            if KIND_AMBIGUOUS in kinds:
                fam.notes.append("Has a loop whose direction the project "
                                 "does not make clear: check the stages.")
            if any(fam.stages[m] != fam.auto_stages[m] for m in fam.members):
                fam.notes.append("Some stages are set by hand.")
            out = [ln for ln in self.links if ln.excluded
                   and (ln.parent in inside or ln.child in inside)]
            if out:
                fam.notes.append(f"{len(out)} link(s) excluded from "
                                 f"balancing.")

    # -- queries -----------------------------------------------------------

    def display(self, species: str) -> str:
        return self.names.get(species) or species.replace("SPECIES_", "")

    def family_of(self, species: str) -> Optional[BalanceFamily]:
        return self._family_of.get(species)

    def links_touching(self, members: Iterable[str]) -> List[Link]:
        ms = set(members)
        return [ln for ln in self.links
                if ln.parent in ms or ln.child in ms]

    def link(self, parent: str, child: str) -> Optional[Link]:
        return self._links.get((parent, child))

    def inheritance_sources(self, species: str) -> List[str]:
        """Every species whose learned moves can end up on *species* by
        transforming into it, through ANY chain of links — evolution,
        devolution, circular and excluded links included (moves are kept
        when a species transforms). Closest first."""
        into: Dict[str, List[str]] = {}
        for ln in self.links:
            into.setdefault(ln.child, []).append(ln.parent)
        seen = {species}
        out: List[str] = []
        queue = [species]
        while queue:
            cur = queue.pop(0)
            for p in into.get(cur, []):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
                    queue.append(p)
        return out


def network_from_manager(manager, config: Optional[FamilyConfig] = None
                         ) -> FamilyNetwork:
    """Build the network from a loaded project (unsaved edits included: the
    manager's in-memory evolution data is read)."""
    data = manager.get_pokemon_data() or {}
    species = [s for s in data if isinstance(s, str)
               and s.startswith("SPECIES_") and s not in ("SPECIES_NONE",
                                                          "SPECIES_EGG")]
    evos: Dict[str, List[Dict]] = {}
    for sp in species:
        try:
            rows = [r for r in (manager.get_evolutions(sp) or [])
                    if isinstance(r, dict)]
        except Exception:
            _log.exception("could not read evolutions of %s", sp)
            rows = []
        if rows:
            evos[sp] = rows
    names = {}
    for sp in species:
        entry = data.get(sp) or {}
        names[sp] = str(entry.get("name") or "") if isinstance(entry, dict) \
            else ""
    return FamilyNetwork(species, evos, config, names)
