"""
Map Renamer — manages map groups, renaming, moving, deleting maps.

Ported from the standalone MapRenamer.py. All paths are relative to root_dir.
"""

import os
import json
import re
import subprocess
from typing import List, Tuple, Callable, Optional

from eventide.backend.file_utils import is_text_file, replace_repo_wide


class UnsafeMapOperationError(RuntimeError):
    """A map rename or delete was refused because it would alter content
    belonging to OTHER maps.

    C1 containment, added 2026-10-31 (finding item 0). Both operations used
    to end in `replace_repo_wide` with PLAIN SUBSTRING pairs, so a map whose
    name occurs inside another map's name rewrote that one too. Rename now
    rewrites only real references (`_map_reference_rewriter`), but another
    map named `<Name>_...` still shares its label prefix, so the check stays.

    Delete was the worse of the two: it passed ``(map_folder, '')`` — an EMPTY
    replacement — which `replace_repo_wide`'s own docstring forbids in as many
    words ("never pass an empty `new` here at all"). Measured: deleting a map
    called ``Route1`` turned ``data/maps/Route10/map.bin`` into
    ``data/maps/0/map.bin``, ``Route11_Text`` into ``1_Text`` and
    ``EventScript_Route1_Sign`` into ``EventScript__Sign`` — every one of them
    in a file belonging to a different map.

    This is CONTAINMENT, not the repair. Some legitimate operations are now
    refused rather than performed unsafely; the safe implementation is C2.
    """

    def __init__(self, operation: str, subject: str, reasons):
        self.operation = operation
        self.subject = subject
        self.reasons = list(reasons)
        super().__init__(self.plain_english())

    def plain_english(self) -> str:
        body = "\n".join(f"  • {r}" for r in self.reasons[:10])
        more = ("\n  • …and %d more" % (len(self.reasons) - 10)
                if len(self.reasons) > 10 else "")
        return ("The %s of '%s' was stopped before anything was changed:\n"
                "%s%s\n\n"
                "Nothing has been changed. Resolve the items above — rename "
                "the conflicting map, or update the files that still refer to "
                "this one — and try again."
                % (self.operation, self.subject, body, more))


# Dialogue lines. A map rename never rewrites a word inside them.
_DIALOGUE_LINE_RE = re.compile(r'^\s*\.(?:string|ascii|braille)\b')
# The header mapjson writes at the top of every file it generates.
_GENERATED_MARK = 'DO NOT MODIFY THIS FILE! It is auto-generated'
_ID_CHARS = r'A-Za-z0-9_'


def _map_reference_rewriter(old_folder: str, new_folder: str, old_id: str,
                            new_id: str, own_labels):
    """A line rewriter for a map rename, or None when nothing changes.

    It changes ONLY real references to the map, each as a whole identifier or
    path segment, all in ONE pass so a replacement is never matched again:

    * the MAP_ constant (``MAP_FOREST`` but not ``MAP_FOREST_EAST``);
    * the folder in a path (``maps/Forest/``, ``layouts/Forest/``);
    * the map's own labels — the ``<Name>_...`` identifiers its own files
      define or use (*own_labels*), wherever they are referenced;
    * in map / layout JSON, a string that is exactly the folder name;
    * in a file mapjson generated, the bare folder name (it is rebuilt from
      the map data anyway).

    Called as ``rewrite(line, in_map_data, generated)``.
    """
    alts = []
    if old_id and new_id and old_id != new_id:
        alts.append(('id', r'(?<![%s])%s(?![%s])'
                     % (_ID_CHARS, re.escape(old_id), _ID_CHARS)))
    if old_folder and new_folder and old_folder != new_folder:
        f = re.escape(old_folder)
        alts.append(('path', r'(?:(?<=maps/)|(?<=maps\\)|(?<=layouts/)'
                     r'|(?<=layouts\\))%s(?![%s])' % (f, _ID_CHARS)))
        labels = sorted((l for l in own_labels
                         if l.startswith(old_folder + '_')),
                        key=len, reverse=True)
        if labels:
            alts.append(('label', r'(?<![%s])(?:%s)(?![%s])'
                         % (_ID_CHARS, '|'.join(map(re.escape, labels)),
                            _ID_CHARS)))
        alts.append(('json', r'(?<=")%s(?=")' % f))
        alts.append(('bare', r'(?<![%s])%s(?![%s])'
                     % (_ID_CHARS, f, _ID_CHARS)))
    if not alts:
        return None
    rx = re.compile('|'.join('(?P<%s>%s)' % a for a in alts))

    def rewrite(line: str, in_map_data: bool, generated: bool) -> str:
        def repl(m):
            kind = m.lastgroup
            if kind == 'id':
                return new_id
            if kind in ('path', 'label'):
                return new_folder + m.group(0)[len(old_folder):]
            if kind == 'json' and in_map_data:
                return new_folder
            if kind == 'bare' and generated:
                return new_folder
            return m.group(0)
        return rx.sub(repl, line)
    return rewrite


