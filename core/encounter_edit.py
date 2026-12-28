"""Editable, round-trip-faithful model of `src/data/wild_encounters.json`.

Separate from `core/encounter_data.py` (the read-only loader feeding the Pokédex
habitat panel). This one exists to *write*, so its discipline is:

* **Editing nothing changes nothing.** Dirtiness is tracked by the DATA, not by
  bytes, so a file another tool formatted differently (4-space, tabs, CRLF, no
  trailing newline) never reports dirty on load and is never rewritten unless
  the user actually changes an encounter. The file's own indent / newline style
  is detected and reproduced, so when a save IS needed the diff is minimal.
  `is_foreign_format` is exposed for the UI to warn when the file couldn't be
  reproduced exactly and a save would normalise it.

* **Categories are found by their `_mons` suffix, not a fixed list.** A hack may
  add its own (`hidden_mons`, …); convert/revert must carry every one, in the
  entry's own order, so nothing is dropped or reordered.

* **Time-of-day is PER-CATEGORY.** Each category (grass/surf/rock/fishing) is
  independently either a constant `{encounter_rate, mons}` table or a split
  `{ "time_of_day": [ {"phase": "morning", encounter_rate, mons}, … ] }`. So a
  cave can keep one constant water table while its grass varies by time, or a
  water-only spot can be constant while nothing else is. A category with no
  split, and any wholly-untouched entry, is byte-identical to vanilla.

  The per-phase set MUST be an array, not an object: the codegen (jsonproc/Inja)
  reorders object keys ALPHABETICALLY, which would emit the per-phase tables in
  the wrong order and silently send night encounters to the day table. Array
  position IS the table slot, matching the generated phase→slot map. Every split
  category on every map is kept in one canonical phase order so a single global
  slot map is valid.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from typing import List, Optional

# Canonical display/emit order for the categories vanilla knows. Only a
# presentation hint now — correctness uses the `_mons` suffix so unknown
# categories are never lost.
CATEGORY_ORDER = ("land_mons", "water_mons", "rock_smash_mons", "fishing_mons")

TIME_KEY = "time_of_day"
# Level range given to the blank slots of a newly added category. Wild
# Pokemon are never below level 5 in the stock games, so a new table starts
# at 5-8 rather than 1-1.
DEFAULT_MIN_LEVEL = 5
DEFAULT_MAX_LEVEL = 8

# A convenience marker the codegen reads: present on an entry iff ANY category
# is split, holding the map's phase order. It lets the template gate on one key
# and iterate the phases to emit the right number of headers, without hunting
# for whichever category happens to be the split one. Maintained automatically.
PHASES_KEY = "time_of_day_phases"


def _is_category(key: str) -> bool:
    return key.endswith("_mons")


class EncounterProject:
    """The whole encounter file, editable in place and saved faithfully."""

    def __init__(self, root: str, path: str, data: dict, raw: str):
        self.root = root
        self.path = path
        self.data = data
        self._raw = raw
        self._indent, self._trailing_nl, self._crlf = self._detect_format(raw)
        # Baseline for dirty-tracking: the file re-emitted in ITS OWN detected
        # format. Comparing against this (not against raw) means a formatting
        # difference never counts as an edit — only a real data change does.
        self._baseline = self._serialize()
        # If detection couldn't reproduce the file exactly, a save would
        # normalise its formatting. The UI can warn; we never do it silently on
        # a no-op (save() skips writing when the DATA is unchanged).
        self.is_foreign_format = (self._baseline != raw)

    # -- format detection / serialization -----------------------------------

    @staticmethod
    def _detect_format(raw: str):
        indent = 2
        m = re.search(r"\n([ \t]+)\S", raw)
        if m:
            ws = m.group(1)
            indent = "\t" if ws[0] == "\t" else len(ws)
        return indent, raw.endswith(("\n", "\r\n")), "\r\n" in raw

    def _serialize(self) -> str:
        s = json.dumps(self.data, indent=self._indent, ensure_ascii=False)
        if self._crlf:
            s = s.replace("\n", "\r\n")
        if self._trailing_nl:
            s += "\r\n" if self._crlf else "\n"
        return s

    # -- load / save --------------------------------------------------------

    @classmethod
    def load(cls, project_dir: str) -> "EncounterProject":
        path = os.path.join(project_dir, "src", "data", "wild_encounters.json")
        with open(path, encoding="utf-8", newline="") as fh:
            raw = fh.read()
        return cls(project_dir, path, json.loads(raw), raw)

    def is_dirty(self) -> bool:
        """True only when the DATA differs from what was loaded — never merely
        because the file's formatting differs from ours."""
        return self._serialize() != self._baseline

    def save(self) -> bool:
        """Write the file if (and only if) the data changed. Returns whether it
        wrote. Atomic (unique temp + fsync + replace)."""
        if not self.is_dirty():
            return False
        out = self._serialize()
        directory = os.path.dirname(self.path)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".wild_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(out)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self._raw = out
        self._baseline = out
        return True

    # -- navigation ---------------------------------------------------------

    def map_groups(self) -> List[dict]:
        return self.data.get("wild_encounter_groups", [])

    def entries(self) -> List[dict]:
        """Every encounter entry across all for-maps groups, in file order.

        Non-`for_maps` groups (Battle-Pike-style, indexed not keyed by map) are
        excluded deliberately — they aren't per-map, so a per-map time-of-day
        editor has nothing to do with them. Vanilla firered has none.
        """
        out = []
        for group in self.map_groups():
            if group.get("for_maps"):
                out.extend(group.get("encounters", []))
        return out

    def entry_for_map(self, map_const: str) -> Optional[dict]:
        for e in self.entries():
            if e.get("map") == map_const:
                return e
        return None

    def field_ratios(self, cat_key: str) -> List[int]:
        """The engine's fixed per-slot weights for a category, for display.

        These live in the group's `fields` (global, not per-map). They define
        how many slots a category has and each slot's relative chance — the
        `Slot Ratio` / `Encounter Chance` columns are computed from them and are
        read-only (the engine hard-codes them; a per-map override doesn't exist).
        """
        for group in self.map_groups():
            if not group.get("for_maps"):
                continue
            for field in group.get("fields", []):
                if field.get("type") == cat_key:
                    return list(field.get("encounter_rates", []))
        return []

    def category_slot_count(self, cat_key: str) -> int:
        return len(self.field_ratios(cat_key))

    def fishing_rod_labels(self) -> List[str]:
        """Which rod catches each fishing slot, in slot order.

        The rod is POSITIONAL in the engine — Old/Good/Super Rod each own a
        fixed run of the fishing slots. Read straight from the project's own
        `gFishingSlotWeights[]`, whose entries name their rod
        (``..._OLD_ROD_SLOT_0``, ``..._SUPER_ROD_SLOT_9``), so a project that
        redistributed the slots is reflected exactly. Falls back to the stock
        firered split (Old 2 / Good 3 / Super 5) sized to the actual slot count
        if the array can't be read.
        """
        import re as _re
        n = self.category_slot_count("fishing_mons")
        try:
            path = os.path.join(self.root, "src", "wild_encounter.c")
            with open(path, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            m = _re.search(r"gFishingSlotWeights\s*\[[^\]]*\]\s*=\s*\{(.*?)\};",
                           src, _re.DOTALL)
            if m:
                # A weight entry may mention two slot ids (SLOT_n and SLOT_n-1,
                # for the difference); key by unique slot number so each slot is
                # labelled once, then read them back in slot order.
                slots = {}
                for t in _re.finditer(
                        r"_(OLD|GOOD|SUPER)_ROD_SLOT_(\d+)", m.group(1)):
                    slots[int(t.group(2))] = "%s Rod" % t.group(1).title()
                if slots:
                    return [slots[i] for i in sorted(slots)][:n]
        except Exception:
            pass
        # Fallback: stock 2 / 3 / 5, clipped/extended to the real slot count.
        stock = (["Old Rod"] * 2 + ["Good Rod"] * 3 + ["Super Rod"] * 5)
        if n <= len(stock):
            return stock[:n]
        return stock + ["Super Rod"] * (n - len(stock))

    # -- time-of-day shape --------------------------------------------------

    @classmethod
    def is_time_aware(cls, entry: dict) -> bool:
        """A map is time-aware — the engine emits per-phase headers for it — if
        ANY of its categories is split by time of day."""
        return any(cls.is_category_split(entry.get(k))
                   for k in cls._category_keys(entry))

    @staticmethod
    def _category_keys(entry: dict) -> List[str]:
        """Category keys in the entry, in the entry's own order."""
        return [k for k in entry if _is_category(k)]

    @staticmethod
    def is_category_split(cat_value) -> bool:
        """Is this category a per-phase set rather than one constant table?"""
        return isinstance(cat_value, dict) and TIME_KEY in cat_value

    @classmethod
    def is_split(cls, entry: dict, cat_key: str) -> bool:
        return cls.is_category_split(entry.get(cat_key))

    @classmethod
    def phase_keys_of(cls, entry: dict) -> List[str]:
        """The phases used by this map's split categories, in table-slot order.

        Every split category on a map shares the same phase set, so the first
        one found answers for the map. Empty when nothing is split.
        """
        for k in cls._category_keys(entry):
            cv = entry.get(k)
            if cls.is_category_split(cv):
                return [ph.get("phase") for ph in cv[TIME_KEY]]
        return []

    @classmethod
    def category_table(cls, entry: dict, cat_key: str,
                       phase_key: Optional[str] = None) -> Optional[dict]:
        """The `{encounter_rate, mons}` table for a category.

        For a split category, the table for `phase_key` (or the first phase if
        omitted). For a constant category, the category itself. None if the map
        has no such category.
        """
        cv = entry.get(cat_key)
        if cv is None:
            return None
        if not cls.is_category_split(cv):
            return cv
        phases = cv[TIME_KEY]
        if phase_key is None:
            return phases[0] if phases else None
        for ph in phases:
            if ph.get("phase") == phase_key:
                return ph
        return None

    def split_category(self, entry: dict, cat_key: str,
                       phase_keys: List[str]) -> None:
        """Make ONE category vary by time of day, seeding every phase with a
        copy of its current table. Other categories are untouched — a cave can
        keep constant water while its grass varies, and vice versa.

        No-op if the category is absent or already split. `phase_keys` order is
        the table-slot order and must be the project's canonical phase order.
        """
        cv = entry.get(cat_key)
        if cv is None or self.is_category_split(cv):
            return
        if not phase_keys:
            raise ValueError("split_category needs at least one phase")
        base = {k: cv[k] for k in cv}          # {encounter_rate, mons}, in order
        phases = []
        for pk in phase_keys:
            block = {"phase": pk}
            block.update(json.loads(json.dumps(base)))
            phases.append(block)
        entry[cat_key] = {TIME_KEY: phases}
        self._sync_phases_key(entry)

    def merge_category(self, entry: dict, cat_key: str,
                       keep_phase_key: str) -> None:
        """Collapse ONE split category back to a single table (the kept phase).

        Raises if the phase doesn't exist — silently defaulting to empty would
        wipe the category. Restores the table's own key order so an unedited
        split→merge is byte-identical.
        """
        cv = entry.get(cat_key)
        if not self.is_category_split(cv):
            return
        block = None
        for ph in cv[TIME_KEY]:
            if ph.get("phase") == keep_phase_key:
                block = ph
                break
        if block is None:
            raise KeyError(
                "phase %r is not one of %s's phases (%s); refusing to merge, "
                "which would wipe the table."
                % (keep_phase_key, cat_key,
                   ", ".join(p.get("phase") for p in cv[TIME_KEY])))
        entry[cat_key] = {k: block[k] for k in block if k != "phase"}
        self._sync_phases_key(entry)

    def copy_phase_to(self, entry: dict, cat_key: str, source_phase_key: str,
                      target_phase_keys: Optional[List[str]] = None) -> List[str]:
        """Overwrite the chosen phases of a split category with a deep copy of
        `source_phase_key`'s table (encounter_rate + mons), so one loadout can
        be filled in once and stamped onto other times of day. `None` means
        every other phase. Each phase keeps its own `phase` key and field
        order; phases not chosen are untouched. Returns the phases written
        (empty if the category isn't split or the source phase is missing).
        """
        cv = entry.get(cat_key)
        if not self.is_category_split(cv):
            return []
        src = None
        for ph in cv[TIME_KEY]:
            if ph.get("phase") == source_phase_key:
                src = ph
                break
        if src is None:
            return []
        done = []
        for ph in cv[TIME_KEY]:
            pk = ph.get("phase")
            if pk == source_phase_key:
                continue
            if target_phase_keys is not None and pk not in target_phase_keys:
                continue
            ph.clear()
            ph["phase"] = pk
            for k in src:
                if k != "phase":
                    ph[k] = json.loads(json.dumps(src[k]))   # deep copy
            done.append(pk)
        return done

    @staticmethod
    def is_empty_species(species) -> bool:
        return species in (None, "", "SPECIES_NONE")

    @classmethod
    def empty_slot_count(cls, table: dict) -> int:
        """How many slots of a table hold no species."""
        return sum(1 for m in (table or {}).get("mons", [])
                   if cls.is_empty_species(m.get("species")))

    @classmethod
    def has_empty_slots_while_on(cls, table: dict) -> bool:
        """True when encounters can happen (rate above 0) but some slot is
        empty. The stock engine starts a battle with whatever species the
        rolled slot holds, so an empty slot gives a broken battle."""
        try:
            rate = int((table or {}).get("encounter_rate", 0))
        except (TypeError, ValueError):
            return False
        return rate > 0 and cls.empty_slot_count(table) > 0

    @staticmethod
    def clear_table(table: dict) -> bool:
        """Turn a table's encounters off: rate 0 and every slot's species
        SPECIES_NONE. Levels and any other keys are kept. Only values that
        differ are written; returns whether anything changed."""
        changed = False
        if table.get("encounter_rate") != 0:
            table["encounter_rate"] = 0
            changed = True
        for m in table.get("mons", []):
            if m.get("species") != "SPECIES_NONE":
                m["species"] = "SPECIES_NONE"
                changed = True
        return changed

    def _sync_phases_key(self, entry: dict) -> None:
        """Keep `PHASES_KEY` present iff the entry has any split category. Placed
        at the end so a split→merge round-trip removes it and restores the exact
        original byte layout."""
        phases = self.phase_keys_of(entry)
        if phases:
            entry[PHASES_KEY] = phases      # add-at-end or update-in-place
        else:
            entry.pop(PHASES_KEY, None)

    def add_category(self, entry: dict, cat_key: str, slot_count: int,
                     default_rate: int = 0) -> None:
        """Add an empty constant category with `slot_count` blank slots, placed
        in canonical order. No-op if it already exists."""
        if cat_key in entry:
            return
        table = {"encounter_rate": default_rate,
                 "mons": [{"min_level": DEFAULT_MIN_LEVEL,
                           "max_level": DEFAULT_MAX_LEVEL,
                           "species": "SPECIES_NONE"} for _ in range(slot_count)]}
        self._insert_category(entry, cat_key, table)

    @staticmethod
    def _insert_category(entry: dict, cat_key: str, value) -> None:
        """Put a NEW category into `entry` in canonical order."""
        # Insert the new category in canonical order WITHOUT moving anything
        # else: before the first existing canonical category that ranks after
        # it, otherwise right after the last category. Keys PorySuite does not
        # know (a project's own *_mons category, extra fields) keep their place.
        def _rank(k):
            return CATEGORY_ORDER.index(k) if k in CATEGORY_ORDER else None
        r = _rank(cat_key)
        keys = list(entry)
        at = None
        if r is not None:
            for i, k in enumerate(keys):
                rk = _rank(k)
                if rk is not None and rk > r:
                    at = i
                    break
        if at is None:
            cats = [i for i, k in enumerate(keys) if _is_category(k)]
            at = cats[-1] + 1 if cats else len(keys)
        items = list(entry.items())
        items.insert(at, (cat_key, value))
        entry.clear()
        entry.update(items)

    @staticmethod
    def set_levels(table: dict, min_level: int, max_level: int) -> int:
        """Give every slot of one `{encounter_rate, mons}` table the same level
        range. Only values that actually differ are written, so applying the
        range a table already has changes nothing. Returns how many slots
        changed."""
        changed = 0
        for mon in (table or {}).get("mons", []):
            hit = False
            if mon.get("min_level") != min_level:
                mon["min_level"] = min_level
                hit = True
            if mon.get("max_level") != max_level:
                mon["max_level"] = max_level
                hit = True
            changed += hit
        return changed

    def copy_categories(self, src_entry: dict, dst_entry: dict,
                        cat_keys: List[str]) -> List[str]:
        """Copy whole categories (constant or split by time of day) from one
        map's entry to another's, as deep copies. A category the destination
        already has is replaced where it stands; a new one is placed in
        canonical order. Everything else on the destination is left alone.
        Returns the categories copied."""
        done = []
        for k in cat_keys:
            if k not in src_entry or not _is_category(k):
                continue
            value = json.loads(json.dumps(src_entry[k]))       # deep copy
            if k in dst_entry:
                dst_entry[k] = value                           # keeps its place
            else:
                self._insert_category(dst_entry, k, value)
            done.append(k)
        if done:
            self._sync_phases_key(dst_entry)
        return done

    def remove_category(self, entry: dict, cat_key: str) -> None:
        """Remove a category entirely (constant or split)."""
        entry.pop(cat_key, None)

    def add_map_entry(self, map_const: str, base_label: str) -> Optional[dict]:
        """Create an empty encounter entry for a map that has none yet.

        Appended to the first `for_maps` group with no categories — the caller
        adds those next. Returns the new entry, or None if the file has no
        for-maps group to hold it (a malformed wild_encounters.json).
        """
        entry = {"map": map_const, "base_label": base_label}
        for group in self.map_groups():
            if group.get("for_maps"):
                group.setdefault("encounters", []).append(entry)
                return entry
        return None

    def base_labels(self) -> set:
        """Every base_label in the file — so a new one can be made unique."""
        return {e.get("base_label") for e in self.entries()
                if e.get("base_label")}
