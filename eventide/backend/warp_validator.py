"""
Warp Validator — find and clean invalid warp destinations.

Ported from the standalone WarpValidator.py. All paths relative to root_dir.
"""

import os
import json
from typing import List


class WarpIssue:
    def __init__(self, map_path: str, index: int, dest_map: str):
        self.map_path = map_path
        self.index = index
        self.dest_map = dest_map


class WarpCleanRefused(RuntimeError):
    """Clean Invalid Warps stopped before writing anything."""


def _read_json(path: str):
    # UTF-8 always: the platform default (cp1252 on Windows) failed on some
    # UTF-8 bytes, and a map that failed to read looked like a map that does
    # not exist — so every warp INTO it was "invalid" and got deleted.
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class WarpValidator:
    def __init__(self, root_dir: str):
        self.root_dir = root_dir
        self.maps_dir = os.path.join(root_dir, 'data', 'maps')

    def _scan(self):
        """Read every map.json now: ({path: data}, ids, unreadable paths).

        Always fresh — an id list taken when the project opened goes stale
        the moment a map is added, and then warps into the new map were
        reported (and deleted) as pointing nowhere."""
        maps: dict = {}
        ids: set = set()
        unreadable: List[str] = []
        for root, dirs, files in os.walk(self.maps_dir):
            if 'map.json' not in files:
                continue
            path = os.path.join(root, 'map.json')
            try:
                data = _read_json(path)
            except Exception:
                unreadable.append(path)
                continue
            maps[path] = data
            if isinstance(data, dict) and data.get('id'):
                ids.add(data['id'])
        return maps, ids, unreadable

    def find_invalid_warps(self) -> List[WarpIssue]:
        issues: List[WarpIssue] = []
        maps, valid, _unreadable = self._scan()
        for path, data in maps.items():
            warps = data.get('warp_events') or []
            for i, w in enumerate(warps):
                dest = w.get('dest_map')
                if dest not in valid and dest not in {'MAP_DYNAMIC', 'MAP_UNDEFINED'}:
                    issues.append(WarpIssue(path, i, dest))
        return issues

    def references_to_map(self, target: str) -> List[WarpIssue]:
        issues: List[WarpIssue] = []
        maps, _ids, _unreadable = self._scan()
        for path, data in maps.items():
            warps = data.get('warp_events') or []
            for i, w in enumerate(warps):
                if w.get('dest_map') == target:
                    issues.append(WarpIssue(path, i, target))
        return issues

    def clean_invalid_warps(self) -> tuple[int, list[str]]:
        """Remove warp events whose destination map does not exist.

        Returns (removed_count, affected_map_folders). Raises
        ``WarpCleanRefused`` (nothing written) when it cannot be sure:

        * a map.json could not be read — its map might be the destination;
        * a warp has no destination at all — there is nothing to check;
        * another warp ARRIVES at a warp that would be removed.

        Removing a warp renumbers the ones after it in the same map, so every
        other warp arriving at one of those is repointed to keep landing on
        the same spot.
        """
        maps, valid, unreadable = self._scan()
        if unreadable:
            raise WarpCleanRefused(
                "Clean Invalid Warps stopped before changing anything: these "
                "map.json files could not be read, and a warp that looks "
                "invalid may lead into one of them:\n\n"
                + "\n".join("  • " + os.path.relpath(p, self.root_dir)
                            for p in unreadable[:20])
                + "\n\nFix those files and run it again.")

        ok = {'MAP_DYNAMIC', 'MAP_UNDEFINED'}
        doomed: dict[str, list[int]] = {}
        no_dest: List[str] = []
        for path, data in maps.items():
            for i, w in enumerate(data.get('warp_events') or []):
                dest = w.get('dest_map') if isinstance(w, dict) else None
                if not isinstance(dest, str) or not dest:
                    no_dest.append(
                        f"{os.path.relpath(path, self.root_dir)} warp #{i}")
                elif dest not in valid and dest not in ok:
                    doomed.setdefault(path, []).append(i)
        if no_dest:
            raise WarpCleanRefused(
                "Clean Invalid Warps stopped before changing anything: these "
                "warps have no destination map set, so there is nothing to "
                "check them against:\n\n"
                + "\n".join(f"  • {n}" for n in no_dest[:20])
                + "\n\nSet or remove them by hand and run it again.")
        if not doomed:
            return 0, []

        # Map id of each file losing warps, and which indices it loses.
        lost_by_id = {maps[p].get('id'): sorted(ix) for p, ix in doomed.items()
                      if maps[p].get('id')}

        def _as_int(v):
            try:
                return int(str(v), 0)
            except (TypeError, ValueError):
                return None

        arrivals: List[str] = []
        renumber: list = []     # (warp dict, new id) for arrivals to shift
        for path, data in maps.items():
            for i, w in enumerate(data.get('warp_events') or []):
                lost = lost_by_id.get(w.get('dest_map'))
                if not lost:
                    continue
                if i in doomed.get(path, ()):
                    continue        # being removed itself
                n = _as_int(w.get('dest_warp_id'))
                if n is None:
                    continue
                if n in lost:
                    arrivals.append(
                        f"{os.path.relpath(path, self.root_dir)} warp #{i} "
                        f"arrives at {w.get('dest_map')} warp #{n}")
                    continue
                shift = sum(1 for x in lost if x < n)
                if shift:
                    renumber.append((w, n - shift))
        if arrivals:
            raise WarpCleanRefused(
                "Clean Invalid Warps stopped before changing anything: other "
                "warps arrive at warps it would remove, and would then lead "
                "nowhere:\n\n"
                + "\n".join(f"  • {a}" for a in arrivals[:20])
                + "\n\nFix those warps by hand and run it again.")

        for w, new_id in renumber:
            old = w.get('dest_warp_id')
            w['dest_warp_id'] = str(new_id) if isinstance(old, str) else new_id

        changed = set(doomed) | {
            p for p, d in maps.items()
            if any(w is r for r, _ in renumber
                   for w in (d.get('warp_events') or []))}
        removed = 0
        affected_folders: list[str] = []
        for path in sorted(changed):
            data = maps[path]
            warps = data.get('warp_events') or []
            for idx in sorted(doomed.get(path, ()), reverse=True):
                del warps[idx]
                removed += 1
            if path in doomed:
                data['warp_events'] = warps
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.write('\n')
            affected_folders.append(os.path.basename(os.path.dirname(path)))

        return removed, affected_folders