def _folder_to_map_id(folder: str) -> str:
    """Convert a map FOLDER name to its MAP_ constant the way mapjson does:
    insert an underscore at every CamelCase boundary, then upper-case.

    ``PalletTown_PlayersHouse_1F`` -> ``MAP_PALLET_TOWN_PLAYERS_HOUSE_1F``.
    NOTE the plain ``MAP_{folder.upper()}`` form is WRONG for multi-word
    folders — it drops the boundary underscores (``MAP_PALLETTOWN_PLAYERSHOUSE_1F``),
    a constant that exists nowhere, so a rename using it never replaces the real
    constant and silently breaks heal_locations.json / warps after the rename.
    """
    snake = re.sub(r'(?<=[a-z])(?=[A-Z])', '_', folder)
    return 'MAP_' + snake.upper()


class MapRenamer:
    def __init__(self, root_dir: str):
        self.root_dir = root_dir
        self.map_groups_json = os.path.join(root_dir, 'data', 'maps', 'map_groups.json')
        self.maps_dir = os.path.join(root_dir, 'data', 'maps')
        self.layouts_dir = os.path.join(root_dir, 'data', 'layouts')
        self.groups = self.load_map_groups()
        # Warnings from the most recent rename_map() about heal locations that
        # still point at a now-missing map (empty when all is well).
        self.last_stale_heal_locations: List[str] = []
        # "file:line" of mentions of the old folder name the most recent
        # rename_map() left alone because they are not a reference to the map
        # (a tileset or other name, a comment). Dialogue is never listed.
        self.last_rename_leftovers: List[str] = []
        # "file:line" of dialogue lines mentioning the old name (never
        # rewritten), from the most recent rename_map().
        self.last_rename_dialogue: List[str] = []
        # Files that still mention the most recently deleted map's folder
        # name. These used to be "handled" by deleting that text from every
        # file in the project, which corrupted neighbouring maps; they are now
        # reported so the user can resolve them deliberately.
        self.last_delete_leftovers: List[str] = []
        # Groups the most recent delete_map() / clean_orphaned_map_data()
        # left empty. They are kept (removing one renumbers every later
        # group); Delete Group removes one deliberately.
        self.last_emptied_groups: List[str] = []

    def load_map_groups(self) -> dict:
        if not os.path.exists(self.map_groups_json):
            raise FileNotFoundError(self.map_groups_json)
        try:
            with open(self.map_groups_json, encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError as e:
            if getattr(self, "groups", None):
                try:
                    self.save_map_groups()
                    with open(self.map_groups_json, encoding='utf-8') as chk:
                        return json.load(chk)
                except Exception as e2:
                    raise RuntimeError(f"Invalid map_groups.json: {e2}") from e
            raise RuntimeError(f"Invalid map_groups.json: {e}") from e

    def save_map_groups(self):
        # Atomic write via temp + os.replace — wrapped in try so a failure
        # at ANY point (write, validation, replace) cleans up the .tmp file
        # rather than leaving it polluting the user's project tree.
        tmp = self.map_groups_json + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(self.groups, f, indent=2, ensure_ascii=False)
                f.write('\n')
            try:
                with open(tmp, encoding='utf-8') as chk:
                    json.load(chk)
            except Exception as e:
                raise RuntimeError(f'Failed to write valid JSON: {e}') from e
            os.replace(tmp, self.map_groups_json)
        except Exception:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise

    def create_group(self, group_name: str):
        if group_name in self.groups:
            raise ValueError(f"Group {group_name} already exists")
        self.groups['group_order'].append(group_name)
        self.groups[group_name] = []
        self.save_map_groups()

    def delete_group(self, group_name: str):
        if group_name not in self.groups:
            raise KeyError(group_name)
        if self.groups[group_name]:
            raise ValueError(f"Group {group_name} is not empty")
        self.groups['group_order'].remove(group_name)
        del self.groups[group_name]
        self.save_map_groups()

    def rename_group(self, old: str, new: str):
        if old == new:
            return
        order = self.groups['group_order']
        for i, g in enumerate(order):
            if g == old:
                order[i] = new
                break
        self.groups[new] = self.groups.pop(old)
        self.save_map_groups()

    def rename_map(self, group: str, map_folder: str, *, new_group: str = None,
                   new_folder: str = None, new_id: str = None,
                   callback: Optional[Callable[[str], None]] = None):
        new_group = new_group or group
        new_folder = new_folder or map_folder
        # OLD constant: read the actual `id` from the current map.json (the only
        # 100%-accurate source). Only if that's missing do we derive it from the
        # folder name — using the CamelCase-aware helper, NOT MAP_{folder.upper()}
        # which drops the boundary underscores and leaves the real constant
        # un-replaced (that's what silently breaks heal_locations.json).
        old_id = self._read_map_id(map_folder) or _folder_to_map_id(map_folder)
        new_id = new_id or _folder_to_map_id(new_folder)
        # map.json 'name' is always kept in sync with the folder name.
        # External tools (Porymap, mapjson) rely on this convention.

        # C1: check BEFORE the first write. Everything below this point
        # renames folders and rewrites files; refusing afterwards would leave
        # the project half-renamed.
        if map_folder != new_folder or old_id != new_id:
            conflicts = self.map_operation_conflicts(map_folder, old_id)
            if conflicts:
                raise UnsafeMapOperationError("rename", map_folder, conflicts)

        if map_folder != new_folder:
            old_path = os.path.join(self.maps_dir, map_folder)
            new_path = os.path.join(self.maps_dir, new_folder)
            if os.path.exists(new_path):
                raise FileExistsError(new_path)
            os.rename(old_path, new_path)

            old_layout = os.path.join(self.layouts_dir, map_folder)
            new_layout = os.path.join(self.layouts_dir, new_folder)
            if os.path.exists(old_layout):
                if os.path.exists(new_layout):
                    raise FileExistsError(new_layout)
                os.rename(old_layout, new_layout)

        self.update_map_json(new_folder, new_folder, new_id)

        if group != new_group:
            self.groups[group].remove(map_folder)
            if new_group not in self.groups:
                self.groups['group_order'].append(new_group)
                self.groups[new_group] = []
            self.groups[new_group].append(new_folder)
        else:
            self._rename_map_in_groups(new_group, map_folder, new_folder)
        self.save_map_groups()

        # Only REAL references to the map are rewritten, in one pass per line
        # (see _map_reference_rewriter): its MAP_ constant, its folder in
        # paths, its own `<Name>_...` labels, and exact JSON name strings in
        # the map / layout data. This used to be a plain substring replace of
        # the folder name across the whole project, which rewrote the word
        # in every map's dialogue (`.string` lines), tileset names such as
        # `METATILE_ID(<Name>, ...)`, and — because the `maps/<Name>` pair ran
        # after the bare pair — doubled the path when the new name began with
        # the old one (Meadow -> MeadowEast gave `data/maps/MeadowEastEast`).
        # Moving the map to
        # another group needs no text replacement at all: map_groups.json is
        # written above and the group headers are regenerated below (a
        # replace of the old group's name renamed the group it LEFT).
        report = self._rewrite_map_references(
            map_folder, new_folder, old_id, new_id, callback,
            own_folder=new_folder)
        leftovers = report['leftovers']
        self.last_rename_leftovers = leftovers
        self.last_rename_dialogue = report['dialogue']
        if leftovers and callback:
            callback(
                f"Left {len(leftovers)} mention(s) of '{map_folder}' "
                f"unchanged — they are not a recognised reference to the map "
                f"(dialogue, comments, tileset or other names). Check them if "
                f"they were meant to follow the rename: "
                + "; ".join(leftovers[:10]))
        self._generate_headers()

        # heal_locations.json references maps by MAP_ constant. The rewrite
        # above already swapped old_id -> new_id inside it, but flag anything
        # that STILL points at a map the project no longer defines so the caller
        # can warn the user instead of letting the build fail later.
        self.last_stale_heal_locations = self._stale_heal_locations()

    def preview_rename(self, map_folder: str, new_folder: str) -> dict:
        """What rename_map(map_folder -> new_folder) would do, WITHOUT
        writing anything: ``{'changed', 'leftovers', 'dialogue'}``, each a
        list of "file:line" (paths spelled as they will be after the rename).

        * changed   — lines whose map references would be rewritten;
        * leftovers — other mentions of the old name that would be left alone
                      (not a reference to the map: a tileset name, a comment);
        * dialogue  — dialogue lines mentioning the name (never rewritten).

        Raises UnsafeMapOperationError / FileExistsError exactly where the
        real rename would refuse, so a preview never promises a rename that
        cannot happen.
        """
        old_id = self._read_map_id(map_folder) or _folder_to_map_id(map_folder)
        new_id = _folder_to_map_id(new_folder)
        if map_folder != new_folder or old_id != new_id:
            conflicts = self.map_operation_conflicts(map_folder, old_id)
            if conflicts:
                raise UnsafeMapOperationError("rename", map_folder, conflicts)
        if map_folder != new_folder:
            for base in (self.maps_dir, self.layouts_dir):
                if (os.path.exists(os.path.join(base, map_folder))
                        and os.path.exists(os.path.join(base, new_folder))):
                    raise FileExistsError(os.path.join(base, new_folder))
        return self._rewrite_map_references(
            map_folder, new_folder, old_id, new_id, None,
            own_folder=map_folder, dry_run=True)

    def _rewrite_map_references(self, old_folder: str, new_folder: str,
                                old_id: str, new_id: str,
                                callback: Optional[Callable[[str], None]] = None,
                                *, own_folder: str, dry_run: bool = False
                                ) -> dict:
        """Rewrite every real reference to a renamed map, project-wide.

        Returns ``{'changed', 'leftovers', 'dialogue'}`` as described in
        `preview_rename`. *own_folder* is where the map's own files are now
        (the new folder during a rename, the old one for a preview); with
        *dry_run* nothing is written.

        A file is read and written with its own line endings and any bytes
        that are not UTF-8 kept exactly; a file with nothing to change is not
        written.
        """
        report: dict = {'changed': [], 'leftovers': [], 'dialogue': []}
        sub = _map_reference_rewriter(
            old_folder, new_folder, old_id, new_id,
            self._own_labels(old_folder, own_folder))
        if sub is None:
            return report

        def where(path: str, n: int) -> str:
            rel = os.path.relpath(path, self.root_dir).replace(os.sep, '/')
            for base in ('data/maps/', 'data/layouts/'):
                if rel.startswith(base + old_folder + '/'):
                    rel = base + new_folder + rel[len(base + old_folder):]
            return '%s:%d' % (rel, n)
        # A mention left after the rewrite: the bare name, or a `<Name>_...`
        # identifier the map's own files never use.
        mention = (re.compile(r'(?<![A-Za-z0-9_])' + re.escape(old_folder)
                              + r'(?![A-Za-z0-9])')
                   if old_folder and old_folder != new_folder else None)
        map_data_dirs = tuple(os.path.normcase(os.path.join(d, ''))
                              for d in (self.maps_dir, self.layouts_dir))
        for root, dirs, files in os.walk(self.root_dir):
            if '.git' in dirs:
                dirs.remove('.git')
            for name in files:
                path = os.path.join(root, name)
                if not is_text_file(path):
                    continue
                in_map_data = (name.endswith('.json') and
                               os.path.normcase(path).startswith(map_data_dirs))
                try:
                    with open(path, 'r', encoding='utf-8',
                              errors='surrogateescape', newline='') as f:
                        text = f.read()
                except OSError:
                    continue
                generated = _GENERATED_MARK in text[:400]
                lines = text.split('\n')
                out = []
                for n, line in enumerate(lines, 1):
                    if _DIALOGUE_LINE_RE.match(line):
                        # dialogue is never a reference
                        if mention is not None and mention.search(line):
                            report['dialogue'].append(where(path, n))
                        out.append(line)
                        continue
                    new_line = sub(line, in_map_data, generated)
                    if new_line != line:
                        report['changed'].append(where(path, n))
                    if mention is not None and mention.search(new_line):
                        report['leftovers'].append(where(path, n))
                    out.append(new_line)
                new_text = '\n'.join(out)
                if new_text != text and not dry_run:
                    with open(path, 'w', encoding='utf-8',
                              errors='surrogateescape', newline='') as f:
                        f.write(new_text)
                    if callback:
                        callback(path)
        return report

    def _own_labels(self, old_folder: str, own_folder: str) -> set:
        """The `<old>_...` identifiers that belong to the map being renamed:
        the ones its own files (now in *own_folder*) define or use,
        and its layout's names in layouts.json. Only these follow a rename —
        an identifier elsewhere that merely starts with the map's name is not
        the map's."""
        rx = re.compile(r'(?<![A-Za-z0-9_])%s_[A-Za-z0-9_]+'
                        % re.escape(old_folder))
        paths = [os.path.join(self.layouts_dir, 'layouts.json')]
        own_dir = os.path.join(self.maps_dir, own_folder)
        if os.path.isdir(own_dir):
            paths += [os.path.join(own_dir, n) for n in os.listdir(own_dir)]
        found: set = set()
        for p in paths:
            if not os.path.isfile(p) or not is_text_file(p):
                continue
            try:
                with open(p, encoding='utf-8', errors='surrogateescape') as f:
                    text = f.read()
            except OSError:
                continue
            if os.path.basename(p) == 'layouts.json':
                # Only the layout entries stored in this map's layout folder.
                try:
                    entries = json.loads(text).get('layouts') or []
                except (ValueError, AttributeError):
                    entries = []
                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    paths_in = ' '.join(str(v) for v in e.values())
                    if re.search(r'layouts[/\\]%s(?![A-Za-z0-9_])'
                                 % re.escape(old_folder), paths_in):
                        found.update(rx.findall(str(e.get('name', ''))))
                continue
            found.update(rx.findall(text))
        return found

    # ── C1: map-operation containment ────────────────────────────────────

    def live_map_folders(self) -> List[str]:
        """Every map folder the project currently defines."""
        out = []
        for group, maps in (self.groups or {}).items():
            if group == 'group_order' or not isinstance(maps, list):
                continue
            out.extend(m for m in maps if isinstance(m, str))
        try:
            if os.path.isdir(self.maps_dir):
                out.extend(n for n in os.listdir(self.maps_dir)
                           if os.path.isdir(os.path.join(self.maps_dir, n)))
        except OSError:
            pass
        return sorted(set(out))

    def map_operation_conflicts(self, map_folder: str,
                                old_id: Optional[str] = None) -> List[str]:
        """Reasons an operation on *map_folder* would hit other maps.

        The criterion is the operation's OWN rule — a plain substring replace
        repo-wide — so a conflict is another LIVE map whose folder name or
        MAP_ constant contains ours. Sharing a prefix is not in itself a
        conflict; being contained is.
        """
        reasons: List[str] = []
        others = [m for m in self.live_map_folders() if m != map_folder]
        if map_folder:
            for other in others:
                if map_folder in other:
                    reasons.append(
                        "the map '%s' contains '%s' in its name, so the "
                        "replacement would rewrite it too" % (other, map_folder))
        if old_id:
            for other in others:
                other_id = self._read_map_id(other) or _folder_to_map_id(other)
                if other_id and other_id != old_id and old_id in other_id:
                    reasons.append(
                        "the constant %s belongs to the map '%s' and contains "
                        "%s" % (other_id, other, old_id))
        return reasons

    def _read_map_id(self, map_folder: str) -> Optional[str]:
        """Return the MAP_ constant recorded in a map's map.json, or None."""
        p = os.path.join(self.maps_dir, map_folder, 'map.json')
        try:
            with open(p, encoding='utf-8') as f:
                mid = json.load(f).get('id')
            return mid or None
        except Exception:
            return None

    def _stale_heal_locations(self) -> List[str]:
        """Return human-readable warnings for heal locations that reference a
        map constant the project no longer defines (post-rename safety net)."""
        try:
            from eventide.backend import heal_locations as hl
            from eventide.backend.constants_manager import ConstantsManager
        except Exception:
            return []
        try:
            # Read the FRESH constants from the header we just regenerated,
            # not the class attribute cached when the project was opened.
            valid = set(ConstantsManager._from_header(
                self.root_dir, 'include/constants/map_groups.h', 'MAP_') or [])
        except Exception:
            valid = set()
        if not valid:
            return []
        warnings: List[str] = []
        for lid, issues in hl.validate(
                self.root_dir, hl.load(self.root_dir), valid).items():
            warnings.append(f"{lid}: {'; '.join(issues)}")
        return warnings

    def move_map(self, group: str, map_folder: str, new_group: str):
        if group == new_group:
            return
        if map_folder not in self.groups.get(group, []):
            raise ValueError(f"Map {map_folder} not in group {group}")
        self.groups[group].remove(map_folder)
        if new_group not in self.groups:
            self.groups['group_order'].append(new_group)
            self.groups[new_group] = []
        self.groups[new_group].append(map_folder)
        self.save_map_groups()

        new_section = self._guess_section_for_group(new_group)
        if new_section:
            self._update_map_section(map_folder, new_section)

    def delete_map(self, group: str, map_folder: str,
                   callback: Optional[Callable[[str], None]] = None):
        map_path = os.path.join(self.maps_dir, map_folder)
        map_json = os.path.join(map_path, 'map.json')
        map_id = None
        if os.path.exists(map_json):
            with open(map_json, encoding='utf-8') as f:
                data = json.load(f)
                map_id = data.get('id')

        # ── C1 containment ───────────────────────────────────────────────
        # Check BEFORE anything is removed. This used to delete the map
        # folder first and only then run the replacements, so a problem
        # discovered later could not undo the deletion.
        conflicts = self.map_operation_conflicts(map_folder, map_id)
        if conflicts:
            raise UnsafeMapOperationError("deletion", map_folder, conflicts)

        # FAIL CLOSED on references this deletion cannot resolve.
        #
        # An earlier version of this repair deleted the map and then REPORTED
        # the references it had left behind. That is the same shape as finding
        # 0j: a surviving reference to something that no longer exists stops
        # the project linking, and by then the map is already gone. A map may
        # only be deleted when every surviving reference can be safely updated
        # or is provably harmless, so anything left over refuses the operation
        # BEFORE the folder is touched.
        unresolved = self._unresolved_references(map_folder, map_id)
        if unresolved:
            raise UnsafeMapOperationError(
                "deletion", map_folder,
                ["%s still refers to '%s', and this deletion cannot safely "
                 "update it" % (p, map_folder) for p in unresolved[:10]])

        self._delete_map_folder(map_folder)
        if map_folder in self.groups.get(group, []):
            # A group left empty is KEPT. Removing it renumbered every later
            # group, so every MAP_ constant after it changed value (saved
            # games and warps by number point elsewhere). An empty group
            # builds fine; Delete Group removes it when that is wanted.
            self.groups[group].remove(map_folder)
        self.last_emptied_groups = ([group] if group in self.groups
                                    and not self.groups[group] else [])
        self.save_map_groups()

        # The MAP_ constant is repointed as a WHOLE IDENTIFIER. Without that,
        # deleting MAP_ROUTE1 also rewrote the middle of MAP_ROUTE10.
        repls: List[Tuple[str, str]] = []
        if map_id:
            repls.append((map_id, 'MAP_UNDEFINED'))
            replace_repo_wide(self.root_dir, repls, callback, whole_word=True)

        # The blanket `(map_folder, '')` replacement that used to run here has
        # been REMOVED, not made safe. `replace_repo_wide`'s own docstring
        # forbids it outright — "never pass an empty `new` here at all" —
        # because it deletes that text from every file in the project.
        # Measured on a throwaway copy, deleting a map called `Route1` turned
        # `data/maps/Route10/map.bin` into `data/maps/0/map.bin`,
        # `Route11_Text` into `1_Text` and `EventScript_Route1_Sign` into
        # `EventScript__Sign` — all in OTHER maps' files.
        #
        # Nothing safe can be substituted here without knowing which textual
        # occurrences belong to this map, which is the C2 work. So the
        # deletion does what it can prove is correct, and REPORTS the
        # references it has deliberately left alone rather than guessing.
        # Always empty on a successful delete: anything unresolved refused the
        # operation above. Kept so a caller can state that plainly.
        self.last_delete_leftovers = []
        self._generate_headers()

    def _unresolved_references(self, map_folder: str,
                               map_id: Optional[str]) -> List[str]:
        """Files referring to this map that the deletion cannot fix.

        Excluded, because the operation genuinely handles them:
          * anything inside the map's own folder — it is being removed;
          * `map_groups.json` — the entry is removed from it;
          * occurrences of the MAP_ constant — repointed to MAP_UNDEFINED.

        What remains is a reference to a map that is about to stop existing,
        which is why it refuses rather than reports.
        """
        hits: List[str] = []
        if not map_folder:
            return hits
        own_dir = os.path.normcase(os.path.join(self.maps_dir, map_folder))
        groups_json = os.path.normcase(self.map_groups_json)
        for root, dirs, files in os.walk(self.root_dir):
            if '.git' in dirs:
                dirs.remove('.git')
            if os.path.normcase(root).startswith(own_dir):
                dirs[:] = []
                continue
            for name in files:
                path = os.path.join(root, name)
                if os.path.normcase(path) == groups_json:
                    continue
                try:
                    with open(path, 'r', encoding='utf-8',
                              errors='surrogateescape') as f:
                        text = f.read()
                except (OSError, UnicodeDecodeError):
                    continue
                if map_folder not in text:
                    continue
                # Occurrences that are only part of the MAP_ constant are
                # handled by the MAP_UNDEFINED repointing above.
                if map_id:
                    text = text.replace(map_id, '')
                    if map_folder not in text:
                        continue
                hits.append(os.path.relpath(path, self.root_dir))
                if len(hits) >= 200:
                    return hits
        return hits

    def clean_orphaned_map_data(
        self,
        ensure_headers: bool = False,
        callback: Optional[Callable[[str], None]] = None,
    ) -> int:
        """Drop map_groups.json entries whose map FOLDER no longer exists.

        Only a missing folder makes a map an orphan. A folder whose map.json
        cannot be read (a hand-edit typo, an encoding problem) is a map with a
        broken file, not a dead map: the whole operation is refused before
        anything changes and the files are named, so the user can fix them.
        This used to delete such a map's folder AND its layout folder, and
        blank the map's name out of every file in the project.

        Nothing is deleted from disk. An orphan's MAP_ constant is repointed
        to MAP_UNDEFINED as a whole identifier, and only when no live map
        uses that constant.
        """
        self.groups = self.load_map_groups()
        unreadable: List[str] = []
        for group in self.groups.get('group_order', []):
            for m in self.groups.get(group, []):
                map_dir = os.path.join(self.maps_dir, m)
                if not os.path.isdir(map_dir):
                    continue
                try:
                    with open(os.path.join(map_dir, 'map.json'),
                              encoding='utf-8') as f:
                        json.load(f)
                except Exception as e:
                    unreadable.append(f"data/maps/{m}/map.json: {e}")
        if unreadable:
            raise RuntimeError(
                "Clean Orphaned Data stopped before changing anything. These "
                "maps still have their folders but their map.json could not "
                "be read, so they are NOT orphans and were left alone:\n\n"
                + "\n".join(f"  • {u}" for u in unreadable[:20])
                + "\n\nFix those files (for example in a text editor) and "
                "run it again.")

        removed_maps: List[str] = []
        self.last_emptied_groups = []
        for group in self.groups.get('group_order', [])[:]:
            had = len(self.groups.get(group, []))
            for m in self.groups.get(group, [])[:]:
                if not os.path.isdir(os.path.join(self.maps_dir, m)):
                    self.groups[group].remove(m)
                    removed_maps.append(m)
            # A group left empty is kept, for the same reason as delete_map:
            # removing it renumbers every later group's MAP_ constants.
            if had and not self.groups.get(group):
                self.last_emptied_groups.append(group)

        if removed_maps:
            self.save_map_groups()
            live_ids = {self._read_map_id(m) or _folder_to_map_id(m)
                        for m in self.live_map_folders()}
            repls = [(mid, 'MAP_UNDEFINED')
                     for mid in (_folder_to_map_id(m) for m in removed_maps)
                     if mid not in live_ids]
            if repls:
                replace_repo_wide(self.root_dir, repls, callback,
                                  whole_word=True)

        try:
            with open(self.map_groups_json, encoding='utf-8') as f:
                json.load(f)
        except Exception as e:
            try:
                self.save_map_groups()
                with open(self.map_groups_json, encoding='utf-8') as f:
                    json.load(f)
            except Exception as e2:
                raise RuntimeError(f'Invalid map_groups.json: {e2}') from e

        group_attempts = 0
        while True:
            try:
                if removed_maps or ensure_headers or group_attempts:
                    self._generate_headers()
                break
            except subprocess.CalledProcessError as e:
                msg = e.stderr.strip() if e.stderr else str(e)
                if 'map_groups.json' in msg and group_attempts < 2:
                    try:
                        self.save_map_groups()
                    except Exception as e2:
                        raise RuntimeError(f'Invalid map_groups.json: {e2}') from e
                    group_attempts += 1
                    continue
                # A map the header tool cannot read is reported, never
                # removed: deleting it is not a fix for a file problem.
                done = (f"Removed {len(removed_maps)} orphaned map entry(s) "
                        f"from map_groups.json first. " if removed_maps else "")
                raise RuntimeError(
                    f'{done}Failed to generate map headers (no map was '
                    f'deleted): {msg}') from e

        return len(removed_maps)

    def _ensure_mapjson(self) -> str:
        exe = os.path.join(self.root_dir, 'tools', 'mapjson',
                           'mapjson' + ('.exe' if os.name == 'nt' else ''))
        if os.path.exists(exe):
            return exe
        makefile_dir = os.path.join(self.root_dir, 'tools', 'mapjson')
        subprocess.run(['make', '-C', makefile_dir], check=True)
        if not os.path.exists(exe):
            raise RuntimeError('mapjson executable not found after build')
        return exe

    def _generate_headers(self) -> None:
        # RELATIVE paths, run from the project root — exactly as the Makefile
        # invokes mapjson. It writes its directory argument verbatim into the
        # generated `.include` lines, so an absolute Windows path produces
        # `.include "C:\GBA\…/events.inc"` and the assembler then fails with
        # `unexpected escape '\G' in include string`. The generated files are
        # committed-adjacent build inputs; they must stay portable.
        exe = self._ensure_mapjson()
        subprocess.run(
            [exe, 'groups', 'firered', 'data/maps/map_groups.json',
             'data/maps', 'include/constants'],
            check=True, capture_output=True, text=True, cwd=self.root_dir,
        )
        map_jsons = []
        for root, dirs, files in os.walk(self.maps_dir):
            if 'map.json' in files:
                path = os.path.join(root, 'map.json')
                try:
                    with open(path, encoding='utf-8') as fh:
                        json.load(fh)
                except Exception:
                    continue
                map_jsons.append(
                    os.path.relpath(path, self.root_dir).replace(os.sep, '/'))
        subprocess.run(
            [exe, 'event_constants', 'firered', *map_jsons,
             'include/constants/map_event_ids.h'],
            check=True, capture_output=True, text=True, cwd=self.root_dir,
        )

    def _rename_map_in_groups(self, group: str, old_map: str, new_map: str):
        maps = self.groups[group]
        for i, m in enumerate(maps):
            if m == old_map:
                maps[i] = new_map
                break

    def _delete_dir(self, path: str) -> None:
        if not os.path.isdir(path):
            return
        for root, dirs, files in os.walk(path, topdown=False):
            for name in files:
                os.remove(os.path.join(root, name))
            for name in dirs:
                os.rmdir(os.path.join(root, name))
        os.rmdir(path)

    def _delete_map_folder(self, folder: str) -> None:
        self._delete_dir(os.path.join(self.maps_dir, folder))
        self._delete_dir(os.path.join(self.layouts_dir, folder))

    def update_map_json(self, folder: str, new_name: str, new_id: str):
        path = os.path.join(self.maps_dir, folder, 'map.json')
        if not os.path.exists(path):
            return
        # UTF-8 both ways, ensure_ascii=False: the platform default (cp1252
        # on Windows) turned accented text into mojibake, and some UTF-8
        # bytes do not decode as cp1252 at all.
        with open(path, encoding='utf-8') as f:
            map_data = json.load(f)
        map_data['name'] = new_name
        map_data['id'] = new_id
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(map_data, f, indent=2, ensure_ascii=False)
            f.write('\n')

    def _update_map_section(self, folder: str, section: str):
        path = os.path.join(self.maps_dir, folder, 'map.json')
        if not os.path.exists(path):
            return
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if data.get('region_map_section') == section:
            return
        data['region_map_section'] = section
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write('\n')

    def _guess_section_for_group(self, group: str) -> Optional[str]:
        if not group.startswith('gMapGroup_Indoor'):
            return None
        maps = self.groups.get(group, [])
        for m in maps:
            path = os.path.join(self.maps_dir, m, 'map.json')
            if os.path.exists(path):
                try:
                    with open(path, encoding='utf-8') as fh:
                        sec = json.load(fh).get('region_map_section')
                    if sec:
                        return sec
                except Exception:
                    pass
        base = group[len('gMapGroup_Indoor'):]
        towns = self.groups.get('gMapGroup_TownsAndRoutes', [])
        for m in towns:
            if m.startswith(base):
                path = os.path.join(self.maps_dir, m, 'map.json')
                if os.path.exists(path):
                    try:
                        with open(path, encoding='utf-8') as fh:
                            sec = json.load(fh).get('region_map_section')
                        if sec:
                            return sec
                    except Exception:
                        pass
        return None
