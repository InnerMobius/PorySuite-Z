"""The option lists a project's `multichoice` command can show.

A `multichoice x, y, LIST, cancel` box shows one of the lists the GAME defines
in C (`sMultichoiceLists` in `src/script_menu.c`), so the editor cannot offer a
list by name alone: the user needs to see the options, and each option needs
its own branch. This module reads them out of the open project's own source —
nothing is listed here, so a project's own lists show up like vanilla ones.

    read_multichoice_lists(root) -> {"MULTICHOICE_YES_NO": ["YES", "NO"], ...}

Reading is cached per project and re-read when one of the source files
changes. `add_multichoice_menu` is the one writer: it adds a menu with the
user's own option words, when the user asks for one.
"""
from __future__ import annotations

import re
from pathlib import Path

_DEFINE_RE = re.compile(r'^\s*#define\s+(MULTICHOICE_\w+)\s+(\S+)', re.M)
_ARRAY_RE = re.compile(
    r'struct\s+MenuAction\s+(\w+)\s*\[\s*\]\s*=\s*\{(.*?)\}\s*;', re.S)
_ENTRY_RE = re.compile(r'\{\s*([A-Za-z_]\w*)')
_TABLE_RE = re.compile(
    r'sMultichoiceLists\s*\[\s*\]\s*=\s*\{(.*?)\}\s*;', re.S)
_TABLE_ROW_RE = re.compile(
    r'\[\s*(MULTICHOICE_\w+)\s*\]\s*=\s*MULTICHOICE\(\s*(\w+)\s*\)')
_STRING_RE = re.compile(
    r'\bu8\s+(\w+)\s*\[\s*\]\s*=\s*_\(\s*((?:"(?:[^"\\]|\\.)*"\s*)+)\)', re.S)
_PIECE_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_CTRL_RE = re.compile(r'\{[^}]*\}')

_CACHE: dict[str, tuple[tuple, dict[str, list[str]]]] = {}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''


def _strip_comments(src: str) -> str:
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    return re.sub(r'//[^\n]*', '', src)


def _display(raw: str) -> str:
    """A C string literal's body as the words the player sees."""
    s = raw.replace('\\n', ' ').replace('\\l', ' ').replace('\\p', ' ')
    s = _CTRL_RE.sub('', s).replace('$', '')
    return ' '.join(s.split())


def _source_files(root: Path) -> list[Path]:
    files = [root / 'src' / 'script_menu.c', root / 'src' / 'strings.c']
    const_dir = root / 'include' / 'constants'
    if const_dir.is_dir():
        files.extend(sorted(const_dir.glob('*.h')))
    return files


def read_multichoice_lists(root) -> dict[str, list[str]]:
    """{list constant: [option text, ...]}, in the order the game shows them.

    An option whose string cannot be found is shown by its symbol name, so
    the branch is still there to fill in. A list missing from the table, or
    a project with no `src/script_menu.c`, gives an empty result — never an
    exception.
    """
    if not root:
        return {}
    root = Path(root)
    files = _source_files(root)
    stamp = []
    for f in files:
        try:
            st = f.stat()
            stamp.append((str(f), st.st_mtime_ns, st.st_size))
        except OSError:
            stamp.append((str(f), None, None))
    key = str(root.resolve()) if root.exists() else str(root)
    hit = _CACHE.get(key)
    if hit and hit[0] == tuple(stamp):
        return hit[1]

    menu_c = _strip_comments(_read(root / 'src' / 'script_menu.c'))
    arrays = {m.group(1): _ENTRY_RE.findall(m.group(2))
              for m in _ARRAY_RE.finditer(menu_c)}
    table: dict[str, str] = {}
    tm = _TABLE_RE.search(menu_c)
    if tm:
        for row in _TABLE_ROW_RE.finditer(tm.group(1)):
            table[row.group(1)] = row.group(2)

    strings: dict[str, str] = {}
    # strings.c is read as-is: stripping `//` there would cut any string
    # that happens to contain two slashes.
    for src in (menu_c, _read(root / 'src' / 'strings.c')):
        for m in _STRING_RE.finditer(src):
            body = ''.join(_PIECE_RE.findall(m.group(2)))
            strings.setdefault(m.group(1), _display(body))

    # Constant order = the order the headers define them, so the picker
    # lists them the way the project numbers them.
    order: list[str] = []
    for f in files:
        if f.suffix == '.h':
            for name, _val in _DEFINE_RE.findall(_read(f)):
                if name not in order:
                    order.append(name)
    for name in table:
        if name not in order:
            order.append(name)

    result: dict[str, list[str]] = {}
    for name in order:
        arr = table.get(name)
        if not arr or arr not in arrays:
            continue
        result[name] = [strings.get(sym) or sym for sym in arrays[arr]]
    _CACHE[key] = (tuple(stamp), result)
    return result


