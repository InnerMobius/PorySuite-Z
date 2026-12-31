"""Which animations use a battle-anim sprite (Battle Animations tab → Sprites).

Read-only.  Answers "which moves (and status / general / special animations)
show this sprite?" from the open project's own animation scripts, never from a
built-in list, so renamed, added and removed moves are all reflected.

How a script refers to a sprite
===============================

* ``loadspritegfx ANIM_TAG_X`` (and any other command whose argument is an
  ``ANIM_TAG_*`` constant: ``unloadspritegfx``, visual tasks that take a tag).
  Every sprite an animation draws has to be loaded this way first, including
  the ones a visual task creates from C.
* ``createsprite gSomeSpriteTemplate, ...``: the template's ``.tileTag`` (the
  picture) and ``.paletteTag`` (the colours) both count, so a move drawn in
  another sprite's colours is listed under that sprite too.
* The project's C animation code (``src/battle_anim*.c`` and
  ``src/data/battle_anim.h``): a visual task or a template's callback that
  creates sprites itself (``CreateSprite(&gOtherTemplate, ...)``) or loads a
  sheet itself (``gBattleAnimPicTable[ANIM_TAG_X - ANIM_SPRITES_START]``)
  uses those sprites too.  The walk follows every function, template and data
  object such code names.  A bare ``ANIM_TAG_*`` elsewhere in C does NOT
  count: the engine borrows unused tags as scratch palette slots
  (``AllocSpritePalette(ANIM_TAG_BENT_SPOON)`` in Double Team, a colour table
  for Sing), which never draws that sprite.

An animation is everything its script can reach: ``call``, ``goto``, every
branch of ``choosetwoturnanim``, every target of a conditional jump (any
argument that names another script label), and the label that follows in the
same file when a block ends without ``end`` / ``return`` / ``goto`` (the
assembler falls through into it).  Unlike the timeline preview, which follows
ONE representative path, this follows them all: a sprite used by only one
variant of a move still makes the move "use" it.

No Qt, stdlib only, never writes anything.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from core.battle_anim_script import Command, move_display_name, parse_scripts_text

# Categories, in the order the list shows them.
CAT_MOVE = "Move"
CAT_STATUS = "Status condition"
CAT_GENERAL = "General"
CAT_SPECIAL = "Special"
_CAT_ORDER = {CAT_MOVE: 0, CAT_STATUS: 1, CAT_GENERAL: 2, CAT_SPECIAL: 3}

# The Move Animations sub-tab's "Show:" entry for each category.
CATEGORY_TO_LIST = {
    CAT_MOVE: "Moves",
    CAT_STATUS: "Status Conditions",
    CAT_GENERAL: "General",
    CAT_SPECIAL: "Special",
}
_LIST_TO_CATEGORY = {v: k for k, v in CATEGORY_TO_LIST.items()}

# A block ending in one of these never continues into the next label.
_NO_FALL_THROUGH = frozenset({"end", "return", "goto", "choosetwoturnanim"})

_TAG_RE = re.compile(r"^ANIM_TAG_\w+$")
_TAG_TOKEN_RE = re.compile(r"\bANIM_TAG_\w+")
_IDENT_RE = re.compile(r"\b[A-Za-z_]\w*\b")
_C_COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
# A function definition or a top-level data object, at the start of a line.
_C_FUNC_RE = re.compile(
    r"^[A-Za-z_][\w \t\*]*?\b([A-Za-z_]\w*)[ \t]*\(([^()]*)\)\s*\{", re.MULTILINE)
_C_DATA_RE = re.compile(
    r"^[A-Za-z_][\w \t\*]*?\b([A-Za-z_]\w*)[ \t]*(?:\[[^\]=;]*\][ \t]*)*=\s*\{",
    re.MULTILINE)
_C_KEYWORDS = frozenset({"if", "for", "while", "switch", "return", "sizeof", "else"})
# What counts as a real use of a sprite in C (see the module docstring).
_C_TEMPLATE_TAG_RE = re.compile(r"\.(?:tileTag|paletteTag)\s*=\s*(ANIM_TAG_\w+)")
_C_SHEET_LOAD_RE = re.compile(r"gBattleAnim(?:Pic|Palette)Table\s*\[([^\]]*)\]")
_INCLUDE_RE = re.compile(r'^\s*\.include\s+"([^"]+)"', re.MULTILINE)


@dataclass(frozen=True)
class AnimUse:
    """One animation that uses a sprite."""

    category: str   # CAT_*
    name: str       # as the project names it (the move's own name for moves)
    label: str      # its script label, e.g. Move_POUND

    @property
    def text(self) -> str:
        """The list row: a move's name alone, anything else labelled."""
        if self.category == CAT_MOVE:
            return self.name
        return f"{self.name}  ({self.category})"


