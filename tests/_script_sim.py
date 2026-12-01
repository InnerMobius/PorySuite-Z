"""A small control-flow simulator for pokefirered event scripts.

WHY. A script file can be perfectly valid text and still do the wrong
thing: a one-time gift handed out forever because the line that checked
"already given" is gone. Comparing text cannot see that, and neither can a
successful ROM build. This walks a script the way the game's script engine
does — entry label, flags, variables, jumps, calls — and reports WHAT
HAPPENS: which messages show, which flags are set, which items are given,
which tiles are changed, where it ends.

It reads the real source files (``data/event_scripts.s`` and everything it
``.include``s), so a run follows a jump into whichever file owns the
target, exactly as the assembled game would.

WHAT IT MODELS: ``goto``/``call``/``return``/``end``, every
``goto_if_*``/``call_if_*`` form, ``switch``/``case``, flags and variables
(``setflag``, ``clearflag``, ``setvar``, ``copyvar``, ``addvar``,
``subvar``), yes/no and multiple-choice answers supplied by the scenario,
``specialvar`` results and the variables a ``special`` leaves behind,
both supplied by the scenario, and ``giveitem``.
Everything else (movement, sound, graphics) is recorded in the trace as
having happened and otherwise treated as a no-op.

WHAT IT IS NOT: the game. It does not run C. A ``special`` does nothing
here beyond appearing in the trace, and a ``specialvar`` returns only what
the scenario tells it to. Results are statements about SCRIPT FLOW.
"""
from __future__ import annotations

import os
import re

_LABEL_RE = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)(::?)\s*(.*)$')
_INCLUDE_RE = re.compile(r'^\s*\.include\s+"([^"]+)"')
_DEFINE_RE = re.compile(r'^\s*#define\s+([A-Za-z_][A-Za-z0-9_]*)\s+(.+?)\s*$')

_COMPARES = {
    'eq': lambda a, b: a == b, 'ne': lambda a, b: a != b,
    'lt': lambda a, b: a < b, 'le': lambda a, b: a <= b,
    'gt': lambda a, b: a > b, 'ge': lambda a, b: a >= b,
}


def _strip_comment(line: str) -> str:
    out, quoted = [], False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        if ch == '@' and not quoted:
            break
        out.append(ch)
    return ''.join(out).rstrip()


def _split_args(text: str) -> list:
    args, depth, quoted, cur = [], 0, False, []
    for ch in text:
        if ch == '"':
            quoted = not quoted
        if not quoted:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
            elif ch == ',' and depth == 0:
                args.append(''.join(cur).strip())
                cur = []
                continue
        cur.append(ch)
    tail = ''.join(cur).strip()
    if tail:
        args.append(tail)
    return args