# ═════════════════════════════════════════════════════════════════════════════
# Adding a menu with the user's own option words
# ═════════════════════════════════════════════════════════════════════════════
#
# The game draws a `multichoice` menu from three things in its C source, and a
# new menu needs all three:
#
#   include/constants/menu.h   #define MULTICHOICE_<NAME>   <next free number>
#   src/script_menu.c          the option words + a MenuAction list for them,
#                              and a row in sMultichoiceLists[] tying the
#                              number to the list
#
# The words are written as `static const u8 ...[] = _("...")` strings in
# script_menu.c itself, so strings.c / strings.h stay untouched. Limits come
# from the engine (DrawVerticalMultichoiceMenu): GetMCWindowHeight sizes 1-8
# options only, the menu id is a byte and 255 is MULTICHOICE_NONE, and the
# window is pushed left until it fits 28 tiles, so an option wider than
# MENU_OPTION_MAX_PX cannot be shown whole.

MENU_MAX_OPTIONS = 8
#: (28 tiles - 1 tile of cursor column) * 8 px - the 9 px DrawVertical...
#: adds before rounding: the widest option the window can hold.
MENU_OPTION_MAX_PX = 207
_MENU_ID_LIMIT = 255


class MenuCreateError(Exception):
    """Why a menu could not be added, in words for the user."""


def menu_constant_name(name: str) -> str:
    """'Trade options' -> 'MULTICHOICE_TRADE_OPTIONS' ('' if nothing
    usable)."""
    core = re.sub(r'[^A-Za-z0-9]+', '_', name or '').strip('_').upper()
    if core.startswith('MULTICHOICE_'):
        core = core[len('MULTICHOICE_'):]
    if not core:
        return ''
    if core[0].isdigit():
        core = 'MENU_' + core
    return 'MULTICHOICE_' + core


def _camel(const: str) -> str:
    return ''.join(p.capitalize()
                   for p in const[len('MULTICHOICE_'):].split('_') if p)


def option_problems(options: list, metrics=None) -> list[str]:
    """What is wrong with these option words, one sentence each ([] = fine).

    *metrics* is the project's GbaTextMetrics (core.gba_text_metrics); with it
    the width is measured in real pixels and characters the project's font
    has no code for are caught, since the build would stop on them."""
    probs: list[str] = []
    opts = [o for o in options]
    if not opts:
        probs.append('A menu needs at least one option.')
    if len(opts) > MENU_MAX_OPTIONS:
        probs.append(f'The game shows at most {MENU_MAX_OPTIONS} options in '
                     f'one menu; this has {len(opts)}.')
    for n, o in enumerate(opts, 1):
        if not o.strip():
            probs.append(f'Option {n} is empty.')
            continue
        if any(ch in o for ch in '"\\{}$'):
            probs.append(f'Option {n} ("{o}") uses a character menus cannot '
                         f'hold (" \\ {{ }} $).')
            continue
        if metrics is not None and getattr(metrics, 'exact', False):
            cm = getattr(metrics, 'charmap', {}) or {}
            missing = sorted({ch for ch in o if ch != ' ' and ch not in cm})
            if missing:
                probs.append(f'Option {n} ("{o}") uses '
                             f'{" ".join(missing)}, which the game\'s font '
                             f'has no letter for.')
                continue
        if metrics is not None:
            px = metrics.width_px(o)
            if px > MENU_OPTION_MAX_PX:
                probs.append(f'Option {n} ("{o}") is {px} pixels wide; a '
                             f'menu fits {MENU_OPTION_MAX_PX}.')
    return probs


def _newline_of(raw: str) -> str:
    return '\r\n' if '\r\n' in raw else '\n'


