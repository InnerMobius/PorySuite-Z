"""Add battle-animation art to a project: sprites, backgrounds, templates.

A new sprite or background is a picture, a palette and rows in four source
files; a new template is C code next to the template it is modelled on. Each
``plan_*`` function reads the project, checks everything, and returns a
:class:`Plan` that lists what would change. Nothing is written until
:meth:`Plan.apply`, and that either writes all of it or none of it.

Existing lines are never rewritten: every change is a line added after a line
that is already there, in the file's own line endings. A project laid out in a
way this module does not understand is refused with a message
(:class:`AssetError`), never guessed at.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QImage, qRgb, qRgba

from core import battle_anim_templates as tpl_src
from core.battle_anim_templates import mask_comments

Color = Tuple[int, int, int]

CONSTANTS = "include/constants/battle_anim.h"
EXTERNS = "include/graphics.h"
GRAPHICS = "src/graphics.c"
TABLES = "src/data/battle_anim.h"
SPRITE_DIR = "graphics/battle_anims/sprites"
BG_DIR = "graphics/battle_anims/backgrounds"

# Picture sizes a GBA sprite can have.
FRAME_SIZES = ((8, 8), (16, 8), (8, 16), (16, 16), (32, 8), (8, 32), (32, 16),
               (16, 32), (32, 32), (64, 32), (32, 64), (64, 64))
OBJ_VRAM = 0x8000                 # all sprite pictures share this
BG_TILES_MAX = 0x5000 // 32       # the tilemap starts right after
BG_MAP_BYTES = 2048               # one 32x32 screen; a second one may follow


class AssetError(ValueError):
    """The request cannot be done; the message says why. Nothing was written."""


class TooManyColors(AssetError):
    """The picture needs its colours chosen (more than 16)."""


# ── pictures ────────────────────────────────────────────────────────

@dataclass
class Picture:
    pixels: np.ndarray            # palette numbers, rows x columns
    palette: List[Color]          # 16 colours

    @property
    def width(self) -> int:
        return self.pixels.shape[1]

    @property
    def height(self) -> int:
        return self.pixels.shape[0]

    def to_qimage(self) -> QImage:
        data = self.pixels.astype(np.uint8)
        img = QImage(self.width, self.height, QImage.Format.Format_Indexed8)
        img.setColorTable([qRgba(*c, 0 if i == 0 else 255)
                           for i, c in enumerate(self.palette)])
        for y in range(self.height):
            line = img.scanLine(y)
            line.setsize(img.bytesPerLine())
            line[:self.width] = data[y].tobytes()
        return img

    def png(self) -> bytes:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not self.to_qimage().save(buf, "PNG"):
            raise AssetError("The picture could not be saved as a PNG.")
        return bytes(buf.data())


def _pad(palette: Sequence[Color]) -> List[Color]:
    return (list(palette) + [(0, 0, 0)] * 16)[:16]


def picture_from_qimage(img: QImage, palette: Optional[Sequence[Color]] = None
                        ) -> Picture:
    """A 16-colour picture. A paletted one keeps its colour order; a full-colour
    one with at most 16 colours is indexed exactly (the see-through colour, or
    the top-left one, goes first). More colours raise :class:`TooManyColors`."""
    if img.isNull():
        raise AssetError("The picture could not be read.")
    w, h = img.width(), img.height()
    if img.format() in (QImage.Format.Format_Mono, QImage.Format.Format_MonoLSB):
        img = img.convertToFormat(QImage.Format.Format_Indexed8)
    if img.format() == QImage.Format.Format_Indexed8:
        bits = img.constBits()
        bits.setsize(img.sizeInBytes())
        px = np.frombuffer(bytes(bits), np.uint8).reshape(
            h, img.bytesPerLine())[:, :w].copy()
        if px.max(initial=0) < 16:
            table = [((c >> 16) & 255, (c >> 8) & 255, c & 255)
                     for c in img.colorTable()]
            return Picture(px, _pad(palette or table))
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    bits = img.constBits()
    bits.setsize(img.sizeInBytes())
    px = np.frombuffer(bytes(bits), np.uint8).reshape(
        h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4).astype(np.uint32)
    clear = px[..., 3] < 128
    # The GBA keeps five bits of each colour.
    rgb = ((px[..., 0] >> 3) << 10) | ((px[..., 1] >> 3) << 5) | (px[..., 2] >> 3)
    key = np.where(clear, 0xFFFF, rgb)
    first = 0xFFFF if clear.any() else int(key[0, 0])
    keys = [first] + [int(k) for k in np.unique(key) if int(k) != first]
    if len(keys) > 16:
        raise TooManyColors(
            "This picture uses %d colours; a sprite or background can use 16."
            % len(keys))
    out = np.zeros((h, w), np.uint8)
    pal: List[Color] = []
    for i, k in enumerate(keys):
        out[key == k] = i
        if k == 0xFFFF:
            pal.append((0, 0, 0))
        else:
            r, g, b = (k >> 10) & 31, (k >> 5) & 31, k & 31
            pal.append((r << 3, g << 3, b << 3))
    return Picture(out, _pad(palette or pal))


def load_picture(path: str, palette: Optional[Sequence[Color]] = None) -> Picture:
    return picture_from_qimage(QImage(path), palette)


def read_palette_file(path: str) -> List[Color]:
    """The first 16 colours of a JASC ``.pal`` file."""
    try:
        with open(path, encoding="latin-1") as f:
            lines = [ln.strip() for ln in f]
        if lines[0] != "JASC-PAL":
            raise ValueError
        count = int(lines[2])
        out = [tuple(int(v) for v in ln.split()[:3]) for ln in lines[3:3 + count]]
        if not out or any(len(c) != 3 or not all(0 <= v <= 255 for v in c)
                          for c in out):
            raise ValueError
    except (OSError, ValueError, IndexError):
        raise AssetError("%s is not a JASC palette (.pal) file."
                         % os.path.basename(path))
    return _pad(out)


def _palette_file(palette: Sequence[Color]) -> bytes:
    rows = ["JASC-PAL", "0100", "16"] + ["%d %d %d" % tuple(c) for c in _pad(palette)]
    return ("\r\n".join(rows) + "\r\n").encode("ascii")


def restack_frames(pic: Picture, frame: Tuple[int, int]) -> Picture:
    """The sheet with its frames in one column, the order the game reads them:
    left to right, then down."""
    fw, fh = frame
    if pic.width % fw or pic.height % fh:
        raise AssetError(
            "A %dx%d sheet does not divide into %dx%d frames."
            % (pic.width, pic.height, fw, fh))
    if pic.width == fw:
        return pic
    cols, rows = pic.width // fw, pic.height // fh
    px = pic.pixels.reshape(rows, fh, cols, fw).swapaxes(1, 2).reshape(-1, fw)
    return Picture(px.copy(), pic.palette)


# ── the change itself ───────────────────────────────────────────────

@dataclass
class Plan:
    root: str
    name: str                                    # the new tag / id / template
    files: Dict[str, bytes] = field(default_factory=dict)
    texts: Dict[str, Tuple[bytes, bytes]] = field(default_factory=dict)
    added: Dict[str, List[str]] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    symbols: Tuple[str, ...] = ()                # a background's three parts

    def _path(self, rel: str) -> str:
        return os.path.join(self.root, *rel.split("/"))

    def describe(self) -> str:
        out = []
        for rel, data in self.files.items():
            out.append("New file %s (%d bytes)" % (rel, len(data)))
        for rel, lines in self.added.items():
            out.append("Added to %s:" % rel)
            out += ["    " + ln for ln in lines]
        return "\n".join(out + self.notes)

    def apply(self) -> List[str]:
        """Write everything; on any failure put everything back."""
        for rel in self.files:
            if os.path.exists(self._path(rel)):
                raise AssetError("%s exists already." % rel)
        for rel, (old, _new) in self.texts.items():
            with open(self._path(rel), "rb") as f:
                if f.read() != old:
                    raise AssetError(
                        "%s changed on disk since it was read. Refresh the "
                        "project and try again." % rel)
        made, changed = [], []
        try:
            for rel, data in self.files.items():
                p = self._path(rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                made.append(p)
                with open(p, "xb") as f:
                    f.write(data)
            for rel, (old, new) in self.texts.items():
                changed.append((self._path(rel), old))
                with open(self._path(rel), "wb") as f:
                    f.write(new)
        except OSError as exc:
            for p, old in changed:
                try:
                    with open(p, "wb") as f:
                        f.write(old)
                except OSError:
                    raise AssetError(
                        "Writing failed (%s) and %s could not be put back."
                        % (exc, p))
            for p in made:
                if os.path.exists(p):
                    os.remove(p)
            raise AssetError("Writing failed, nothing was changed: %s" % exc)
        return list(self.files) + list(self.texts)


class _Edits:
    """Lines to add to the project's source files."""

    def __init__(self, root: str):
        self.root = root
        self.orig: Dict[str, bytes] = {}
        self.text: Dict[str, str] = {}
        self.mask: Dict[str, str] = {}
        self.inserts: Dict[str, List[Tuple[int, str]]] = {}
        self.added: Dict[str, List[str]] = {}

    def read(self, rel: str) -> str:
        """The file with comments blanked (same positions as the real text)."""
        if rel not in self.text:
            try:
                with open(os.path.join(self.root, *rel.split("/")), "rb") as f:
                    self.orig[rel] = f.read()
            except OSError:
                raise AssetError("This project has no %s." % rel)
            self.text[rel] = self.orig[rel].decode("utf-8", "surrogateescape")
            self.mask[rel] = mask_comments(self.text[rel])
        return self.mask[rel]

    def after_line(self, rel: str, pos: int, lines: List[str]):
        """Add ``lines`` below the line that holds ``pos``."""
        text = self.text[rel]
        nl = "\r\n" if "\r\n" in text else "\n"
        end = text.find("\n", pos)
        block = nl.join(lines)
        if end < 0:
            self.inserts.setdefault(rel, []).append((len(text), nl + block))
        else:
            self.inserts.setdefault(rel, []).append((end + 1, block + nl))
        self.added.setdefault(rel, []).extend(lines)

    def fill(self, plan: Plan):
        for rel, ins in self.inserts.items():
            out, last = [], 0
            text = self.text[rel]
            for pos, new in sorted(ins, key=lambda i: i[0]):
                out += [text[last:pos], new]
                last = pos
            out.append(text[last:])
            plan.texts[rel] = (self.orig[rel],
                               "".join(out).encode("utf-8", "surrogateescape"))
            plan.added[rel] = self.added[rel]


