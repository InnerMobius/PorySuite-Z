"""
Heal-location data access — read/write ``src/data/heal_locations.json``.

Heal locations are the places the game can send the player back to: where
they land after flying or teleporting, and where they reappear after the whole
party faints. pokefirered generates ``include/constants/heal_locations.h`` and
``src/data/heal_locations.h`` from this JSON at build time (through the
template ``src/data/heal_locations.json.txt``), so editing the JSON is all
that's needed.

A stock entry:
  {
    "id":          "HEAL_LOCATION_PALLET_TOWN",   # constant name
    "map":         "MAP_PALLET_TOWN",             # where flying lands you
    "x": 6, "y": 8,                               #   + its coords
    "respawn_map": "MAP_..._PLAYERS_HOUSE_1F",    # where the player reappears
    "respawn_npc": "LOCALID_MOM"                  # NPC faced on respawn (or "0")
  }

A project's template may read MORE keys per entry (see ``engine_fields``):
which ones, and whether an entry may leave them out, is decided by THAT
project's template, never assumed here. ``save`` therefore keeps every key of
every entry exactly as it found it, in its original position, and only
normalises the handful of keys this module understands.

Pure logic (no Qt) so it can be unit-tested.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Tuple

# Keys every stock project needs on every entry.
CORE_FIELDS = ("id", "map", "x", "y", "respawn_map", "respawn_npc")

# Extra keys this editor gives a dedicated control when a project's template
# reads them (all optional in such templates: leaving one out keeps the
# engine's normal behaviour).
#   respawn_x / respawn_y — the tile in the respawn map the player appears on
#   respawn_dir           — the way the player faces when they appear
EXTENDED_INT_FIELDS = ("respawn_x", "respawn_y")
EXTENDED_DIR_FIELD = "respawn_dir"

#: The four facings offered for ``respawn_dir`` (constants from
#: include/constants/global.h, identical in every pokefirered-based project).
DIRECTIONS = ("DIR_SOUTH", "DIR_NORTH", "DIR_WEST", "DIR_EAST")


def json_path(root: str) -> str:
    return os.path.join(root, "src", "data", "heal_locations.json")


def template_path(root: str) -> str:
    return os.path.join(root, "src", "data", "heal_locations.json.txt")


def load(root: str) -> List[Dict]:
    """Return the list of heal-location dicts (empty list if missing/bad).

    Key order inside each entry is the file's own order (``json`` keeps it).
    """
    p = json_path(root)
    if not os.path.isfile(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    return list(data.get("heal_locations", []) or [])


def ids(root: str) -> List[str]:
    """The ``HEAL_LOCATION_*`` ids defined in the JSON, in file order."""
    out: List[str] = []
    for loc in load(root):
        lid = str(loc.get("id", "")).strip() if isinstance(loc, dict) else ""
        if lid and lid not in out:
            out.append(lid)
    return out


# ── What THIS project's engine reads ────────────────────────────────────────

_FIELD_RE = re.compile(r"\bheal_location\.(\w+)")
_EXISTS_RE = re.compile(
    r"""existsIn\s*\(\s*heal_location\s*,\s*["'](\w+)["']\s*\)""")


def engine_fields(root: str) -> Dict[str, bool]:
    """Every per-entry key the project's generator template reads.

    Returns ``{key: optional}`` in the order the template first uses them;
    *optional* is True when the template guards the key with
    ``existsIn(heal_location, "key")`` (an entry may leave it out and get the
    engine's normal behaviour). Empty when the template cannot be read — the
    caller then behaves exactly like a stock project.
    """
    p = template_path(root)
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return {}
    optional = set(_EXISTS_RE.findall(text))
    out: Dict[str, bool] = {}
    for key in _FIELD_RE.findall(text):
        if key not in out:
            out[key] = key in optional
    # A key only ever tested with existsIn (never printed) is still one the
    # engine reacts to.
    for key in _EXISTS_RE.findall(text):
        if key not in out:
            out[key] = True
    return out


# ── Who stands on a map ─────────────────────────────────────────────────────

def map_json_index(root: str) -> Dict[str, str]:
    """``{MAP_CONSTANT: path to its map.json}`` for every map in the project.
    Built once per dialog; reads each map.json's ``id``."""
    out: Dict[str, str] = {}
    maps_dir = os.path.join(root, "data", "maps")
    try:
        folders = sorted(os.listdir(maps_dir))
    except OSError:
        return out
    for folder in folders:
        mj = os.path.join(maps_dir, folder, "map.json")
        try:
            with open(mj, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        mid = data.get("id") if isinstance(data, dict) else None
        if isinstance(mid, str) and mid and mid not in out:
            out[mid] = mj
    return out


def map_local_ids(map_json: str) -> List[str]:
    """The ``local_id`` names of the people in one map.json, in file order —
    the choices for "Respawn NPC". Empty when it cannot be read."""
    try:
        with open(map_json, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError, TypeError):
        return []
    out: List[str] = []
    for obj in (data.get("object_events") or []) if isinstance(data, dict) else []:
        lid = obj.get("local_id") if isinstance(obj, dict) else None
        if isinstance(lid, str) and lid and lid not in out:
            out.append(lid)
    return out


# ── Save ────────────────────────────────────────────────────────────────────

def _strip(v):
    return v.strip() if isinstance(v, str) else v


def _as_int(v):
    """An int for a number typed or stored as text; anything else unchanged."""
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        return s
    return v


def normalise_entry(loc: Dict) -> Dict:
    """A copy of *loc* ready to write: same keys, same order, same values.

    Only the keys this module understands are tidied (text trimmed, numbers
    made numbers). Any other key — one a project's own engine reads — is
    copied exactly. A managed OPTIONAL key holding ``None`` or ``""`` is the
    "use the engine's default" state and is left out of the entry.
    """
    out: Dict = {}
    for key, val in loc.items():
        if key in ("id", "map", "respawn_map"):
            out[key] = _strip(val)
        elif key in ("x", "y"):
            out[key] = _as_int(val)
        elif key == "respawn_npc":
            val = _strip(val)
            out[key] = "0" if val == "" or val is None else val
        elif key in EXTENDED_INT_FIELDS or key == EXTENDED_DIR_FIELD:
            val = _strip(val)
            if val is None or val == "":
                continue            # engine default: write no key at all
            out[key] = _as_int(val) if key in EXTENDED_INT_FIELDS else val
        else:
            out[key] = val          # not ours: byte-for-byte
    return out


def problems_blocking_save(locations: List[Dict]) -> List[str]:
    """Reasons the list cannot be written as it stands (empty = fine).

    Save used to drop an entry with no id or map without a word; refusing and
    saying which one is the only way the user finds out.
    """
    out: List[str] = []
    seen: Dict[str, int] = {}
    for n, loc in enumerate(locations, start=1):
        lid = str(loc.get("id", "") or "").strip()
        if not lid:
            out.append(f"Entry {n} has no ID.")
        elif lid in seen:
            out.append(f"{lid} is used by entries {seen[lid]} and {n}.")
        else:
            seen[lid] = n
        if not str(loc.get("map", "") or "").strip():
            out.append(f"{lid or f'Entry {n}'} has no map to fly to.")
    return out


def save(root: str, locations: List[Dict]) -> Tuple[bool, str]:
    """Write the heal locations back. Returns (ok, message).

    Every entry keeps every key it had, in its original order, and the
    entries keep their order. Top-level keys other than ``heal_locations``
    are kept too. Nothing is written when an entry is incomplete.
    """
    blocking = problems_blocking_save(locations)
    if blocking:
        return False, ("Nothing was saved:\n" + "\n".join(blocking))

    p = json_path(root)
    data: Dict = {}
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
    clean = [normalise_entry(loc) for loc in locations]
    if "heal_locations" in data:
        data["heal_locations"] = clean      # same position among top keys
    else:
        data = {"heal_locations": clean, **data}

    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, p)
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, f"Could not write heal_locations.json: {e}"
    try:
        from core import own_writes
        own_writes.note_written(p)
    except Exception:
        pass
    return True, f"Saved {len(clean)} heal location(s)."


# ── Checks ──────────────────────────────────────────────────────────────────

def validate(root: str, locations: List[Dict],
             valid_maps: set) -> Dict[str, List[str]]:
    """Return ``{loc_id: [problem, ...]}`` for entries that reference a map
    constant the project no longer defines (the exact thing that breaks the
    build after a map rename). *valid_maps* is the set of known MAP_* names.
    """
    problems: Dict[str, List[str]] = {}
    for loc in locations:
        issues = []
        m = str(loc.get("map", "")).strip()
        rm = str(loc.get("respawn_map", "")).strip()
        if m and valid_maps and m not in valid_maps:
            issues.append(f"trigger map {m} does not exist")
        if rm and valid_maps and rm not in valid_maps:
            issues.append(f"respawn map {rm} does not exist")
        if issues:
            problems[str(loc.get("id", "?"))] = issues
    return problems


def missing_required(root: str, locations: List[Dict]) -> Dict[str, List[str]]:
    """``{loc_id: [key, ...]}`` for entries lacking a key this project's
    template prints on every entry (one it does not guard with ``existsIn``).
    The build fails on such an entry. Empty when the template is unreadable.
    """
    required = [k for k, opt in engine_fields(root).items() if not opt]
    out: Dict[str, List[str]] = {}
    for loc in locations:
        miss = [k for k in required if k not in loc]
        if miss:
            out[str(loc.get("id", "?"))] = miss
    return out