def plan_new_menu(root, name: str, options: list, metrics=None) -> dict:
    """Work out every edit for a new menu without writing anything.

    Returns {'constant', 'value', 'files': {path: new_text}}. Raises
    MenuCreateError with a plain-English reason when the project's files do
    not have the shape this needs, or the input is not usable."""
    root = Path(root)
    const = menu_constant_name(name)
    if not const:
        raise MenuCreateError('Give the menu a name (letters and numbers).')
    probs = option_problems(options, metrics)
    if probs:
        raise MenuCreateError('\n'.join(probs))

    h_path = root / 'include' / 'constants' / 'menu.h'
    c_path = root / 'src' / 'script_menu.c'
    if not h_path.is_file() or not c_path.is_file():
        raise MenuCreateError(
            'This project has no include/constants/menu.h or '
            'src/script_menu.c, so EVENTide does not know where its menus '
            'live.')
    h_raw = h_path.read_bytes().decode('utf-8')
    c_raw = c_path.read_bytes().decode('utf-8')
    h_nl, c_nl = _newline_of(h_raw), _newline_of(c_raw)
    h_txt, c_txt = h_raw.replace('\r\n', '\n'), c_raw.replace('\r\n', '\n')

    # ── the number ──
    defines = list(re.finditer(
        r'^#define[ \t]+(MULTICHOICE_\w+)[ \t]+(\w+)[ \t]*'
        r'(?://[^\n]*|/\*[^\n]*?\*/[ \t]*)?$', h_txt, re.M))
    names = {m.group(1) for m in defines}
    if const in names or re.search(rf'\b{const}\b', c_txt):
        raise MenuCreateError(f'{const} already exists in the project. '
                              f'Pick another name.')
    values: dict[int, str] = {}
    last_real = None
    for m in defines:
        try:
            v = int(m.group(2), 0)
        except ValueError:
            continue
        values[v] = m.group(1)
        if v < _MENU_ID_LIMIT:
            last_real = m
    if last_real is None:
        raise MenuCreateError('No numbered MULTICHOICE_ menus were found in '
                              'include/constants/menu.h.')
    value = max(v for v in values if v < _MENU_ID_LIMIT) + 1
    if value >= _MENU_ID_LIMIT:
        raise MenuCreateError('The project already uses every menu number '
                              f'below {_MENU_ID_LIMIT}.')
    prev_line = last_real.group(0)
    head = f'#define {const}'
    width = max(len(prev_line) - len(str(value)), len(head) + 1)
    new_define = head.ljust(width) + str(value)
    at = last_real.end()
    h_new = h_txt[:at] + '\n' + new_define + h_txt[at:]

    # ── the list and its row ──
    table = re.search(
        r'^static const struct MultichoiceListStruct sMultichoiceLists'
        r'\s*\[\s*\]\s*=\s*\{\n(.*?)^\};', c_txt, re.M | re.S)
    if not table:
        raise MenuCreateError('src/script_menu.c has no sMultichoiceLists '
                              'table in the expected shape.')
    rows = list(re.finditer(r'^([ \t]*)\[\s*MULTICHOICE_\w+\s*\]([ \t]*)=',
                            table.group(1), re.M))
    if not rows:
        raise MenuCreateError('The sMultichoiceLists table uses a layout '
                              'EVENTide does not recognise '
                              '([MULTICHOICE_X] = MULTICHOICE(list)).')
    camel = _camel(const)
    arr = f'sMultichoiceList_{camel}'
    if re.search(rf'\b{arr}\b', c_txt):
        raise MenuCreateError(f'{arr} already exists in src/script_menu.c.')
    last_row = rows[-1]
    indent = last_row.group(1)
    eq_col = len(last_row.group(0)) - 1
    key = f'{indent}[{const}]'
    row = key.ljust(max(eq_col, len(key) + 1)) + f'= MULTICHOICE({arr}),'
    block = [f'// Added by EVENTide: {const}']
    texts = []
    for n, word in enumerate(options):
        sym = f'sText_{camel}_{n + 1}'
        texts.append(sym)
        block.append(f'static const u8 {sym}[] = _("{word}");')
    block.append(f'static const struct MenuAction {arr}[] = {{')
    block.extend(f'    {{ {sym} }},' for sym in texts)
    block.append('};')
    tstart = table.start()
    body_end = table.end() - 2           # position of the closing `};`
    body = c_txt[table.start(1):body_end]
    if body.strip() and not body.rstrip().endswith(','):
        body = body.rstrip() + ',\n'    # the old last row needs its comma
    elif body and not body.endswith('\n'):
        body += '\n'
    c_new = (c_txt[:tstart] + '\n'.join(block) + '\n\n'
             + c_txt[tstart:table.start(1)] + body + row + '\n'
             + c_txt[body_end:])
    return {'constant': const, 'value': value,
            'files': {h_path: h_new.replace('\n', h_nl),
                      c_path: c_new.replace('\n', c_nl)}}