# ── names ───────────────────────────────────────────────────────────

def _clean_constant(name: str, prefix: str) -> str:
    name = re.sub(r"[\s\-]+", "_", name.strip()).upper()
    if not name.startswith(prefix):
        name = prefix + name
    if not re.fullmatch(prefix + r"[A-Z0-9][A-Z0-9_]*", name) or len(name) > 60:
        raise AssetError("Use letters, digits and underscores for the name.")
    return name


def _camel(name: str) -> str:
    return "".join(p[:1] + p[1:].lower() for p in name.split("_") if p)


def _need_new_word(e: _Edits, word: str, rels: Sequence[str]):
    for rel in rels:
        if re.search(r"\b%s\b" % re.escape(word), e.read(rel)):
            raise AssetError("%s is already used in %s." % (word, rel))


def _need_new_file(root: str, rel_base: str, exts: Sequence[str]):
    folder = os.path.join(root, *rel_base.split("/")[:-1])
    base = rel_base.rsplit("/", 1)[1]
    have = {n.lower() for n in (os.listdir(folder) if os.path.isdir(folder) else [])}
    for ext in exts:
        if base + ext in have:
            raise AssetError("%s%s exists already." % (rel_base, ext))


_ROW = re.compile(r"\{[^{}]*\}\s*,?")


