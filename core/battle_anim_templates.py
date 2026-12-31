"""Read battle-animation sprite templates and their frame tables from a
project's C source.

A sprite template joins a picture tag, a palette tag, an object size, frame
tables, scaling tables and a movement function. Two users:

* ``core/battle_anim_assets.py`` writes a new template modelled on an existing
  one;
* ``core/battle_anim_engine.py`` gives the preview engine templates that were
  added to the project after the engine was built.

Reading only. Anything written in a way this module does not understand is
reported as "not understood" (``None``), never guessed.
"""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DUMMY_ANIMS = "gDummySpriteAnimTable"
DUMMY_AFFINE = "gDummySpriteAffineAnimTable"

_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"", re.S)
_TEMPLATE = re.compile(
    r"^[ \t]*(?P<static>static\s+)?const\s+struct\s+SpriteTemplate\s+"
    r"(?P<name>\w+)\s*=\s*\{(?P<body>[^{}]*)\}\s*;", re.M)
_FIELD = re.compile(r"\.\s*(\w+)\s*=\s*([^,}]+)")
_ARRAY = re.compile(
    r"^[ \t]*(?P<static>static\s+)?const\s+union\s+(?P<kind>AnimCmd|AffineAnimCmd)"
    r"\s*(?P<ptr>\*\s*const\s*)?(?P<name>\w+)\s*\[[^\]]*\]\s*=\s*"
    r"\{(?P<body>.*?)\}\s*;", re.M | re.S)
_CMD = re.compile(r"(?:AFFINE)?ANIMCMD_(\w+)\s*(?:\(([^()]*(?:\([^()]*\)[^()]*)*)\))?")
_NUMBER = re.compile(r"[\s0-9a-fA-FxX+\-*/()]+$")

Command = Tuple                      # ("frame", …) / ("loop", n) / ("jump", n) / ("end",)


def mask_comments(text: str) -> str:
    """``text`` with comments blanked, every other character where it was."""
    def blank(m):
        s = m.group(0)
        return s if s[0] == '"' else re.sub(r"[^\n]", " ", s)
    return _COMMENT.sub(blank, text)


def read_source(path: str) -> str:
    """A source file as text that can be written back byte for byte."""
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "surrogateescape")


def source_files(root: str) -> List[str]:
    """Project-relative paths of the files that hold animation templates."""
    out = sorted(glob.glob(os.path.join(root, "src", "battle_anim*.c")))
    extra = os.path.join(root, "src", "data", "battle_anim.h")
    if os.path.isfile(extra):
        out.append(extra)
    return [os.path.relpath(p, root).replace(os.sep, "/") for p in out]


def number(text: str) -> Optional[int]:
    """The value of a plain number or sum such as ``16 * 2``; None otherwise."""
    text = text.strip()
    if text in ("TRUE", "FALSE"):
        return int(text == "TRUE")
    if not text or not _NUMBER.match(text) or "**" in text:
        return None
    try:
        return int(eval(text.replace("/", "//"), {"__builtins__": {}}))
    except Exception:
        return None


@dataclass
class Template:
    name: str
    file: str                        # project-relative
    static: bool
    start: int                       # of the definition in the file
    end: int                         # just after its closing ``};``
    fields: Dict[str, str]

    def symbol(self, field: str) -> str:
        return self.fields.get(field, "").lstrip("&").strip()

    @property
    def tile_tag(self) -> str:
        return self.fields.get("tileTag", "")

    @property
    def palette_tag(self) -> str:
        return self.fields.get("paletteTag", "")


@dataclass
class Table:
    """A frame or scaling array: a list of commands, or of other arrays."""
    name: str
    file: str
    static: bool
    start: int
    affine: bool
    pointers: Optional[List[str]]
    commands: Optional[List[Command]]


def _parse_commands(body: str, affine: bool) -> Optional[List[Command]]:
    out: List[Command] = []
    rest = _CMD.sub("", body)
    if rest.replace(",", "").strip():
        return None                      # something other than commands in it
    for m in _CMD.finditer(body):
        kind, args = m.group(1), m.group(2)
        if kind == "END":
            out.append(("end",))
            continue
        parts = [p.strip() for p in (args or "").split(",") if p.strip()]
        plain = [number(p) for p in parts if not p.startswith(".")]
        named = {}
        for p in parts:
            if p.startswith("."):
                key, _eq, val = p[1:].partition("=")
                named[key.strip()] = number(val)
        if None in plain or None in named.values():
            return None
        if kind == "FRAME" and affine and len(plain) == 4 and not named:
            out.append(("frame", *plain))
        elif (kind == "FRAME" and not affine and 1 <= len(plain) <= 4
                and set(named) <= {"hFlip", "vFlip", "duration"}):
            vals = dict(zip(("tile", "duration", "hFlip", "vFlip"), plain))
            vals.update(named)
            out.append(("frame", vals["tile"], vals.get("duration", 0),
                        vals.get("hFlip", 0), vals.get("vFlip", 0)))
        elif kind in ("LOOP", "JUMP", "END_ALT") and len(plain) == 1 and not named:
            out.append((kind.lower(), plain[0]))
        else:
            return None
    return out


class Catalog:
    """Every template and frame table the project's animation source defines."""

    def __init__(self, root: str):
        self.root = root
        self.text: Dict[str, str] = {}
        self.masked: Dict[str, str] = {}
        self.templates: Dict[str, Template] = {}
        self.tables: Dict[str, List[Table]] = {}
        for rel in source_files(root):
            try:
                text = read_source(os.path.join(root, *rel.split("/")))
            except OSError:
                continue
            masked = mask_comments(text)
            self.text[rel], self.masked[rel] = text, masked
            for m in _TEMPLATE.finditer(masked):
                fields = {k: v.strip() for k, v in _FIELD.findall(m.group("body"))}
                if "callback" not in fields:
                    continue
                self.templates[m.group("name")] = Template(
                    m.group("name"), rel, bool(m.group("static")), m.start(),
                    m.end(), fields)
            for m in _ARRAY.finditer(masked):
                affine = m.group("kind") == "AffineAnimCmd"
                body = m.group("body")
                pointers = commands = None
                if m.group("ptr"):
                    names = [p.strip() for p in body.split(",") if p.strip()]
                    if all(re.fullmatch(r"\w+", n) for n in names):
                        pointers = names
                else:
                    commands = _parse_commands(body, affine)
                self.tables.setdefault(m.group("name"), []).append(Table(
                    m.group("name"), rel, bool(m.group("static")), m.start(),
                    affine, pointers, commands))

    def table(self, name: str, file: str = "") -> Optional[Table]:
        """The array ``name`` as ``file`` sees it (its own copy wins)."""
        found = self.tables.get(name, [])
        for t in found:
            if t.file == file:
                return t
        for t in found:
            if not t.static or not file:
                return t
        return None

    def sequences(self, name: str, file: str = "") -> Optional[List[List[Command]]]:
        """The command lists a pointer table leads to, or None if any part of
        it is written in a way that is not understood. ``name`` may point into
        the table, as ``sAnims_X[2]`` does."""
        m = re.fullmatch(r"(\w+)\s*(?:\[\s*(\d+)\s*\])?", name)
        if m is None:
            return None
        t = self.table(m.group(1), file)
        if t is None or t.pointers is None:
            return None
        out = []
        for p in t.pointers[int(m.group(2) or 0):]:
            sub = self.table(p, t.file)
            if sub is None or sub.commands is None:
                return None
            out.append(sub.commands)
        return out