def included_script_texts(root: str, main_text: str) -> List[Tuple[str, str]]:
    """``[(relative path, text)]`` of every script file the main scripts file
    ``.include``\\ s from the project's ``data/`` folder (macro and constant
    headers live elsewhere and hold no scripts).  Followed recursively, each
    file once.  Unreadable or missing files are skipped.  Never raises."""
    out: List[Tuple[str, str]] = []
    seen: Set[str] = {os.path.normcase(os.path.join("data", "battle_anim_scripts.s"))}
    todo = [main_text]
    while todo:
        text = todo.pop(0)
        for rel in _INCLUDE_RE.findall(text):
            rel_n = os.path.normpath(rel)
            key = os.path.normcase(rel_n)
            if key in seen or not key.startswith("data" + os.sep):
                continue
            seen.add(key)
            path = os.path.join(root, rel_n)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    sub = f.read()
            except OSError:
                continue
            out.append((rel_n.replace(os.sep, "/"), sub))
            todo.append(sub)
    return out


def anim_roots(move_table: Sequence[str],
               move_names: Mapping[str, str],
               anim_tables: Mapping[str, Sequence[Tuple[str, str]]]) -> List[AnimUse]:
    """Every animation the game can play: one per move-table row and per row
    of the status / general / special tables (keyed by the Move Animations
    sub-tab's category names).  The same script listed twice in one table is
    kept once."""
    out: List[AnimUse] = []
    seen: Set[Tuple[str, str]] = set()
    for label in move_table:
        if (CAT_MOVE, label) in seen:
            continue
        seen.add((CAT_MOVE, label))
        out.append(AnimUse(CAT_MOVE, move_display_name(label, dict(move_names)), label))
    for list_name, rows in anim_tables.items():
        cat = _LIST_TO_CATEGORY.get(list_name, list_name)
        for name, label in rows:
            if (cat, label) in seen:
                continue
            seen.add((cat, label))
            out.append(AnimUse(cat, name, label))
    return out


def _c_bodies(text: str) -> List[Tuple[str, str]]:
    """``[(name, body)]`` for each function and top-level ``= { ... }`` data
    object in C source *text* (comments removed).  Bodies are found by brace
    matching, so nested blocks stay inside their function."""
    text = _C_COMMENT_RE.sub(" ", text)
    out: List[Tuple[str, str]] = []
    pos = 0
    n = len(text)
    mf = _C_FUNC_RE.search(text)
    md = _C_DATA_RE.search(text)
    while pos < n:
        # Each pattern is searched again only once its last hit lies behind.
        if mf is not None and mf.start() < pos:
            mf = _C_FUNC_RE.search(text, pos)
        if md is not None and md.start() < pos:
            md = _C_DATA_RE.search(text, pos)
        cands = [m for m in (mf, md) if m is not None]
        if not cands:
            break
        m = min(cands, key=lambda x: x.start())
        name = m.group(1)
        start = m.end() - 1          # the opening brace
        depth, i = 0, start
        while i < n:
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        if name not in _C_KEYWORDS:
            out.append((name, text[start:i + 1]))
        pos = i + 1
    return out


def c_sprite_graph(texts: Iterable[str]):
    """From the project's C animation sources: ``(tags, edges)`` where
    ``tags[name]`` is the set of sprites a function / data object really uses
    itself (a template's ``.tileTag`` / ``.paletteTag``, a sheet loaded through
    ``gBattleAnimPicTable[...]`` / ``gBattleAnimPaletteTable[...]``) and
    ``edges[name]`` the other functions / data objects it names."""
    bodies: Dict[str, str] = {}
    for text in texts:
        for name, body in _c_bodies(text):
            bodies[name] = bodies.get(name, "") + body
    tags: Dict[str, Set[str]] = {}
    for name, body in bodies.items():
        found = set(_C_TEMPLATE_TAG_RE.findall(body))
        for index in _C_SHEET_LOAD_RE.findall(body):
            found.update(_TAG_TOKEN_RE.findall(index))
        tags[name] = found
    edges: Dict[str, Set[str]] = {}
    for name, body in bodies.items():
        idents = set(_IDENT_RE.findall(body))
        edges[name] = {i for i in idents if i in bodies and i != name}
    return tags, edges