def _table_rows(e: _Edits, name: str) -> List[re.Match]:
    text = e.read(TABLES)
    m = re.search(r"\b%s\s*\[[^\]]*\]\s*=\s*\{" % name, text)
    end = text.find("};", m.end()) if m else -1
    if end < 0:
        raise AssetError("%s was not found in %s." % (name, TABLES))
    if "#" in text[m.end():end]:
        raise AssetError("%s has #if lines in it; add the entry by hand." % name)
    rows = list(_ROW.finditer(text, m.end(), end))
    if not rows:
        raise AssetError("%s has no entries to follow." % name)
    if not rows[-1].group(0).rstrip().endswith(","):
        raise AssetError("The last entry of %s has no comma after it." % name)
    return rows


def _cells(row: re.Match) -> List[str]:
    return [c.strip() for c in row.group(0).strip().rstrip(",").strip("{} \t\r\n").split(",")
            if c.strip()]


def _define(old_line: str, old_name: str, new_name: str, old_num: str,
            new_num: str) -> str:
    """A ``#define`` line shaped like an existing one, value column kept."""
    head, _s, tail = old_line.partition(old_name)
    gap = re.match(r"\s*", tail).group(0)
    value = tail[len(gap):].split("//")[0].split("/*")[0].rstrip()
    i = value.rfind(old_num)
    value = value[:i] + new_num + value[i + len(old_num):]
    width = len(old_name) + len(gap)
    pad = " " if "\t" in gap or len(gap) == 1 else " " * max(1, width - len(new_name))
    return head + new_name + pad + value


def _line_at(text: str, pos: int) -> str:
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    return text[a:b if b >= 0 else len(text)].rstrip("\r")


def _incbins(e: _Edits) -> Dict[str, Tuple[int, str]]:
    return {m.group(1): (m.start(), m.group(2)) for m in re.finditer(
        r"^[^\n]*?\b(\w+)\s*\[\]\s*=\s*INCBIN_\w+\(\s*\"([^\"]+)\"",
        e.read(GRAPHICS), re.M)}


def _add_symbols(e: _Edits, after: str, symbols: List[Tuple[str, str]]):
    """INCBIN and extern lines for ``(symbol, built file)``, below ``after``'s."""
    if not symbols:
        return
    inc = _incbins(e)
    if after not in inc:
        raise AssetError("%s is not in %s." % (after, GRAPHICS))
    line = _line_at(e.text[GRAPHICS], inc[after][0])
    m = re.match(r"(.*?)\b%s\b" % after, line)
    kind = re.search(r"INCBIN_\w+", line).group(0)
    e.after_line(GRAPHICS, inc[after][0], [
        '%s%s[] = %s("%s");' % (m.group(1), sym, kind, path)
        for sym, path in symbols])
    ext = re.search(r"^[ \t]*extern\b[^;\n]*\b%s\b[^;\n]*;" % after,
                    e.read(EXTERNS), re.M)
    if ext is None:
        raise AssetError("%s is not in %s." % (after, EXTERNS))
    e.after_line(EXTERNS, ext.start(),
                 [ext.group(0).replace(after, sym) for sym, _p in symbols])


# ── sprites ─────────────────────────────────────────────────────────

def _tag_defines(e: _Edits) -> List[Tuple[str, int, int]]:
    """``(tag, number, position)`` in number order."""
    out = [(m.group(1), int(m.group(2)), m.start()) for m in re.finditer(
        r"^[ \t]*#define\s+(ANIM_TAG_\w+)\s+\(\s*ANIM_SPRITES_START\s*\+\s*(\d+)\s*\)",
        e.read(CONSTANTS), re.M)]
    return sorted(out, key=lambda t: t[1])


