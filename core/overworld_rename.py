"""Rename an overworld sprite, or a whole set of them, without touching
anything else that happens to share the word.

An overworld is not one name. ``OBJ_EVENT_GFX_PIKACHU`` is what maps use; the
game also has an info block, a frame table, a picture, sometimes a palette and
palette tag, and the files behind them. All of those names start with a prefix
that only overworlds use, so they can be changed exactly, and the creature, its
cry, trainers and dialogue are never candidates.

SHARED ART. A picture, frame table or palette may be used by several
overworlds. That is safe because a name is never changed for one user and kept
for another: the name AND EVERY MENTION of it change together, so everyone who
used the old name uses the new one.

SETS. A player sprite is a dozen overworlds (``RED_NORMAL``, ``RED_BIKE``...).
``scope='set'`` renames the leading word(s) in every name of the set, its art
included, even art no overworld constant is named after.

Nothing is written by :func:`build_plan`. :func:`apply_plan` writes everything
or, when any step fails, puts everything back.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

GFX = 'OBJ_EVENT_GFX_'
PAL_TAG = 'OBJ_EVENT_PAL_TAG_'
# The C names, all defined under src/data/object_events/.
_SYMBOLS = ('gObjectEventGraphicsInfo_', 'sPicTable_', 'gObjectEventPic_',
            'gObjectEventPal_')
_ART_DIR = 'graphics/object_events'
# The user's own saved templates: changed only when the user agrees.
TEMPLATES = 'eventide_page_templates.json'

# Folders that can name an overworld. sound/ cannot, and is never opened.
_SCAN_DIRS = ('src', 'include', 'data', 'asm')
_SCAN_EXT = ('.c', '.h', '.inc', '.s', '.json', '.txt', '.pory')
_ROOT_EXT = ('.mk', '.cfg', '.json', '.ld', '.txt')
_SKIP_FILES = frozenset({'src/data/rename_history.json'})

_IDENT = re.compile(rb'[A-Za-z_][A-Za-z0-9_]*')
_UPPER_WORD = re.compile(r'[A-Za-z]+|\d+')
_CAMEL_WORD = re.compile(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+')


@dataclass(frozen=True)
class Rename:
    """*old* and *new* are constant suffixes: ``RED_BIKE``, or the leading
    words ``RED`` when *whole_set* is on."""
    old: str
    new: str
    whole_set: bool = False


@dataclass
class Plan:
    names: Dict[str, str] = field(default_factory=dict)
    files: List[Tuple[str, str]] = field(default_factory=list)
    # rel path -> (bytes now, bytes after, how many places)
    edits: Dict[str, Tuple[bytes, bytes, int]] = field(default_factory=dict)
    overworlds: List[str] = field(default_factory=list)
    kept: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)
    template_places: int = 0

    @property
    def maps(self) -> List[str]:
        return sorted(p.split('/')[2] for p in self.edits
                      if p.startswith('data/maps/') and p.endswith('/map.json'))


def clean_name(text: str) -> str:
    """What the user typed, as a constant suffix: ``Hero link`` ->
    ``HERO_LINK``. Returns '' when nothing usable is left."""
    out = re.sub(r'[^A-Za-z0-9]+', '_', text).strip('_').upper()
    return out if re.fullmatch(r'[A-Z][A-Z0-9_]*', out) else ''


def _joined(text: str) -> str:
    return re.sub(r'[^a-z0-9]', '', text.lower())


def _span(name: str, word_re, stem: str, whole_set: bool,
          anywhere: bool = False) -> Optional[Tuple[int, int]]:
    """Where *stem* sits in *name*, only ever on word boundaries, or None."""
    words = list(word_re.finditer(name))
    want = _joined(stem)
    for i in range(len(words) if anywhere else min(1, len(words))):
        got = ''
        for j in range(i, len(words)):
            got += words[j].group(0).lower()
            if got == want and (whole_set or anywhere or j == len(words) - 1):
                return words[i].start(), words[j].end()
            if len(got) >= len(want):
                break
    return None


def _camel(upper: str) -> str:
    return ''.join(w.capitalize() for w in upper.split('_') if w)


def set_choices(gfx_const: str, all_consts: Iterable[str]
                ) -> List[Tuple[str, List[str]]]:
    """The sets *gfx_const* belongs to: ``[(leading words, members)]``,
    shortest first, only where at least two overworlds share them."""
    words = gfx_const[len(GFX):].split('_')
    consts = list(all_consts)
    out: List[Tuple[str, List[str]]] = []
    for n in range(1, len(words) + 1):
        stem = '_'.join(words[:n])
        members = sorted(c for c in consts
                         if c == GFX + stem or c.startswith(GFX + stem + '_'))
        if len(members) > 1:
            out.append((stem, members))
    return out


def _read(root: str) -> Dict[str, bytes]:
    paths: List[str] = []
    for d in _SCAN_DIRS:
        for base, _dirs, files in os.walk(os.path.join(root, d)):
            paths += [os.path.join(base, f) for f in files
                      if f.lower().endswith(_SCAN_EXT)]
    for f in os.listdir(root):
        p = os.path.join(root, f)
        if os.path.isfile(p) and (f == 'Makefile'
                                  or f.lower().endswith(_ROOT_EXT)):
            paths.append(p)
    out = {}
    for p in paths:
        rel = os.path.relpath(p, root).replace(os.sep, '/')
        if rel not in _SKIP_FILES:
            with open(p, 'rb') as fh:
                out[rel] = fh.read()
    return out


def _art_files(root: str) -> List[str]:
    out = []
    for base, _dirs, files in os.walk(os.path.join(root, *_ART_DIR.split('/'))):
        out += [os.path.relpath(os.path.join(base, f), root).replace(os.sep, '/')
                for f in files]
    return sorted(out)


def _infos(texts: Dict[str, bytes]) -> Tuple[Dict[str, str], Dict[str, dict]]:
    """``{gfx const: info symbol}`` and ``{info symbol: {tag, table}}``."""
    blob = '\n'.join(v.decode('utf-8', 'replace') for k, v in texts.items()
                     if k.startswith('src/data/object_events/'))
    owner = dict(re.findall(
        r'\[\s*(' + GFX + r'\w+)\s*\]\s*=\s*&\s*(\w+)', blob))
    info = {}
    for m in re.finditer(r'ObjectEventGraphicsInfo\s+(\w+)\s*=\s*\{(.*?)\n\};',
                         blob, re.S):
        tag = re.search(r'\.paletteTag\s*=\s*(\w+)', m.group(2))
        table = re.search(r'\.images\s*=\s*(\w+)', m.group(2))
        info[m.group(1)] = {'tag': tag.group(1) if tag else '',
                            'table': table.group(1) if table else ''}
    return owner, info


def _path_patterns(texts: Dict[str, bytes], moved: Dict[str, str]):
    """``(pattern, {found: replacement})`` for every way a moved picture or
    palette is written: its full path, or ``$(VAR)/rest`` in a makefile."""
    table: Dict[bytes, bytes] = {}
    for old, new in moved.items():
        table[old.encode()] = new.encode()
    for rel, data in texts.items():
        if not (rel.endswith('.mk') or rel == 'Makefile'):
            continue
        for var, folder in re.findall(
                rb'^(\w+)\s*[:?]?=\s*([\w./-]+?)/?\s*$', data, re.M):
            for old, new in moved.items():
                o, n = old.encode(), new.encode()
                if o.startswith(folder + b'/'):
                    table[b'$(' + var + b')' + o[len(folder):]] = \
                        b'$(' + var + b')' + n[len(folder):]
    if not table:
        return None, table
    alt = b'|'.join(re.escape(k) for k in sorted(table, key=len, reverse=True))
    return re.compile(rb'(?<![\w/])(?:' + alt + rb')(?=\.)'), table


def build_plan(root: str, renames: List[Rename],
               change_templates: bool = False) -> Plan:
    """Work out every change for *renames* together. Reads only."""
    plan = Plan()
    texts = _read(root)
    words_in = {rel: set(_IDENT.findall(data)) for rel, data in texts.items()}
    idents = {m.decode() for m in set().union(*words_in.values())}
    defined = {m.decode() for rel, found in words_in.items()
               if rel.startswith('src/data/object_events/') for m in found}
    owner, info = _infos(texts)
    art = _art_files(root)
    moved: Dict[str, str] = {}          # path without extensions -> same

    def claim(store: dict, old: str, new: str) -> None:
        if old == new:
            return
        if store.get(old, new) != new:
            plan.problems.append(
                f'{old} would be renamed two different ways. Save one rename '
                'before adding the other.')
        store[old] = new

    for r in renames:
        new = clean_name(r.new)
        if not new:
            plan.problems.append(
                f'“{r.new}” cannot be used as a name. Use letters, numbers '
                'and spaces, starting with a letter.')
            continue
        members = [i for i in idents if i.startswith(GFX) and _span(
            i[len(GFX):], _UPPER_WORD, r.old, r.whole_set)]
        if not members:
            plan.problems.append(
                f'No overworld called {r.old} was found in the project.')
            continue
        plan.overworlds += sorted(members)
        used_tags = {info.get(owner.get(m, ''), {}).get('tag', '')
                     for m in members}
        for name in idents:
            if name.startswith(GFX):
                prefix, words, text = GFX, _UPPER_WORD, new
            elif name.startswith(PAL_TAG):
                prefix, words, text = PAL_TAG, _UPPER_WORD, new
            else:
                prefix = next((p for p in _SYMBOLS if name.startswith(p)), '')
                if not prefix or name not in defined:
                    continue
                words, text = _CAMEL_WORD, _camel(new)
            tail = name[len(prefix):]
            at = _span(tail, words, r.old, r.whole_set)
            if at is None and prefix == PAL_TAG and r.whole_set and any(
                    t and (name == t or name.startswith(t + '_'))
                    for t in used_tags):
                # The set's own palette tag can carry the word further in
                # (PLAYER_RED, PLAYER_RED_REFLECTION).
                at = _span(tail, words, r.old, True, anywhere=True)
            if at:
                claim(plan.names, name,
                      prefix + tail[:at[0]] + text + tail[at[1]:])
        for path in art:
            folder, base = path.rsplit('/', 1)
            slug = base.split('.', 1)[0]
            at = _span(slug, _UPPER_WORD, r.old, r.whole_set)
            if at:
                claim(moved, f'{folder}/{slug}',
                      f'{folder}/{slug[:at[0]]}{new.lower()}{slug[at[1]:]}')
        # What these overworlds use that is named after something else.
        for m in members:
            got = info.get(owner.get(m, ''), {})
            for what, n in (('palette', got.get('tag', '')),
                            ('frame table', got.get('table', ''))):
                if n and n not in plan.names:
                    plan.kept.append(f'{n} ({what} used by {m})')

    # ── refuse anything that would collide ───────────────────────────────
    taken: Dict[str, str] = {}
    for old, new in sorted(plan.names.items()):
        if new in idents:
            plan.problems.append(f'{new} already exists in the project.')
        elif new in taken:
            plan.problems.append(
                f'{old} and {taken[new]} would both become {new}.')
        taken[new] = old
    have = {p.lower() for p in art}
    seen: set = set()
    for path in art:
        folder, base = path.rsplit('/', 1)
        slug, dot, ext = base.partition('.')
        target = moved.get(f'{folder}/{slug}')
        if not target:
            continue
        new_path = target + dot + ext
        if new_path.lower() in have or new_path.lower() in seen:
            plan.problems.append(f'The file {new_path} already exists.')
        seen.add(new_path.lower())
        plan.files.append((path, new_path))

    # ── the new text of every file ───────────────────────────────────────
    table = {k.encode(): v.encode() for k, v in plan.names.items()}
    path_re, paths = _path_patterns(texts, moved)
    for rel, data in texts.items():
        # Rewriting a file word by word is slow; most files name none of it.
        if table.keys().isdisjoint(words_in[rel]) \
                and not any(p in data for p in paths):
            continue
        count = 0

        def ident(m):
            nonlocal count
            new = table.get(m.group(0))
            if new is None:
                return m.group(0)
            count += 1
            return new

        def path(m):
            nonlocal count
            count += 1
            return paths[m.group(0)]

        out = _IDENT.sub(ident, data)
        if path_re is not None:
            out = path_re.sub(path, out)
        if not count:
            continue
        if rel == TEMPLATES:
            plan.template_places = count
            if not change_templates:
                continue
        plan.edits[rel] = (data, out, count)

    # Script names that only LOOK like the overworld are the user's labels.
    for r in renames:
        for name in sorted(i for i in idents if '_EventScript_' in i):
            tail = name.split('_EventScript_', 1)[1]
            if _span(tail, _CAMEL_WORD, r.old, r.whole_set):
                plan.kept.append(f'{name} (a script’s own name)')
    plan.kept = sorted(set(plan.kept))
    plan.problems = list(dict.fromkeys(plan.problems))
    return plan


def _write(path: str, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.ow_rename_')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def apply_plan(root: str, plan: Plan) -> None:
    """Write *plan*. Raises on any failure, after putting back everything
    already changed, so the project is never left half renamed."""
    if plan.problems:
        raise ValueError(' '.join(plan.problems))

    def full(rel: str) -> str:
        return os.path.join(root, *rel.split('/'))

    for rel, (before, _after, _n) in plan.edits.items():
        with open(full(rel), 'rb') as fh:
            if fh.read() != before:
                raise RuntimeError(
                    f'{rel} changed while the rename was being prepared.')
    moved: List[Tuple[str, str]] = []
    written: List[str] = []
    try:
        for old, new in plan.files:
            os.rename(full(old), full(new))
            moved.append((old, new))
        for rel, (_before, after, _n) in plan.edits.items():
            _write(full(rel), after)
            written.append(rel)
    except BaseException:
        for rel in written:
            _write(full(rel), plan.edits[rel][0])
        for old, new in reversed(moved):
            os.rename(full(new), full(old))
        raise