def _edges_and_tags(script_sets: Sequence[Mapping[str, List[Command]]],
                    tile_tags: Mapping[str, str],
                    pal_tags: Mapping[str, str],
                    c_graph=None):
    """Per node (script label, C function or C data object): the nodes it can
    continue into, and the sprite tags it uses itself."""
    labels: Set[str] = set()
    for scripts in script_sets:
        labels.update(scripts)
    c_tags, c_edges = c_graph if c_graph else ({}, {})
    edges: Dict[str, Set[str]] = {k: set(v) for k, v in c_edges.items()
                                  if k not in labels}
    tags: Dict[str, Set[str]] = {k: set(v) for k, v in c_tags.items()
                                 if k not in labels}
    for scripts in script_sets:
        keys = list(scripts)
        for i, label in enumerate(keys):
            cmds = scripts[label]
            e = edges.setdefault(label, set())
            t = tags.setdefault(label, set())
            for cmd in cmds:
                for arg in cmd.args:
                    a = arg.strip().lstrip("&")
                    if a != label and (a in labels or a in c_tags):
                        e.add(a)
                    if _TAG_RE.match(a):
                        t.add(a)
                    if a in tile_tags:
                        t.add(tile_tags[a])
                    if a in pal_tags:
                        t.add(pal_tags[a])
            ends = False
            for cmd in cmds:
                if cmd.name in _NO_FALL_THROUGH:
                    ends = True
                    break
            if not ends and i + 1 < len(keys):
                e.add(keys[i + 1])
    return edges, tags


def build_sprite_usage(script_sets: Sequence[Mapping[str, List[Command]]],
                       tile_tags: Mapping[str, str],
                       pal_tags: Mapping[str, str],
                       roots: Iterable[AnimUse],
                       c_graph=None) -> Dict[str, List[AnimUse]]:
    """``{ANIM_TAG_*: [AnimUse]}``: for every sprite tag, the animations that
    use it, moves first (alphabetical), then status, general, special in their
    table order.

    *script_sets* is one ``{label: [Command]}`` per source file (so a block
    only falls through into the next label of its OWN file).
    *tile_tags* / *pal_tags* map a sprite template to the tag of its picture /
    colours.  *c_graph* is :func:`c_sprite_graph`'s result for the project's
    C animation code, or None to read the scripts alone.  A root whose label
    no file holds uses nothing."""
    edges, tags = _edges_and_tags(script_sets, tile_tags, pal_tags, c_graph)
    reach_cache: Dict[str, Set[str]] = {}

    def used_by(label: str) -> Set[str]:
        if label in reach_cache:
            return reach_cache[label]
        found: Set[str] = set()
        stack, seen = [label], {label}
        while stack:
            cur = stack.pop()
            found |= tags.get(cur, set())
            for nxt in edges.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        reach_cache[label] = found
        return found

    usage: Dict[str, List[AnimUse]] = {}
    order: Dict[AnimUse, int] = {}
    for i, root in enumerate(roots):
        order[root] = i
        for tag in used_by(root.label):
            usage.setdefault(tag, []).append(root)

    def key(u: AnimUse):
        if u.category == CAT_MOVE:
            return (0, u.name.lower(), u.label)
        return (_CAT_ORDER.get(u.category, 9), order[u], "")

    for tag in usage:
        usage[tag].sort(key=key)
    return usage


def project_sprite_usage(root: str,
                         main_scripts: Mapping[str, List[Command]],
                         main_text: str,
                         move_table: Sequence[str],
                         move_names: Mapping[str, str],
                         anim_tables: Mapping[str, Sequence[Tuple[str, str]]],
                         tile_tags: Mapping[str, str],
                         pal_tags: Mapping[str, str]) -> Dict[str, List[AnimUse]]:
    """The whole index for an open project.  *main_scripts* / *main_text* are
    the main scripts file as the editor holds it (unsaved timeline edits
    included); files it includes, and the C animation code, are read from
    disk.  Read-only."""
    from core.battle_anim_data import _battle_anim_source_texts
    sets: List[Mapping[str, List[Command]]] = [main_scripts]
    for _rel, text in included_script_texts(root, main_text):
        sets.append(parse_scripts_text(text))
    roots = anim_roots(move_table, move_names, anim_tables)
    c_graph = c_sprite_graph(_battle_anim_source_texts(root))
    return build_sprite_usage(sets, tile_tags, pal_tags, roots, c_graph)


# ── why a sprite has no uses ─────────────────────────────────────────────

# The engine's registries list every sprite by tag; being named there is
# being registered, not being used.  A data object naming this many sprites
# is taken for a registry of the same kind.
_REGISTRIES = frozenset({"gBattleAnimPicTable", "gBattleAnimPaletteTable"})
_REGISTRY_MIN_TAGS = 24
_MAX_NAMES = 6


def _name_list(names: Sequence[str]) -> str:
    names = list(names)
    if len(names) <= _MAX_NAMES:
        return ", ".join(names)
    return (", ".join(names[:_MAX_NAMES])
            + f" and {len(names) - _MAX_NAMES} more")


