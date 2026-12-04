"""
ConstantsManager — centralized loader and cache for all pokefirered project
constants used by the EVENTide script editor.

Call ``ConstantsManager.load(root_dir)`` once when a project is opened. Every
constant list is then accessible as a class attribute (e.g.
``ConstantsManager.ITEMS``). Widgets pull from these lists at creation time.

Each constant category is loaded from the corresponding header in
``include/constants/``. Constants that contain ``(`` (macros) are skipped.
"""

import re
from pathlib import Path


class ConstantsManager:
    """Singleton-style class that holds every constant list the editor needs."""

    # ── Core scripting constants ─────────────────────────────────────────────
    ITEMS: list[str] = []
    SPECIES: list[str] = []
    MOVES: list[str] = []
    FLAGS: list[str] = []
    VARS: list[str] = []
    # Unfiltered (hex-named constants included) — see canonical_flag_or_var.
    FLAGS_ALL: list[str] = []
    VARS_ALL: list[str] = []

    # ── Audio ────────────────────────────────────────────────────────────────
    MUSIC: list[str] = []           # MUS_*
    SFX: list[str] = []             # SE_*

    # ── Maps & locations ─────────────────────────────────────────────────────
    MAP_CONSTANTS: list[str] = []   # MAP_* from map_groups.h
    HEAL_LOCATIONS: list[str] = []  # HEAL_LOCATION_*

    # ── Trainers & opponents ─────────────────────────────────────────────────
    TRAINERS: list[str] = []        # TRAINER_* from opponents.h

    # ── Weather & screen ─────────────────────────────────────────────────────
    WEATHER: list[str] = []         # WEATHER_* from weather.h
    FADE_TYPES: list[str] = [       # Static — always the same 4
        'FADE_FROM_BLACK', 'FADE_TO_BLACK',
        'FADE_FROM_WHITE', 'FADE_TO_WHITE',
    ]

    # ── Movement ─────────────────────────────────────────────────────────────
    MOVEMENT_TYPES: list[str] = []  # MOVEMENT_TYPE_*

    # ── Object graphics ──────────────────────────────────────────────────────
    OBJECT_GFX: list[str] = []           # OBJ_EVENT_GFX_*
    OBJECT_GFX_PATHS: dict[str, Path] = {}  # const -> sprite PNG path

    # ── Decorations ──────────────────────────────────────────────────────────
    DECORATIONS: list[str] = []     # DECOR_*

    # ── Special functions ────────────────────────────────────────────────────
    SPECIALS: list[str] = []        # Function names from data/specials.inc

    # ── Trainer battle types (static) ────────────────────────────────────────
    TRAINER_BATTLE_TYPES: list[tuple[str, str]] = [
        ('0', 'Standard (single battle)'),
        ('1', 'Rival/Gym (continue script after)'),
        ('2', 'Rival/Gym (continue + no defeat speech)'),
        ('3', 'Double battle'),
        ('4', 'Rematch'),
        ('5', 'Double (no defeat speech)'),
    ]

    # ── Message box types (static) ───────────────────────────────────────────
    MSG_TYPES: list[str] = [
        'MSGBOX_DEFAULT',
        'MSGBOX_YESNO',
        'MSGBOX_AUTOCLOSE',
        'MSGBOX_NPC',
        'MSGBOX_SIGN',
    ]

    # ── Compare operators (static) ───────────────────────────────────────────
    COMPARE_OPS: list[tuple[str, str]] = [
        ('VAR_EQUAL', '== (equal)'),
        ('VAR_NOT_EQUAL', '!= (not equal)'),
        ('VAR_LESS_THAN', '< (less than)'),
        ('VAR_GREATER_THAN', '> (greater than)'),
        ('VAR_LESS_OR_EQUAL', '<= (less or equal)'),
        ('VAR_GREATER_OR_EQUAL', '>= (greater or equal)'),
    ]

    # ── Directions (static) ──────────────────────────────────────────────────
    # pokefirered names its directions by compass point (DIR_SOUTH/NORTH/WEST/
    # EAST), NOT DIR_DOWN/UP/LEFT/RIGHT (those are pokeemerald and don't exist
    # here — emitting them fails the LINK with "undefined reference to DIR_*").
    # Labels keep the intuitive arrow direction so authors aren't confused.
    DIRECTIONS: list[tuple[str, str]] = [
        ('DIR_SOUTH', 'Down (South)'),
        ('DIR_NORTH', 'Up (North)'),
        ('DIR_WEST', 'Left (West)'),
        ('DIR_EAST', 'Right (East)'),
    ]

    _loaded = False
    _root: Path | None = None

    # ════════════════════════════════════════════════════════════════════════
    # Public API
    # ════════════════════════════════════════════════════════════════════════

    @classmethod
    def load(cls, root_dir: str) -> None:
        """Load all constants from the given project root directory."""
        root = Path(root_dir)
        cls._root = root
        cls._loaded = True
        cls._prefix_cache = {}          # with_prefix(): headers may have changed

        cls.ITEMS = cls._from_header(root, 'include/constants/items.h', 'ITEM_')
        cls.SPECIES = cls._from_header(root, 'include/constants/species.h', 'SPECIES_')
        cls.MOVES = cls._from_header(root, 'include/constants/moves.h', 'MOVE_')
        cls.MUSIC = cls._from_header(root, 'include/constants/songs.h', 'MUS_')
        cls.SFX = cls._from_header(root, 'include/constants/songs.h', 'SE_')
        cls.TRAINERS = cls._from_header(root, 'include/constants/opponents.h', 'TRAINER_')
        cls.MOVEMENT_TYPES = cls._from_header(
            root, 'include/constants/event_object_movement.h', 'MOVEMENT_TYPE_')
        cls.DECORATIONS = cls._from_header(root, 'include/constants/decorations.h', 'DECOR_')

        # Flags — filter out internal/system flags
        cls.FLAGS = cls._from_header_filtered(
            root, 'include/constants/flags.h', 'FLAG_',
            exclude=[r'^FLAG_TEMP_', r'^TEMP_FLAGS_', r'^FLAG_0x',
                     r'^FLAG_SYS_', r'^FLAG_SPECIAL_', r'^SPECIAL_FLAGS_',
                     r'^FLAGS_', r'_START$', r'_END$', r'_COUNT$'])

        # Vars — filter out internal vars
        cls.VARS = cls._from_header_filtered(
            root, 'include/constants/vars.h', 'VAR_',
            exclude=[r'^VAR_TEMP_', r'^TEMP_VARS_', r'^VAR_OBJ_GFX_ID_',
                     r'^VAR_0x', r'^VARS_', r'^SPECIAL_VARS_',
                     r'^VAR_SPECIAL_', r'_START$', r'_END$', r'_COUNT$'])

        # UNFILTERED flag/var name lists — canonical_flag_or_var() matches
        # typed text against these, because the hex-named constants
        # (VAR_0x402C, FLAG_0x020) are exactly the ones the dropdown
        # filters hide, and exactly the ones users type by hand.
        cls.FLAGS_ALL = cls._from_header(root, 'include/constants/flags.h',
                                         'FLAG_')
        cls.VARS_ALL = cls._from_header(root, 'include/constants/vars.h',
                                        'VAR_')

        # Weather constants from weather.h
        cls.WEATHER = cls._from_header(root, 'include/constants/weather.h', 'WEATHER_')

        # Heal locations: the JSON source plus the generated header
        cls.HEAL_LOCATIONS = cls._load_heal_locations(root)

        # Map constants from map_groups.h
        cls.MAP_CONSTANTS = cls._from_header(root, 'include/constants/map_groups.h', 'MAP_')

        # Object graphics
        cls.OBJECT_GFX, cls.OBJECT_GFX_PATHS = cls._load_object_gfx(root)

        # Special functions from data/specials.inc
        cls.SPECIALS = cls._load_specials(root)

    @classmethod
    def _load_heal_locations(cls, root: Path) -> list[str]:
        """Every HEAL_LOCATION_* id the project has right now.

        ``include/constants/heal_locations.h`` is GENERATED from
        ``src/data/heal_locations.json`` by the build, so on its own it lags:
        a place added in Tools -> Heal Locations would not be offered until
        the next build, and an unbuilt project has no header at all. The JSON
        is the source, so its ids are listed (in file order); from the header
        only ids the JSON cannot hold are kept (HEAL_LOCATION_NONE). An id in
        the header but no longer in the JSON was deleted and goes with the
        next build, so it is not offered. Without a readable JSON the header
        is used as before.
        """
        header = cls._load_enum_constants(
            root, 'include/constants/heal_locations.h', 'HEAL_LOCATION_')
        try:
            from eventide.backend import heal_locations as _hl
            json_ids = _hl.ids(str(root))
        except Exception:
            json_ids = []
        if not json_ids:
            return header
        lead = [n for n in header
                if n not in json_ids and n.endswith('_NONE')]
        return lead + json_ids

    @classmethod
    def refresh_heal_locations(cls) -> bool:
        """Re-read only the heal-location ids (after the Heal Locations
        dialog saves, or the JSON changes on disk). Returns False when no
        project has been loaded."""
        if not cls._loaded or cls._root is None:
            return False
        cls.HEAL_LOCATIONS = cls._load_heal_locations(cls._root)
        return True

    @classmethod
    def is_loaded(cls) -> bool:
        return cls._loaded

    @classmethod
    def refresh(cls) -> bool:
        """Re-read every constants file from disk using the cached root.

        Call this after another editor writes headers (item/flag/var renames,
        new trainers, etc.) so EVENTide dropdowns pick up the changes without
        requiring a project reload. No-op if ``load()`` has never been called.
        Returns True if the reload ran, False if there was no cached root.
        """
        if not cls._loaded or cls._root is None:
            return False
        cls.load(str(cls._root))
        return True

    @classmethod
    def root(cls) -> Path | None:
        return cls._root

    # Book-keeping names that share a family's prefix but are not members.
    _NOT_A_VALUE = re.compile(r'_(?:BASE|COUNT|START|END|MAX|FIRST|LAST)$')
    _prefix_cache: dict[str, list[str]] = {}

    @classmethod
    def with_prefix(cls, prefix: str) -> list[str]:
        """Every constant in this project whose name starts with *prefix*.

        For the families the editor already loads (items, species, moves...)
        that list is returned, so a dropdown matches every other dropdown of
        that kind. Any other prefix -- a family the project invented -- is
        gathered from every header under include/constants, in file order.
        """
        known = {
            'ITEM_': cls.ITEMS, 'SPECIES_': cls.SPECIES, 'MOVE_': cls.MOVES,
            'FLAG_': cls.FLAGS, 'VAR_': cls.VARS, 'MUS_': cls.MUSIC,
            'SE_': cls.SFX, 'TRAINER_': cls.TRAINERS, 'MAP_': cls.MAP_CONSTANTS,
            'WEATHER_': cls.WEATHER, 'OBJ_EVENT_GFX_': cls.OBJECT_GFX,
            'DECOR_': cls.DECORATIONS, 'HEAL_LOCATION_': cls.HEAL_LOCATIONS,
            'MOVEMENT_TYPE_': cls.MOVEMENT_TYPES,
        }
        if prefix in known:
            return cls._with_provided(prefix, known[prefix])
        if prefix in cls._prefix_cache:
            return cls._with_provided(prefix, cls._prefix_cache[prefix])
        found: list[str] = []
        inc = cls._root / 'include' / 'constants' if cls._root else None
        if inc and inc.is_dir():
            seen: set[str] = set()
            for header in sorted(inc.rglob('*.h')):
                rel = header.relative_to(cls._root).as_posix()
                try:
                    names = cls._from_header(cls._root, rel, prefix)
                except (OSError, UnicodeDecodeError):
                    continue            # one unreadable header loses only itself
                for name in names:
                    if name not in seen and not cls._NOT_A_VALUE.search(name):
                        seen.add(name)
                        found.append(name)
        cls._prefix_cache[prefix] = found
        return cls._with_provided(prefix, found)

    # ── Names offered by project plugins ────────────────────────────────────
    # A project plugin can create a constant the headers will only define
    # after the next build (core/project_plugins, PluginContext
    # .provide_constants). Its names are asked for live, on every call, and
    # never cached, so a picker opened right after the plugin created one
    # already lists it. owner -> [(prefix, names_callable)].
    _providers: dict[str, list] = {}

    @classmethod
    def add_provider(cls, owner: str, prefix: str, names) -> None:
        cls._providers.setdefault(owner, []).append((prefix, names))

    @classmethod
    def remove_providers(cls, owner: str) -> None:
        cls._providers.pop(owner, None)

    @classmethod
    def _with_provided(cls, prefix: str, base) -> list[str]:
        out = list(base)
        if not cls._providers:
            return out
        seen = set(out)
        for owner, entries in list(cls._providers.items()):
            for pfx, names in entries:
                if pfx != prefix:
                    continue
                try:
                    extra = list(names() or [])
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception(
                        'constant provider %s failed for %s', owner, prefix)
                    continue
                for name in extra:
                    if (isinstance(name, str) and name.startswith(prefix)
                            and name not in seen):
                        seen.add(name)
                        out.append(name)
        return out

    # ════════════════════════════════════════════════════════════════════════
    # Internal loaders
    # ════════════════════════════════════════════════════════════════════════

    @classmethod
    def _from_header(cls, root: Path, header_rel: str, prefix: str) -> list[str]:
        """Load #define constants with the given prefix from a header file."""
        header = root / header_rel
        results = []
        seen: set[str] = set()
        if not header.exists():
            return results
        with header.open(encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith(f'#define {prefix}'):
                    continue
                parts = line.split()
                if len(parts) < 2:
                    continue
                name = parts[1]
                if '(' in name or name in seen:
                    continue
                seen.add(name)
                results.append(name)
        return results

    @classmethod
    def _from_header_filtered(cls, root: Path, header_rel: str, prefix: str,
                              exclude: list[str]) -> list[str]:
        """Load constants, filtering out names matching any exclude pattern."""
        exclude_res = [re.compile(p) for p in exclude]
        all_consts = cls._from_header(root, header_rel, prefix)
        return [c for c in all_consts if not any(r.search(c) for r in exclude_res)]

    @classmethod
    def _load_enum_constants(cls, root: Path, header_rel: str,
                             prefix: str) -> list[str]:
        """Load enum values matching a prefix from a header file."""
        header = root / header_rel
        results = []
        if not header.exists():
            return results
        with header.open(encoding='utf-8') as fh:
            for line in fh:
                stripped = line.strip().rstrip(',')
                if stripped.startswith(prefix):
                    # Get just the identifier (before any = or comment)
                    name = stripped.split('=')[0].split('//')[0].strip()
                    if name:
                        results.append(name)
        return results

    @classmethod
    def _load_object_gfx(cls, root: Path) -> tuple[list[str], dict[str, Path]]:
        """Load OBJ_EVENT_GFX_* constants and find their sprite PNGs."""
        consts = cls._from_header(root, 'include/constants/event_objects.h',
                                  'OBJ_EVENT_GFX_')
        paths: dict[str, Path] = {}
        pics_root = root / 'graphics' / 'object_events' / 'pics'
        for const in consts:
            base = const[len('OBJ_EVENT_GFX_'):].lower()
            for sub in ['people', 'pokemon', 'misc']:
                path = pics_root / sub / f'{base}.png'
                if path.exists():
                    paths[const] = path
                    break
        return consts, paths

    @classmethod
    def _load_specials(cls, root: Path) -> list[str]:
        """Load special function names from data/specials.inc.

        Each line looks like ``def_special FuncName``.  We collect unique
        non-Null names and return them sorted.
        """
        specials_file = root / 'data' / 'specials.inc'
        if not specials_file.exists():
            return []
        results: list[str] = []
        seen: set[str] = set()
        with specials_file.open(encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith('def_special '):
                    continue
                name = line.split()[1].split('@')[0].strip()
                if name and name != 'NullFieldSpecial' and name not in seen:
                    seen.add(name)
                    results.append(name)
        return sorted(results)

    # ════════════════════════════════════════════════════════════════════════
    # Helper — canonical flag/var constant for free-typed text
    # ════════════════════════════════════════════════════════════════════════

    @classmethod
    def canonical_flag_or_var(cls, text: str, prefix: str) -> str:
        """The project constant for what a user typed into a flag/variable
        box. The script and map.json need a real C constant, so the raw
        text '402C' would break the build; this returns what they meant:

        - '402C', '0x402c', 'var_0x402C' → 'VAR_0x402C' (vars.h spelling
          when the project defines it, the constructed name otherwise);
        - a known name in the wrong case → its exact header spelling;
        - anything else (named constants, all-letter tokens) → unchanged.

        ``prefix`` is 'VAR_' or 'FLAG_'. Never raises; safe before load().
        """
        t = (text or '').strip()
        if not t or prefix not in ('VAR_', 'FLAG_'):
            return t
        names = cls.VARS_ALL if prefix == 'VAR_' else cls.FLAGS_ALL
        if t in names:
            return t
        ci = {n.lower(): n for n in names}
        hit = ci.get(t.lower())
        if hit:
            return hit
        # A bare id is only treated as hex when it could not be a NAME the
        # hex rewrite would mangle: it carries 0x, this family's prefix, or
        # at least one decimal digit ('402C' yes, 'FADE' no — all-letter
        # tokens stay). Only this family's own prefix is stripped, so
        # 'FLAG_20' typed into a variable box is left alone.
        m = re.match(rf'^(?:{prefix})?(?:0X)?([0-9A-F]{{1,4}})$', t,
                     re.IGNORECASE)
        if m:
            digits = m.group(1)
            low = t.lower()
            if ('0x' in low or low.startswith(prefix.lower())
                    or any(c.isdigit() for c in digits)):
                cand = f'{prefix}0x{digits.upper()}'
                return ci.get(cand.lower(), cand)
        return t

    # ════════════════════════════════════════════════════════════════════════
    # Helper — human-readable constant name
    # ════════════════════════════════════════════════════════════════════════

    @classmethod
    def pretty(cls, const: str) -> str:
        """Return a human-readable version of a constant name.

        ``ITEM_POKE_BALL`` → ``Poke Ball``
        ``SPECIES_PIKACHU`` → ``Pikachu``
        ``MAP_PALLET_TOWN`` → ``Pallet Town``
        """
        # Strip common prefixes
        for prefix in ('ITEM_', 'SPECIES_', 'MOVE_', 'MAP_', 'TRAINER_',
                       'FLAG_', 'VAR_', 'WEATHER_', 'HEAL_LOCATION_',
                       'MOVEMENT_TYPE_', 'DECOR_', 'OBJ_EVENT_GFX_',
                       'MUS_', 'SE_'):
            if const.startswith(prefix):
                const = const[len(prefix):]
                break
        return const.replace('_', ' ').title()
