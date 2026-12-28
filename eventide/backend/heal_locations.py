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
every entry exactly as it found it, in its original position, and changes
nothing it is handed.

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
_TAG_RE = re.compile(r"\{%-?\s*(if|elif|else|endif)\b(.*?)-?%\}", re.S)
# Guard set for an {% else %} branch of an existsIn test: it runs when the key
# is ABSENT, so nothing printed there is ever "needed" by an entry.
_NEVER = "\0else"


def _read_template(root: str) -> str | None:
    try:
        with open(template_path(root), encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _usages(text: str) -> Dict[str, List[frozenset]]:
    """``{key: [guards, ...]}``: every place the template prints
    ``heal_location.key``, with the keys whose ``existsIn`` tests enclose that
    place. An empty set means the key is printed for every entry. A key
    printed inside ``{% if existsIn(heal_location, "a") %}`` is needed only by
    entries that have ``a`` — so ``respawn_y`` printed inside a ``respawn_x``
    test is needed only when ``respawn_x`` is set, not on every entry.
    """
    events = [(m.start(), m.end(), "tag", m) for m in _TAG_RE.finditer(text)]
    events += [(m.start(), m.end(), "field", m)
               for m in _FIELD_RE.finditer(text)]
    events.sort(key=lambda e: (e[0], 0 if e[2] == "tag" else 1))
    stack: List[frozenset] = []
    tag_spans: List[tuple] = []        # (start, end, guards of that if tag)
    out: Dict[str, List[frozenset]] = {}
    for start, end, kind, m in events:
        if kind == "tag":
            word, cond = m.group(1), m.group(2)
            if word == "if":
                g = frozenset(_EXISTS_RE.findall(cond))
                stack.append(g)
                tag_spans.append((start, end, g))
            elif word in ("elif", "else"):
                if stack:
                    stack[-1] = (frozenset({_NEVER}) if stack[-1]
                                 else frozenset(_EXISTS_RE.findall(cond)))
            elif word == "endif" and stack:
                stack.pop()
            continue
        guards = frozenset().union(*stack) if stack else frozenset()
        # A field inside the if tag itself (existsIn(x) and x != "") is
        # guarded by that tag's own tests.
        for s0, e0, g in tag_spans:
            if s0 <= start < e0:
                guards = guards | g
        out.setdefault(m.group(1), []).append(guards)
    for key in _EXISTS_RE.findall(text):
        out.setdefault(key, [])
    return out


def engine_fields(root: str) -> Dict[str, bool]:
    """Every per-entry key the project's generator template reads.

    Returns ``{key: optional}`` in the order the template first uses them;
    *optional* is False only when the template prints the key for EVERY entry
    (outside any ``existsIn`` test). A key printed only inside an
    ``existsIn(heal_location, "...")`` test — its own or another key's — may be
    left out. Empty when the template cannot be read — the caller then
    behaves exactly like a stock project.
    """
    text = _read_template(root)
    if text is None:
        return {}
    return {k: not any(len(g) == 0 for g in gs)
            for k, gs in _usages(text).items()}


# ── One spot for both: respawning on the landing tile ───────────────────────
#
# When a place's respawn map IS its own map, an entry that names no respawn
# tile can reappear on the place's own x / y. Map editors show and move only
# that x / y, so a second copy of it goes stale the moment it is dragged.

_SAME_MAP = "heal_location.map == heal_location.respawn_map"
_FOLLOW_TAG = "{% else if " + _SAME_MAP + " %}"
_TILE_BLOCK_RE = re.compile(
    r"""(\{%-?\s*if\s+existsIn\s*\(\s*heal_location\s*,\s*["']respawn_[xy]["']"""
    r"""\s*\)\s*-?%\})((?:(?!\{%).)*)(?=\{%-?\s*else\s*-?%\})""")


def uses_one_spot(loc: Dict) -> bool:
    """True when *loc* respawns on its own map and names no respawn tile."""
    rmap = str(loc.get("respawn_map", "") or "").strip()
    return (bool(rmap) and rmap == str(loc.get("map", "") or "").strip()
            and not any(k in loc for k in EXTENDED_INT_FIELDS))


def template_uses_one_spot(root: str) -> bool:
    """True when the project's template already sends such an entry to its
    own x / y."""
    return _SAME_MAP in (_read_template(root) or "")


def _one_spot_template(text: str) -> str | None:
    """*text* with the one-spot branch added wherever it prints the respawn
    tile, or None when the template prints that tile in a way not
    understood (nothing is guessed)."""
    def add(m):
        body = re.sub(r"heal_location\.respawn_([xy])\b",
                      r"heal_location.\1", m.group(2))
        return m.group(0) + _FOLLOW_TAG + body
    covered = "".join(m.group(2) for m in _TILE_BLOCK_RE.finditer(text))
    for key in EXTENDED_INT_FIELDS:
        printed = text.count("heal_location." + key)
        if not printed or covered.count("heal_location." + key) != printed:
            return None
    return _TILE_BLOCK_RE.sub(add, text)


def can_use_one_spot(root: str) -> bool:
    """True when the template has the one-spot branch or can be given it."""
    text = _read_template(root)
    return text is not None and (
        _SAME_MAP in text or _one_spot_template(text) is not None)


def enable_one_spot(root: str) -> Tuple[bool, str]:
    """Teach the project's template the one-spot branch. Only that branch is
    added; every other byte stays. Returns (ok, message)."""
    if template_uses_one_spot(root):
        return True, ""
    p = template_path(root)
    try:
        with open(p, encoding="utf-8", newline="") as f:
            new = _one_spot_template(f.read())
    except (OSError, UnicodeDecodeError) as e:
        return False, f"Could not read heal_locations.json.txt: {e}"
    if new is None:
        return False, ("This project's heal_locations.json.txt sets the "
                       "respawn tile in a way PorySuite does not know.")
    return _write_text(p, new)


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
    # Each entry is written exactly as given: same keys, same order, same
    # values. Turning what the user typed into a value (a number, "0" for
    # nobody, leaving a key out for "engine default") is the editor's job,
    # done only for the fields the user changed; Save never tidies, so a
    # save with no edits changes no bytes.
    clean = [dict(loc) for loc in locations]
    if "heal_locations" in data:
        data["heal_locations"] = clean      # same position among top keys
    else:
        data = {"heal_locations": clean, **data}

    ok, msg = _write_text(
        p, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return ok, msg or f"Saved {len(clean)} heal location(s)."


def _write_text(p: str, text: str) -> Tuple[bool, str]:
    """Replace file *p* whole, or leave it untouched and say why."""
    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, p)
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, f"Could not write {os.path.basename(p)}: {e}"
    try:
        from core import own_writes
        own_writes.note_written(p)
    except Exception:
        pass
    return True, ""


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
    template would print for them: a key printed for every entry, or one
    printed inside another key's ``existsIn`` test when the entry has that
    other key (``respawn_y`` when ``respawn_x`` is set). The build fails on
    such an entry. Empty when the template is unreadable.
    """
    text = _read_template(root)
    if text is None:
        return {}
    usages = _usages(text)
    out: Dict[str, List[str]] = {}
    for loc in locations:
        have = set(loc)
        miss = [k for k, gs in usages.items()
                if k not in have
                and any(k not in g and g <= have for g in gs)]
        if miss:
            out[str(loc.get("id", "?"))] = miss
    return out