class Program:
    """Every instruction of a project's scripts, in assembly order."""

    def __init__(self):
        self.code: list = []          # (op, args, file, line_no)
        self.labels: dict = {}        # name -> index into code
        self.label_files: dict = {}   # name -> file
        self.duplicates: list = []
        self.files: list = []
        self.missing_includes: list = []
        #: `.equ`/`.set` name -> value text (assembler aliases).
        self.aliases: dict = {}
        #: normalised path -> text to use INSTEAD of the file on disk, so a
        #: proposed change can be simulated without writing it anywhere.
        self.overrides: dict = {}

    def add_text(self, text: str, file: str = '<text>') -> None:
        self.files.append(file)
        for no, raw in enumerate(text.splitlines(), 1):
            line = _strip_comment(raw)
            if not line.strip():
                continue
            m = _LABEL_RE.match(line)
            if m and (m.group(2) == '::' or not m.group(3)
                      or m.group(2) == ':'):
                name = m.group(1)
                if name in self.labels:
                    self.duplicates.append((name, file, no))
                else:
                    self.labels[name] = len(self.code)
                    self.label_files[name] = file
                line = m.group(3)
                if not line.strip():
                    continue
            stripped = line.strip()
            parts = stripped.split(None, 1)
            op = parts[0]
            args = _split_args(parts[1]) if len(parts) > 1 else []
            if op in ('.equ', '.set') and len(args) == 2:
                # `.equ GAVE_PROFILE, VAR_TEMP_1`: an assembler alias. Not an
                # instruction; every later use of the name means the value.
                self.aliases[args[0]] = args[1]
                continue
            self.code.append((op, args, file, no))

    def add_file(self, path: str, root: str | None = None,
                 follow_includes: bool = True, _seen=None) -> None:
        _seen = _seen if _seen is not None else set()
        key = os.path.normcase(os.path.abspath(path))
        if key in _seen:
            return
        _seen.add(key)
        if key in self.overrides:
            text = self.overrides[key]
        else:
            try:
                with open(path, encoding='utf-8', errors='replace') as fh:
                    text = fh.read()
            except OSError:
                self.missing_includes.append(path)
                return
        if not follow_includes:
            self.add_text(text, path)
            return
        # Includes are honoured in place, so label order matches assembly.
        chunk: list = []
        base = root or os.path.dirname(path)
        start = 1
        for no, raw in enumerate(text.splitlines(), 1):
            m = _INCLUDE_RE.match(_strip_comment(raw))
            if not m:
                chunk.append(raw)
                continue
            if chunk:
                self._add_chunk(chunk, path, start)
            chunk, start = [], no + 1
            inc = os.path.join(base, m.group(1).replace('/', os.sep))
            self.add_file(inc, root=base, _seen=_seen)
        if chunk:
            self._add_chunk(chunk, path, start)

    def _add_chunk(self, lines, path, start):
        # Keep real line numbers by padding.
        self.add_text('\n' * (start - 1) + '\n'.join(lines), path)


def load_project(root: str, overrides: dict | None = None) -> Program:
    """The whole assembled script program of the project at *root*.

    *overrides* maps a file path to replacement text: that file is read
    from the mapping instead of from disk. Nothing is ever written."""
    prog = Program()
    for path, text in (overrides or {}).items():
        prog.overrides[os.path.normcase(os.path.abspath(path))] = text
    prog.add_file(os.path.join(root, 'data', 'event_scripts.s'), root=root)
    return prog


def load_constants(root: str) -> dict:
    """``#define NAME value`` from the project's constants headers, with
    simple integer expressions evaluated. Unresolvable ones are left out."""
    raw: dict = {}
    for sub in ('include/constants', 'include'):
        d = os.path.join(root, *sub.split('/'))
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith('.h'):
                continue
            try:
                with open(os.path.join(d, name), encoding='utf-8',
                          errors='replace') as fh:
                    for line in fh:
                        line = line.split('//')[0]
                        m = _DEFINE_RE.match(line)
                        if m and m.group(1) not in raw:
                            raw[m.group(1)] = m.group(2)
            except OSError:
                continue
    out: dict = {}

    def resolve(name, depth=0):
        if name in out:
            return out[name]
        if name not in raw or depth > 24:
            return None
        expr = raw[name]
        tokens = re.findall(r'[A-Za-z_][A-Za-z0-9_]*', expr)
        env = {}
        for t in tokens:
            if t in ('TRUE', 'FALSE') and t not in raw:
                env[t] = 1 if t == 'TRUE' else 0
                continue
            v = resolve(t, depth + 1)
            if v is None:
                return None
            env[t] = v
        if not re.fullmatch(r'[\sA-Za-z0-9_+\-*/()<>|&~xX]+', expr):
            return None
        try:
            val = eval(expr, {'__builtins__': {}}, env)  # noqa: S307
        except Exception:
            return None
        if isinstance(val, bool):
            val = int(val)
        if not isinstance(val, int):
            return None
        out[name] = val
        return val

    for name in list(raw):
        resolve(name)
    out.setdefault('TRUE', 1)
    out.setdefault('FALSE', 0)
    out.setdefault('YES', 1)
    out.setdefault('NO', 0)
    return out