class UnusedExplainer:
    """Says, for a sprite no animation uses, where (if anywhere) the project
    still names it, so an empty "Used by" list can be trusted.  Read-only.

    *script_sets* as for :func:`build_sprite_usage`; *c_texts* the C
    animation sources (``src/data/battle_anim.h``, ``src/battle_anim*.c``);
    *root* the project, whose other ``src/**/*.c`` files are read on the
    first question (game code outside the animation system)."""

    def __init__(self, root: str,
                 script_sets: Sequence[Mapping[str, List[Command]]],
                 tile_tags: Mapping[str, str], pal_tags: Mapping[str, str],
                 c_texts: Iterable[str]):
        self._root = root
        _edges, self._label_tags = _edges_and_tags(script_sets, tile_tags, pal_tags)
        self._templates: Dict[str, Set[str]] = {}   # template / array -> its tags
        self._code: Dict[str, Set[str]] = {}        # other function / data -> tags
        for text in c_texts:
            for name, body in _c_bodies(text):
                named = set(_TAG_TOKEN_RE.findall(body))
                if name in _REGISTRIES or len(named) >= _REGISTRY_MIN_TAGS:
                    continue
                tpl = set(_C_TEMPLATE_TAG_RE.findall(body))
                if tpl:
                    self._templates.setdefault(name, set()).update(tpl)
                rest = named - tpl
                if rest:
                    self._code.setdefault(name, set()).update(rest)
        self._other_src: Optional[Dict[str, List[str]]] = None

    def _other_sources(self) -> Dict[str, List[str]]:
        """``{ANIM_TAG_*: [relative path]}`` over the project's C files outside
        the animation system, read once."""
        if self._other_src is None:
            self._other_src = {}
            src = os.path.join(self._root, "src")
            for d, subs, files in os.walk(src):
                subs.sort()
                for n in sorted(files):
                    if not n.endswith(".c") or n.startswith("battle_anim"):
                        continue
                    path = os.path.join(d, n)
                    try:
                        with open(path, encoding="utf-8", errors="replace") as f:
                            text = f.read()
                    except OSError:
                        continue
                    if "ANIM_TAG_" not in text:
                        continue
                    text = _C_COMMENT_RE.sub(" ", text)
                    rel = os.path.relpath(path, self._root).replace(os.sep, "/")
                    for tag in set(_TAG_TOKEN_RE.findall(text)):
                        self._other_src.setdefault(tag, []).append(rel)
        return self._other_src

    def reasons(self, tag: str) -> List[str]:
        """One plain sentence per place the project names *tag* without any
        animation using it; a single "only registered" sentence when nothing
        names it at all."""
        out: List[str] = []
        labels = sorted(l for l, t in self._label_tags.items() if tag in t)
        if labels:
            out.append("It appears only in animation scripts that nothing plays: "
                       + _name_list(labels) + ".")
        tpls = sorted(n for n, t in self._templates.items() if tag in t)
        if tpls:
            out.append("It is the picture or colours of sprite templates that no "
                       "animation creates: " + _name_list(tpls) + ".")
        code = sorted(n for n, t in self._code.items() if tag in t)
        if code:
            out.append("It is named in battle animation code that no animation "
                       "reaches: " + _name_list(code) + ". That code may borrow "
                       "only its colour slot, or show it outside move animations.")
        files = self._other_sources().get(tag, [])
        if files:
            out.append("Other game code names it, and may show it outside "
                       "animations: " + _name_list(files) + ".")
        if not out:
            out.append("Nothing in the animation scripts or the game's code uses "
                       "it. It is only registered: a picture no animation loads.")
        return out


def project_unused_explainer(root: str,
                             main_scripts: Mapping[str, List[Command]],
                             main_text: str,
                             tile_tags: Mapping[str, str],
                             pal_tags: Mapping[str, str]) -> UnusedExplainer:
    """An :class:`UnusedExplainer` for the open project, from the same sources
    as :func:`project_sprite_usage`.  Read-only."""
    from core.battle_anim_data import _battle_anim_source_texts
    sets: List[Mapping[str, List[Command]]] = [main_scripts]
    for _rel, text in included_script_texts(root, main_text):
        sets.append(parse_scripts_text(text))
    return UnusedExplainer(root, sets, tile_tags, pal_tags,
                           _battle_anim_source_texts(root))


def usage_summary(uses: Optional[List[AnimUse]]) -> str:
    """The heading line above the list."""
    if not uses:
        return "No move or other battle animation uses this sprite."
    moves = sum(1 for u in uses if u.category == CAT_MOVE)
    other = len(uses) - moves
    parts = []
    if moves:
        parts.append(f"{moves} move{'s' if moves != 1 else ''}")
    if other:
        parts.append(f"{other} other animation{'s' if other != 1 else ''}")
    return "Used by " + " and ".join(parts) + ". Double-click one to open it."