def add_multichoice_menu(root, name: str, options: list,
                         metrics=None) -> str:
    """Add a menu to the project and return its MULTICHOICE_ constant.

    Both files are written or neither: a failure on the second puts the first
    back exactly as it was."""
    from eventide.backend.eventide_utils import write_file_atomically
    plan = plan_new_menu(root, name, options, metrics)
    written: list = []
    try:
        for path, text in plan['files'].items():
            before = path.read_bytes()
            write_file_atomically(path, text, newline='')
            written.append((path, before))
    except BaseException:
        for path, before in written:
            try:
                path.write_bytes(before)
            except OSError:
                pass
        raise
    _CACHE.pop(str(Path(root).resolve()), None)
    return plan['constant']


# ── Picking a menu from the words the user typed ─────────────────────────────
# The Show Choices dialog asks for the answers, not for a menu: the editor
# finds the project's menu that already says exactly those words, or names
# and adds a new one. Nobody should have to know what a MULTICHOICE_ constant
# is to give an NPC two answers.

#: GetMCWindowHeight: window height in tiles for 1-8 options.
_MC_WINDOW_HEIGHT = {1: 2, 2: 4, 3: 6, 4: 7, 5: 9, 6: 11, 7: 13, 8: 14}
#: Top tile row of the dialogue box's frame; a menu kept above it never
#: covers the question.
_MESSAGE_BOX_TOP = 14
_SCREEN_TILES_WIDE = 28
_NAME_MAX = 40


def find_menu_with_options(lists: dict, options: list) -> str:
    """The first menu in *lists* ({constant: words}) whose options are
    exactly *options*, same spelling, same order ('' if there is none).

    Case counts: the game prints the words as they are written."""
    want = [str(o).strip() for o in options]
    if not want:
        return ''
    for const, opts in lists.items():
        if [str(o).strip() for o in opts] == want:
            return const
    return ''


def auto_menu_constant(options: list, taken) -> str:
    """A MULTICHOICE_ constant for a new menu, made from its own words
    ('Buy', 'Sell' -> MULTICHOICE_BUY_SELL) and not in
    *taken*. Long names are cut at a word; a clash gets _2, _3, ..."""
    core = menu_constant_name('_'.join(str(o) for o in options))
    core = core[len('MULTICHOICE_'):] if core else 'MENU'
    if len(core) > _NAME_MAX:
        cut = core[:_NAME_MAX]
        core = cut.rsplit('_', 1)[0] if '_' in cut else cut
    base = 'MULTICHOICE_' + core
    taken = set(taken or ())
    const, n = base, 1
    while const in taken:
        n += 1
        const = f'{base}_{n}'
    return const


def menu_width_tiles(options: list, metrics=None) -> int:
    """The menu window's width in tiles, worked out the engine's way."""
    if metrics is not None:
        px = max((metrics.width_px(str(o)) for o in options), default=0)
    else:
        px = max((len(str(o)) for o in options), default=0) * 6
    return (px + 9) // 8 + 1


def default_menu_position(options: list, metrics=None) -> tuple[int, int]:
    """Where a menu goes when the user has not said: against the right edge
    of the screen, its bottom just above the dialogue box, so the question
    stays readable while the player chooses (where the game's own Yes/No
    box sits)."""
    count = max(1, min(len(options), MENU_MAX_OPTIONS))
    x = max(0, _SCREEN_TILES_WIDE - menu_width_tiles(options, metrics))
    # the frame adds a tile above and below the window
    y = max(0, _MESSAGE_BOX_TOP - 2 - _MC_WINDOW_HEIGHT[count])
    return x, y