class SimError(Exception):
    pass


class Run:
    """One walk through a script."""

    def __init__(self, program: Program, constants: dict | None = None, *,
                 flags=(), variables: dict | None = None,
                 answers=(), specialvars: dict | None = None,
                 specials: dict | None = None,
                 bag_full: bool = False, max_steps: int = 20000):
        self.p = program
        self.c = dict(constants or {})
        self.flags = set(flags)
        self.vars = dict(variables or {})
        self.answers = list(answers)
        self.specialvars = {k: (list(v) if isinstance(v, (list, tuple))
                                else [v])
                            for k, v in (specialvars or {}).items()}
        #: special name -> {variable: value} it leaves behind (the C side
        #: of e.g. a party-menu choice), supplied by the scenario.
        self.specials = dict(specials or {})
        self.bag_full = bag_full
        self.max_steps = max_steps
        self.trace: list = []
        self.visited: list = []       # labels entered, in order
        self.ended_by = None

    # ── values ──
    def name(self, token) -> str:
        """*token* with assembler aliases (``.equ``) followed."""
        t = str(token).strip()
        for _ in range(16):
            if t not in self.p.aliases:
                break
            t = str(self.p.aliases[t]).strip()
        return t

    def value(self, token):
        t = self.name(token)
        if t in self.vars:
            return self.value_of_var(t)
        if t.startswith('VAR_') and t not in self.c:
            return self.value_of_var(t)
        if t in self.c:
            return self.c[t]
        try:
            return int(t, 0)
        except ValueError:
            return t                    # symbolic: equal only to itself

    def value_of_var(self, name):
        v = self.vars.get(name, 0)
        if isinstance(v, str):
            return self.c.get(v, v) if not v.lstrip('-').isdigit() else int(v)
        return v

    def _cmp(self, kind, a, b) -> bool:
        x, y = self.value(a), self.value(b)
        if kind in ('eq', 'ne'):
            return _COMPARES[kind](x, y)
        if isinstance(x, int) and isinstance(y, int):
            return _COMPARES[kind](x, y)
        raise SimError(f'cannot order {a!r}={x!r} and {b!r}={y!r}')

    def _next_answer(self, what):
        if not self.answers:
            raise SimError(f'the scenario gave no answer for {what}')
        return self.answers.pop(0)

    # ── the walk ──
    def run(self, entry: str) -> 'Run':
        if entry not in self.p.labels:
            raise SimError(f'no such script: {entry}')
        pc = self.p.labels[entry]
        index_to_labels: dict = {}
        for name, idx in self.p.labels.items():
            index_to_labels.setdefault(idx, []).append(name)
        stack: list = []
        switch_var = None
        steps = 0

        def jump(label):
            if label not in self.p.labels:
                raise SimError(f'jump to undefined label {label}')
            return self.p.labels[label]

        while True:
            steps += 1
            if steps > self.max_steps:
                raise SimError('script did not finish (loop?)')
            if pc >= len(self.p.code):
                raise SimError('ran off the end of the program')
            for name in index_to_labels.get(pc, ()):
                self.visited.append(name)
            op, args, _file, _no = self.p.code[pc]
            pc += 1
            if op == 'end':
                self.ended_by = 'end'
                return self
            if op == 'return':
                if not stack:
                    self.ended_by = 'return'
                    return self
                pc = stack.pop()
                continue
            if op == 'goto':
                pc = jump(args[0])
                continue
            if op == 'call':
                stack.append(pc)
                pc = jump(args[0])
                continue
            m = re.fullmatch(r'(goto|call)_if_(set|unset)', op)
            if m:
                hit = (self.name(args[0]) in self.flags) == (m.group(2) == 'set')
                if hit:
                    if m.group(1) == 'call':
                        stack.append(pc)
                    pc = jump(args[1])
                continue
            m = re.fullmatch(r'(goto|call)_if_(eq|ne|lt|le|gt|ge)', op)
            if m:
                if self._cmp(m.group(2), args[0], args[1]):
                    if m.group(1) == 'call':
                        stack.append(pc)
                    pc = jump(args[2])
                continue
            if op == 'switch':
                switch_var = self.name(args[0])
                continue
            if op == 'case':
                if switch_var is not None and self._cmp(
                        'eq', switch_var, args[0]):
                    pc = jump(args[1])
                continue
            if op == 'setflag':
                self.flags.add(self.name(args[0]))
                self.trace.append(('setflag', args[0]))
                continue
            if op == 'clearflag':
                self.flags.discard(self.name(args[0]))
                self.trace.append(('clearflag', args[0]))
                continue
            if op == 'setvar':
                self.vars[self.name(args[0])] = self.value(args[1])
                self.trace.append(('setvar', args[0], args[1]))
                continue
            if op == 'copyvar':
                self.vars[self.name(args[0])] = self.value(args[1])
                continue
            if op in ('addvar', 'subvar'):
                cur, d = self.value(args[0]), self.value(args[1])
                if isinstance(cur, int) and isinstance(d, int):
                    self.vars[self.name(args[0])] = (
                        cur + d if op == 'addvar' else cur - d)
                continue
            if op == 'specialvar':
                queue = self.specialvars.get(args[1])
                if not queue:
                    raise SimError(
                        f'the scenario gave no result for specialvar {args[1]}')
                res = queue.pop(0) if len(queue) > 1 else queue[0]
                self.vars[self.name(args[0])] = self.value(res)
                self.trace.append(('specialvar', args[1], res))
                continue
            if op == 'msgbox':
                kind = args[1] if len(args) > 1 else 'MSGBOX_DEFAULT'
                self.trace.append(('msgbox', args[0]))
                if kind == 'MSGBOX_YESNO':
                    ans = self._next_answer(f'msgbox {args[0]} (yes/no)')
                    self.vars['VAR_RESULT'] = self.value(ans)
                continue
            if op == 'message':
                self.trace.append(('message', args[0]))
                continue
            if op in ('multichoice', 'multichoicedefault', 'multichoicegrid',
                      'yesnobox'):
                ans = self._next_answer(op)
                self.vars['VAR_RESULT'] = self.value(ans)
                self.trace.append((op, ans))
                continue
            if op in ('giveitem', 'giveitem_msg', 'additem'):
                self.trace.append(('giveitem', args[0]))
                self.vars['VAR_RESULT'] = 0 if self.bag_full else 1
                continue
            if op == 'special' and args and args[0] in self.specials:
                for var, val in self.specials[args[0]].items():
                    self.vars[var] = self.value(val)
            # Everything else happened, and that is all we know about it.
            self.trace.append((op, *args))

    # ── reading a finished run ──
    def did(self, op, *args) -> bool:
        want = (op, *args)
        return any(t[:len(want)] == want for t in self.trace)

    def messages(self) -> list:
        return [t[1] for t in self.trace if t[0] in ('msgbox', 'message')]

    def items_given(self) -> list:
        return [t[1] for t in self.trace if t[0] == 'giveitem']

    def flags_set(self) -> list:
        return [t[1] for t in self.trace if t[0] == 'setflag']

    def summary(self) -> tuple:
        """What the player would notice, for comparing two runs."""
        keep = ('msgbox', 'message', 'giveitem', 'setflag', 'clearflag',
                'setvar', 'special', 'specialvar', 'setmetatile', 'warp',
                'lock', 'lockall', 'faceplayer', 'release', 'releaseall',
                'applymovement', 'trainerbattle', 'playse', 'removeobject',
                'addobject')
        return tuple(t for t in self.trace if t[0] in keep), self.ended_by


def run(program, entry, constants=None, **scenario) -> Run:
    return Run(program, constants, **scenario).run(entry)