def plan_add_sprite(root: str, name: str, picture: Optional[Picture] = None, *,
                    frame: Optional[Tuple[int, int]] = None,
                    palette: Optional[Sequence[Color]] = None,
                    picture_of: str = "", palette_of: str = "") -> Plan:
    """A new ``ANIM_TAG_*``.

    Its picture is ``picture`` or the one ``picture_of`` (a tag) uses. Its
    palette is ``palette``, or ``palette_of``'s, or the picture's own. ``frame``
    is the size of one frame; a sheet with frames side by side is restacked.
    """
    e = _Edits(root)
    tag = _clean_constant(name, "ANIM_TAG_")
    tags = _tag_defines(e)
    pics = _table_rows(e, "gBattleAnimPicTable")
    pals = _table_rows(e, "gBattleAnimPaletteTable")
    if not tags or [t[1] for t in tags] != list(range(len(tags))) \
            or len(pics) != len(tags) or len(pals) != len(tags):
        raise AssetError(
            "The sprite tags and the two sprite tables of this project do not "
            "line up (%d tags, %d pictures, %d palettes), so a new one could "
            "land on the wrong entry." % (len(tags), len(pics), len(pals)))
    # The game finds both rows by position, not by the tag written in them.
    order = [t[0] for t in tags]
    pic_rows, pal_rows = ({t: c for t, c in zip(order, map(_cells, rows))
                           if len(c) == n} for rows, n in ((pics, 3), (pals, 2)))
    if len(pic_rows) != len(tags) or len(pal_rows) != len(tags):
        raise AssetError("The sprite tables hold entries PorySuite cannot read.")
    _need_new_word(e, tag, (CONSTANTS, TABLES))
    camel = _camel(tag[len("ANIM_TAG_"):])
    base = SPRITE_DIR + "/" + tag[len("ANIM_TAG_"):].lower()
    gfx, pal = "gBattleAnimSpriteGfx_" + camel, "gBattleAnimSpritePal_" + camel
    plan = Plan(root, tag)
    symbols = []

    if picture is not None:
        if picture_of:
            raise AssetError("Choose a new picture or an existing one, not both.")
        fw, fh = frame or (picture.width, picture.height)
        if fw % 8 or fh % 8 or picture.width % 8 or picture.height % 8:
            raise AssetError("Sprite pictures are made of 8x8 tiles; %dx%d is not "
                             "a multiple of 8."
                             % (picture.width, picture.height))
        picture = restack_frames(picture, (fw, fh))
        size = picture.width * picture.height // 2
        if size > OBJ_VRAM:
            raise AssetError("This sheet needs %d bytes; all sprites on screen "
                             "share %d." % (size, OBJ_VRAM))
        biggest = max(int(c[1], 0) for c in pic_rows.values()
                      if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", c[1]))
        if size > biggest:
            plan.notes.append(
                "Note: this sheet is larger (%d bytes) than any the project has "
                "(%d). It may not fit next to a move's other sprites."
                % (size, biggest))
        if palette is not None:
            picture = Picture(picture.pixels, _pad(palette))
        _need_new_file(root, base, (".png", ".pal", ".4bpp", ".4bpp.lz",
                                    ".gbapal", ".gbapal.lz"))
        _need_new_word(e, gfx, (GRAPHICS, EXTERNS))
        plan.files[base + ".png"] = picture.png()
        symbols.append((gfx, base + ".4bpp.lz"))
        size_text = "0x%04x" % size
    else:
        row = pic_rows.get(picture_of)
        if row is None:
            raise AssetError("Choose a picture for the new sprite.")
        gfx, size_text = row[0], row[1]

    if palette_of:
        row = pal_rows.get(palette_of)
        if row is None:
            raise AssetError("%s has no palette in this project." % palette_of)
        pal = row[0]
    else:
        if picture is None:
            if palette is None:
                raise AssetError("Choose a palette for the new sprite.")
            _need_new_file(root, base, (".pal", ".gbapal", ".gbapal.lz", ".png"))
            plan.files[base + ".pal"] = _palette_file(palette)
        _need_new_word(e, pal, (GRAPHICS, EXTERNS))
        symbols.append((pal, base + ".gbapal.lz"))

    last, number, pos = tags[-1]
    e.after_line(CONSTANTS, pos + len(e.mask[CONSTANTS][pos:]) - len(
        e.mask[CONSTANTS][pos:].lstrip()), [_define(
            _line_at(e.text[CONSTANTS], e.mask[CONSTANTS].index("#define", pos)),
            last, tag, str(number), str(number + 1))])
    last_pal = _cells(pals[-1])[0]
    _add_symbols(e, last_pal, symbols)
    indent = re.match(r"\s*", _line_at(e.text[TABLES], pics[-1].start())).group(0)
    e.after_line(TABLES, pics[-1].start(),
                 ["%s{%s, %s, %s}," % (indent, gfx, size_text, tag)])
    e.after_line(TABLES, pals[-1].start(), ["%s{%s, %s}," % (indent, pal, tag)])
    e.fill(plan)
    return plan


# ── backgrounds ─────────────────────────────────────────────────────

def parse_backgrounds(root: str) -> Dict[str, Tuple[str, str, str]]:
    """``{BG id: (image symbol, palette symbol, tilemap symbol)}``."""
    try:
        rows = _table_rows(_Edits(root), "gBattleAnimBackgroundTable")
    except AssetError:
        return {}
    return {bg: cells for bg, cells in map(_bg_row, rows) if bg}


def _bg_row(row: re.Match) -> Tuple[str, Tuple[str, str, str]]:
    text = row.string[row.string.rfind("\n", 0, row.start()) + 1:row.start()]
    m = re.search(r"\[\s*(BG_\w+)\s*\]\s*=\s*$", text)
    cells = _cells(row)
    return (m.group(1), tuple(cells)) if m and len(cells) == 3 else ("", ())


def _tiles(px: np.ndarray) -> np.ndarray:
    h, w = px.shape
    return px.reshape(h // 8, 8, w // 8, 8).swapaxes(1, 2).reshape(-1, 8, 8)


def picture_to_tiles(pic: Picture, slot: int) -> Tuple[Picture, bytes]:
    """Cut a whole-screen picture into its distinct 8x8 tiles (mirrored copies
    shared) and the 32x32 map that puts them together again."""
    if pic.width != 256 or pic.height % 8 or not 8 <= pic.height <= 256:
        raise AssetError(
            "A whole background picture must be 256 wide and up to 256 high "
            "(this one is %dx%d)." % (pic.width, pic.height))
    blank = np.zeros((8, 8), np.uint8)
    tiles, seen, cells = [blank], {blank.tobytes(): 0}, []
    for t in _tiles(pic.pixels):
        for bits, v in ((0, t), (0x400, t[:, ::-1]), (0x800, t[::-1]),
                        (0xC00, t[::-1, ::-1])):
            n = seen.get(v.tobytes())
            if n is not None:
                cells.append(n | bits | (slot << 12 if n else 0))
                break
        else:
            seen[t.tobytes()] = len(tiles)
            cells.append(len(tiles) | slot << 12)
            tiles.append(t)
    if len(tiles) > BG_TILES_MAX:
        raise AssetError(
            "This picture needs %d different tiles; a battle background can use "
            "%d. Simplify it, or repeat parts of it." % (len(tiles), BG_TILES_MAX))
    cells += [0] * (1024 - len(cells))
    while len(tiles) % 16:
        tiles.append(blank)
    sheet = np.array(tiles).reshape(-1, 16, 8, 8).swapaxes(1, 2).reshape(-1, 128)
    return Picture(sheet, pic.palette), np.array(cells, "<u2").tobytes()


def background_palette_slot(root: str) -> int:
    """The palette number the project's own background maps use."""
    seen: Counter = Counter()
    folder = os.path.join(root, *BG_DIR.split("/"))
    for n in (os.listdir(folder) if os.path.isdir(folder) else []):
        if n.endswith(".bin"):
            with open(os.path.join(folder, n), "rb") as f:
                d = f.read()
            for cell in np.frombuffer(d[:len(d) & ~1], "<u2"):
                if cell & 0x3FF:
                    seen[int(cell) >> 12] += 1
                    break
    return seen.most_common(1)[0][0] if seen else 2


def plan_add_background(root: str, name: str, picture: Optional[Picture] = None, *,
                        tilemap: Optional[bytes] = None,
                        palette: Optional[Sequence[Color]] = None,
                        picture_of: str = "", tilemap_of: str = "",
                        palette_of: str = "") -> Plan:
    """A new ``BG_*``.

    ``picture`` alone is a whole screen, cut into tiles here; with ``tilemap``
    (or ``tilemap_of``) it is a tile sheet. Any part can instead be an existing
    background's: ``picture_of`` / ``tilemap_of`` / ``palette_of`` name its id.
    """
    e = _Edits(root)
    bg = _clean_constant(name, "BG_")
    rows = _table_rows(e, "gBattleAnimBackgroundTable")
    parsed = [_bg_row(r) for r in rows]
    if not all(k for k, _c in parsed):
        raise AssetError("The background table holds entries PorySuite cannot read.")
    table = dict(parsed)
    numbers = {}
    for m in re.finditer(r"^[ \t]*#define\s+(BG_\w+)\s+(\d+)[ \t]*\r?$",
                         e.read(CONSTANTS), re.M):
        numbers[m.group(1)] = (int(m.group(2)), m.start(1))
    known = sorted((numbers[k][0], k) for k in table if k in numbers)
    if len(known) != len(table) or [n for n, _k in known] != list(range(len(known))):
        raise AssetError("The background numbers of this project have gaps or are "
                         "not plain numbers, so the next one is not clear.")
    if len(known) >= 255:
        raise AssetError("Animation scripts can name at most 255 backgrounds.")
    _need_new_word(e, bg, (CONSTANTS, TABLES))
    for other in (picture_of, tilemap_of, palette_of):
        if other and other not in table:
            raise AssetError("This project has no background %s." % other)
    if bool(picture) == bool(picture_of):
        raise AssetError("Choose one picture for the background.")

    camel = _camel(bg[len("BG_"):])
    base = BG_DIR + "/" + bg[len("BG_"):].lower()
    plan = Plan(root, bg)
    slot = background_palette_slot(root)
    if picture is not None and tilemap is None and not tilemap_of:
        picture, tilemap = picture_to_tiles(picture, slot)
        plan.notes.append("The picture became %d tiles."
                          % (picture.width * picture.height // 64))
    if picture_of and tilemap is None and not tilemap_of:
        tilemap_of = picture_of
    symbols = []
    img, pal, tmap = ("gBattleAnimBg%s_%s" % (k, camel)
                      for k in ("Image", "Palette", "Tilemap"))
    count = None
    if picture is not None:
        if picture.width % 8 or picture.height % 8:
            raise AssetError("Background tiles are 8x8; %dx%d is not a multiple "
                             "of 8." % (picture.width, picture.height))
        count = picture.width * picture.height // 64
        if count > BG_TILES_MAX:
            raise AssetError("This tile sheet has %d tiles; a battle background "
                             "can use %d." % (count, BG_TILES_MAX))
        if palette is not None:
            picture = Picture(picture.pixels, _pad(palette))
        plan.files[base + ".png"] = picture.png()
        symbols.append((img, base + ".4bpp.lz"))
    else:
        img = table[picture_of][0]
    if tilemap is not None:
        if not tilemap or len(tilemap) % 64 or len(tilemap) > 2 * BG_MAP_BYTES:
            raise AssetError("A background tilemap holds rows of 32 tiles, 64 bytes "
                             "each, up to %d bytes; this one is %d."
                             % (2 * BG_MAP_BYTES, len(tilemap)))
        if len(tilemap) < BG_MAP_BYTES:
            plan.notes.append("The tilemap has %d rows; the rest of the screen was "
                              "left blank." % (len(tilemap) // 64))
            tilemap += bytes(BG_MAP_BYTES - len(tilemap))
        cells = np.frombuffer(tilemap, "<u2")
        if count is not None and int((cells & 0x3FF).max()) >= count:
            raise AssetError("The tilemap uses tile %d, but the picture has only "
                             "%d tiles." % (int((cells & 0x3FF).max()), count))
        drawn = (cells & 0x3FF) != 0
        if drawn.any() and (cells[drawn] >> 12 != slot).any():
            cells = np.where(drawn, (cells & 0x0FFF) | slot << 12, cells)
            tilemap = cells.astype("<u2").tobytes()
            plan.notes.append("The tilemap's palette number was set to %d, the "
                              "one this project's backgrounds use." % slot)
        plan.files[base + ".bin"] = tilemap
        symbols.append((tmap, base + ".bin.lz"))
    else:
        tmap = table[tilemap_of][2]
    if palette_of:
        pal = table[palette_of][1]
    elif picture is None:
        if palette is None:
            pal = table[picture_of][1]
        else:
            plan.files[base + ".pal"] = _palette_file(palette)
            symbols.append((pal, base + ".gbapal.lz"))
    else:
        symbols.append((pal, base + ".gbapal.lz"))
    if (img, pal, tmap) in table.values():
        raise AssetError("That is the same as a background the project has.")
    plan.symbols = (img, pal, tmap)
    _need_new_file(root, base, (".png", ".pal", ".bin", ".4bpp", ".4bpp.lz",
                                ".gbapal", ".gbapal.lz", ".bin.lz"))
    for sym, _p in symbols:
        _need_new_word(e, sym, (GRAPHICS, EXTERNS))

    number, last = known[-1]
    pos = numbers[last][1]
    e.after_line(CONSTANTS, pos, [_define(_line_at(e.text[CONSTANTS], pos), last,
                                          bg, str(number), str(number + 1))])
    _add_symbols(e, parsed[-1][1][2], symbols)
    old = _line_at(e.text[TABLES], rows[-1].start())
    lead = old[:old.index(parsed[-1][0])]
    gap = old[len(lead) + len(parsed[-1][0]):old.index("{")]
    eq = gap.index("=")
    pad = max(0, len(parsed[-1][0]) + eq - len(bg) - 1)
    e.after_line(TABLES, rows[-1].start(), ["%s%s]%s= {%s, %s, %s}," % (
        lead, bg, " " * max(1, pad), img, pal, tmap)])
    e.fill(plan)
    return plan


# ── templates ───────────────────────────────────────────────────────

def parse_commands(text: str, affine: bool) -> List[tpl_src.Command]:
    """Frame commands typed one per line.

    ``frame TILE DURATION [hflip] [vflip]`` (or, for scaling, ``frame XSCALE
    YSCALE ROTATION DURATION``), ``loop COUNT``, ``jump COMMAND``, ``end``."""
    out: List[tpl_src.Command] = []
    for n, raw in enumerate(text.splitlines(), 1):
        words = raw.replace(",", " ").split()
        if not words:
            continue
        kind, args = words[0].lower(), words[1:]
        flips = {w.lower() for w in args if not re.fullmatch(r"-?(0x)?[0-9a-fA-F]+", w)}
        nums = [int(w, 0) for w in args if w.lower() not in flips]
        bad = AssetError("Line %d is not understood: %s" % (n, raw.strip()))
        if kind == "frame" and affine and len(nums) == 4 and not flips:
            if not (all(-0x7FFD < v < 0x7FFD for v in nums[:2])
                    and -128 <= nums[2] <= 255 and 0 <= nums[3] <= 255):
                raise bad
            out.append(("frame", *nums))
        elif (kind == "frame" and not affine and len(nums) == 2
                and flips <= {"hflip", "vflip"}):
            if not (0 <= nums[0] < 1024 and 0 <= nums[1] < 64):
                raise bad
            out.append(("frame", *nums, int("hflip" in flips), int("vflip" in flips)))
        elif kind in ("loop", "jump") and len(nums) == 1 and not flips \
                and 0 <= nums[0] < 64:
            out.append((kind, nums[0]))
        elif kind == "end" and not args:
            out.append(("end",))
        else:
            raise bad
    if not any(c[0] == "frame" for c in out):
        raise AssetError("Give at least one frame.")
    for c in out:
        if c[0] == "jump" and c[1] >= len(out):
            raise AssetError("Jump %d goes past the last command." % c[1])
    if out[-1][0] not in ("end", "jump"):
        out.append(("end",))
    return out


def parse_sequences(text: str, affine: bool) -> List[List[tpl_src.Command]]:
    """Command lists separated by blank lines. A move picks one by its place,
    counted from 0."""
    return [parse_commands(part, affine)
            for part in re.split(r"\n[ \t]*\n\s*", text.strip())]


def format_sequences(seqs, affine: bool) -> str:
    return "\n\n".join(format_commands(s, affine) for s in seqs)


def format_commands(cmds: Sequence[tpl_src.Command], affine: bool) -> str:
    """The typed form of ``cmds`` (see :func:`parse_commands`)."""
    out = []
    for c in cmds:
        if c[0] == "frame" and not affine:
            out.append("frame %d %d%s%s" % (c[1], c[2], " hflip" if c[3] else "",
                                            " vflip" if c[4] else ""))
        else:
            out.append(" ".join(str(v) for v in c))
    return "\n".join(out)


def _c_commands(cmds: Sequence[tpl_src.Command], affine: bool) -> List[str]:
    pre = "AFFINEANIMCMD_" if affine else "ANIMCMD_"
    out = []
    for c in cmds:
        if c[0] == "end":
            out.append(pre + "END")
        elif c[0] == "frame" and not affine:
            out.append("%sFRAME(%d, %d%s%s)" % (
                pre, c[1], c[2], ", .hFlip = TRUE" if c[3] else "",
                ", .vFlip = TRUE" if c[4] else ""))
        else:
            out.append("%s%s(%s)" % (pre, c[0].upper(), ", ".join(map(str, c[1:]))))
    return out


def oam_size(symbol: str) -> Optional[Tuple[int, int]]:
    m = re.search(r"_(\d+)x(\d+)$", symbol)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _header_externs(root: str) -> Dict[str, str]:
    """Names the headers declare for every source file."""
    out: Dict[str, str] = {}
    folder = os.path.join(root, "include")
    for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if n.endswith(".h"):
            text = mask_comments(tpl_src.read_source(os.path.join(folder, n)))
            for m in re.finditer(r"^[ \t]*extern\s[^;()]*?\b(\w+)\s*(?:\[[^\]]*\])*\s*;",
                                 text, re.M):
                out.setdefault(m.group(1), n)
    return out


def object_types(root: str) -> List[str]:
    """The project's shared object descriptions (``gOamData_*``)."""
    return sorted(s for s in _header_externs(root)
                  if s.startswith("gOamData_") and oam_size(s))


def sheet_sizes(root: str) -> Dict[str, int]:
    """Bytes of picture each tag loads."""
    try:
        rows = _table_rows(_Edits(root), "gBattleAnimPicTable")
    except AssetError:
        return {}
    out = {}
    for c in map(_cells, rows):
        if len(c) == 3 and tpl_src.number(c[1]) is not None:
            out[c[2]] = tpl_src.number(c[1])
    return out


def _check_tiles(seqs, size, sheet: int, tag: str):
    if not seqs or not size:
        return
    need = size[0] * size[1] // 64
    top = max((c[1] for s in seqs for c in s if c[0] == "frame"), default=0) + need
    if top * 32 > sheet:
        raise AssetError(
            "The frames use tiles up to %d, but %s has %d. Choose a smaller "
            "object size or other frames." % (top - 1, tag, sheet // 32))


def plan_add_template(root: str, name: str, base: str, *, tile_tag: str,
                      palette_tag: str, oam: str = "",
                      frames: Optional[Sequence[Sequence[tpl_src.Command]]] = None,
                      frames_of: str = "", still: bool = False,
                      scaling: Optional[Sequence[Sequence[tpl_src.Command]]] = None,
                      scaling_of: str = "", no_scaling: bool = False) -> Plan:
    """A new sprite template that moves like ``base``.

    ``oam`` is an object description symbol (default: the base's). Frames come
    from ``frames`` (one or more typed lists), another template (``frames_of``), a single
    still frame (``still``), or else the base; ``scaling`` likewise.
    """
    cat = tpl_src.Catalog(root)
    src = cat.templates.get(base)
    if src is None:
        raise AssetError("This project has no template %s." % base)
    if not re.fullmatch(r"g[A-Z]\w{2,60}", name):
        raise AssetError("A template name starts with g and a capital letter, for "
                         "example gNewOrbSpriteTemplate.")
    e = _Edits(root)
    sheets = sheet_sizes(root)
    for tag in (tile_tag, palette_tag):
        if tag not in sheets:
            raise AssetError("This project has no sprite %s." % tag)
    for rel in cat.text:
        if re.search(r"\b%s\b" % name, cat.masked[rel]):
            raise AssetError("%s is already used in %s." % (name, rel))
    externs = _header_externs(root)
    if name in externs:
        raise AssetError("%s is already used in include/%s." % (name, externs[name]))
    rel = src.file
    e.read(rel)
    before: List[str] = []

    def reach(symbol: str, donor_file: str, want: str) -> str:
        """``symbol`` as the base's file can name it."""
        bare = re.match(r"\w+", symbol)
        bare = bare.group(0) if bare else ""
        if not bare or bare in externs or donor_file == rel:
            if donor_file == rel and bare and bare not in externs:
                here = re.search(r"\b%s\b" % bare, cat.masked[rel])
                if here and here.start() > src.end:
                    raise AssetError("%s comes later in %s than %s does; choose a "
                                     "base further down." % (bare, rel, base))
            return symbol
        own = re.search(r"^[^\n;]*\b%s\b\s*(\[[^\]]*\])?\s*=" % bare,
                        cat.masked[donor_file], re.M)
        if own is None or own.group(0).lstrip().startswith("static"):
            raise AssetError("%s is private to %s, so a template in %s cannot use "
                             "its %s." % (bare, donor_file, rel, want))
        decl = "extern " + own.group(0).rstrip("= \t").strip() + ";"
        if decl not in before and decl not in cat.text[rel]:
            before.append(decl)
        return symbol

    fields = dict(src.fields)
    fields["tileTag"], fields["paletteTag"] = tile_tag, palette_tag
    if oam and oam != src.symbol("oam"):
        if oam not in externs:
            raise AssetError("%s is not a shared object description." % oam)
        fields["oam"] = "&" + oam
    size = oam_size(fields["oam"].lstrip("&").strip())

    camel = name[1:]
    short = re.sub(r"(Sprite)?Template$|^SpriteTemplate_", "", camel) or camel
    blocks: List[List[str]] = []

    def build(seqs, affine) -> str:
        what = "Affine" if affine else ""
        kind = "AffineAnimCmd" if affine else "AnimCmd"
        one, table = "s%sAnim_%s" % (what, short), "s%sAnims_%s" % (what, short)
        names = [one] if len(seqs) == 1 else [
            "%s_%d" % (one, i) for i in range(len(seqs))]
        for w in names + [table]:
            if re.search(r"\b%s\b" % w, cat.masked[rel]):
                raise AssetError("%s is already used in %s." % (w, rel))
        for w, cmds in zip(names, seqs):
            blocks.append(["static const union %s %s[] =" % (kind, w), "{"]
                          + ["    %s," % c for c in _c_commands(cmds, affine)]
                          + ["};"])
        blocks.append(["static const union %s *const %s[] =" % (kind, table), "{"]
                      + ["    %s," % w for w in names] + ["};"])
        return table

    def donor(field_name, other, want):
        t = cat.templates.get(other)
        if t is None:
            raise AssetError("This project has no template %s." % other)
        symbol = t.symbol(field_name)
        seqs = cat.sequences(symbol, t.file)
        try:
            fields[field_name] = reach(symbol, t.file, want)
        except AssetError:
            if seqs is None:
                raise
            fields[field_name] = build(seqs, field_name == "affineAnims")
        return seqs

    if frames is not None:
        seqs = [list(s) for s in frames]
        fields["anims"] = build(seqs, False)
    elif frames_of:
        seqs = donor("anims", frames_of, "frames")
    elif still:
        fields["anims"], seqs = tpl_src.DUMMY_ANIMS, [[("frame", 0, 0, 0, 0)]]
    else:
        seqs = cat.sequences(src.symbol("anims"), rel)
        if src.symbol("anims") == tpl_src.DUMMY_ANIMS:
            seqs = [[("frame", 0, 0, 0, 0)]]
    _check_tiles(seqs, size, sheets[tile_tag], tile_tag)
    if scaling is not None:
        fields["affineAnims"] = build([list(s) for s in scaling], True)
    elif scaling_of:
        donor("affineAnims", scaling_of, "scaling")
    elif no_scaling:
        fields["affineAnims"] = tpl_src.DUMMY_AFFINE

    order = ["tileTag", "paletteTag", "oam", "anims", "images", "affineAnims",
             "callback"]
    order = [k for k in order if fields.get(k)] + [
        k for k in fields if k not in order]
    blocks.append(["const struct SpriteTemplate %s =" % name, "{"]
                  + ["    .%s = %s," % (k, fields[k]) for k in order] + ["};"])
    if before:
        blocks.insert(0, before)
    lines: List[str] = []
    for b in blocks:
        lines += [""] + b
    e.after_line(rel, src.end - 1, lines)
    plan = Plan(root, name)
    if fields["oam"].lstrip("&").startswith("gOamData_AffineOff") and scaling is not None:
        plan.notes.append("Note: this object type does not scale or turn, so the "
                          "scaling is not used. Pick an Affine one to use it.")
    e.fill(plan)
    return plan
