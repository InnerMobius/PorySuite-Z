"""core/pokedex_size.py — model of the Pokédex "Size" comparison page.

The game draws the comparison on the Pokédex area page: the monster's front pic
and the player's front pic, each a 64x64 sprite with normal (not double-size)
affine scaling, standing in a thin frame drawn on background layer 0. Four
numbers per Pokédex entry steer it:

    pokemonScale   affine matrix value for the monster   (256 = 1:1, bigger = smaller)
    pokemonOffset  vertical pixel nudge (y2) for the monster, positive = down
    trainerScale   affine matrix value for the player
    trainerOffset  vertical pixel nudge for the player

Nothing in the engine fits either sprite to the frame and nothing clips them to
it; the frame is only a line drawn ON TOP of the sprites. This module reproduces
that drawing exactly (it reads the frame tiles, the sprite positions and the
player pics from the open project, falling back to stock FireRed's layout where
something cannot be read) so the editor can show what the game shows, and
offers an explicit "auto-fit" calculation that sizes both sprites true to their
heights inside the frame.

Everything here is pure calculation on already-loaded pixel grids. Loading PNGs
(through the sanctioned sprite renderer) happens in :func:`load_grid`.

Pixel grids are ``list[list[int]]`` of 64 rows x 64 ARGB values, where 0 means
transparent (palette index 0) — exactly what the hardware treats as no pixel.
"""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

Grid = List[List[int]]
Color = Tuple[int, int, int]
Box = Tuple[int, int, int, int]          # x0, y0, x1, y1 (inclusive)

SPRITE_PX = 64                           # both pics are 64x64 OAM sprites
NATURAL_SCALE = 256                      # affine 8.8 fixed point: 256 = 1:1

# The player's notional height used to read a monster's height off the drawing
# and to size the two sprites against each other. FireRed's own entries are
# authored around a 14 dm (about 4'7") player; stock FireRed stores no such
# number, but a project that defines POKEDEX_PLAYER_HEIGHT_DM is followed.
PLAYER_HEIGHT_DM = 14

# Auto-fit never shrinks either sprite below this many visible pixels, so a
# tiny monster next to a giant one (or the player next to a giant) stays
# visible. FireRed's own entries do the same (its smallest drawings are 9-10 px).
MIN_VISIBLE_PX = 10


# ── stock FireRed layout (used only where the project's source can't be read) ──

_DEFAULT_MON_POS = (40, 104)
_DEFAULT_PLAYER_POS = (80, 104)
_DEFAULT_FRAME_RECT = (1, 9, 10, 6)       # left, top, width, height (tiles)
_DEFAULT_FRAME_TILES = (29, 30, 31)       # corner, top/bottom edge, side edge
_DEFAULT_TILES_PNG = "graphics/pokedex/national_dex_bgtiles.png"
_DEFAULT_BGPAL = "graphics/pokedex/national_dex_bgpals.pal"
_DEFAULT_SILHOUETTE_PAL = "graphics/pokedex/silhouette_sprite_pal.pal"
_DEFAULT_PAGE_TILE = 1                    # BG3 fill tile behind the page
_FALLBACK_LINE = (197, 180, 139)
_FALLBACK_SILHOUETTE = (82, 82, 82)


def s16(value: int) -> int:
    """A stored u16 as the engine's signed 16-bit field (y2, OAM matrix)."""
    v = int(value) & 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


# ═════════════════════════════════════════════════════════════════════════════
# Page geometry, read from the project
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class SizePage:
    """Where the game draws the comparison and what the frame looks like."""
    mon_pos: Tuple[int, int] = _DEFAULT_MON_POS
    player_pos: Tuple[int, int] = _DEFAULT_PLAYER_POS
    frame_rect: Tuple[int, int, int, int] = _DEFAULT_FRAME_RECT
    frame_tiles: Tuple[int, int, int] = _DEFAULT_FRAME_TILES
    # {(x, y): (r, g, b)} — every opaque pixel of the frame, screen coordinates
    frame_pixels: Dict[Tuple[int, int], Color] = field(default_factory=dict)
    # 8x8 colours of the page background tile (None = plain fallback colour)
    page_tile: Optional[List[List[Color]]] = None
    silhouette: List[Color] = field(default_factory=list)
    interior: Box = (10, 74, 101, 133)
    # notional player height; a project may set POKEDEX_PLAYER_HEIGHT_DM
    player_height_dm: int = PLAYER_HEIGHT_DM
    # what came from the project vs. stock FireRed defaults (for the tooltip)
    notes: List[str] = field(default_factory=list)

    @property
    def ground_y(self) -> int:
        """The row auto-fit stands both sprites on: one pixel above the frame's
        bottom line, the gap FireRed's own entries leave (its player's feet
        sit on screen row 132 with the line at 134)."""
        return self.interior[3] - 1

    @property
    def fit_box(self) -> Box:
        """Where auto-fit keeps every drawn pixel: inside the frame, with the
        same one-pixel gap under the top line as above the floor."""
        x0, y0, x1, _y1 = self.interior
        return (x0, y0 + 1, x1, self.ground_y)


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _incbin_png(src: str, symbol: str, root: str, default_rel: str) -> str:
    """Resolve ``symbol[] = INCBIN_xx("graphics/....4bpp.lz")`` to its PNG/PAL."""
    m = re.search(rf"\b{re.escape(symbol)}\s*\[[^\]]*\]\s*=\s*INCBIN_\w+\(\s*\"([^\"]+)\"",
                  src)
    if m:
        rel = m.group(1)
        for ext in (".4bpp.lz", ".4bpp", ".gbapal.lz", ".gbapal"):
            if rel.endswith(ext):
                base = rel[: -len(ext)]
                cand = base + (".png" if ".4bpp" in ext else ".pal")
                p = os.path.join(root, cand)
                if os.path.isfile(p):
                    return p
    return os.path.join(root, default_rel)


def _read_jasc(path: str, n: int) -> List[Color]:
    try:
        from ui.palette_utils import read_jasc_pal
        return list(read_jasc_pal(path, n) or [])
    except Exception:
        return []


def _tile_indices(png_path: str) -> Optional[List[List[int]]]:
    """Palette indices of a 4bpp tile sheet (rows of ints), or None."""
    try:
        from PyQt6.QtGui import QImage
    except Exception:
        return None
    if not os.path.isfile(png_path):
        return None
    img = QImage(png_path)
    if img.isNull() or img.format() != QImage.Format.Format_Indexed8:
        return None
    return [[img.pixelIndex(x, y) for x in range(img.width())]
            for y in range(img.height())]


def _tile(sheet: List[List[int]], tile: int, hflip=False, vflip=False):
    cols = len(sheet[0]) // 8 if sheet and sheet[0] else 0
    if cols == 0:
        return None
    tx, ty = (tile % cols) * 8, (tile // cols) * 8
    if ty + 8 > len(sheet):
        return None
    rows = [sheet[ty + y][tx:tx + 8] for y in range(8)]
    if hflip:
        rows = [list(reversed(r)) for r in rows]
    if vflip:
        rows = list(reversed(rows))
    return rows


def read_size_page(root: str) -> SizePage:
    """Read the size page's layout from the project's ``src/pokedex_screen.c``
    and its Pokédex background graphics. Anything that can't be read falls back
    to stock FireRed and is listed in ``SizePage.notes``."""
    page = SizePage()
    src_path = os.path.join(root or "", "src", "pokedex_screen.c")
    src = _strip_c_comments(_read(src_path))
    config = _strip_c_comments(_read(os.path.join(root or "", "include", "config.h")))
    # Plain numeric #defines, so `left = SIZE_FRAME_LEFT;` reads like `left = 1;`.
    defines = {}
    for n, v in re.findall(
            r"^\s*#\s*define\s+(\w+)\s+\(?\s*(-?(?:0x[0-9A-Fa-f]+|\d+))\s*\)?\s*$",
            config + "\n" + src, re.M):
        try:
            defines[n] = int(v, 16) if "x" in v.lower() else int(v)
        except ValueError:
            pass

    def num(tok):
        tok = tok.strip()
        if re.fullmatch(r"-?\d+", tok):
            return int(tok)
        return defines.get(tok)

    if defines.get("POKEDEX_PLAYER_HEIGHT_DM", 0) > 0:
        page.player_height_dm = defines["POKEDEX_PLAYER_HEIGHT_DM"]

    _V = r"(-?\w+)"          # a number or a #define name
    # Sprite positions: the size comparison's CreateMonPicSprite / CreateTrainerPicSprite.
    m = re.search(rf"CreateMonPicSprite_HandleDeoxys\([^;]*?,\s*{_V}\s*,\s*{_V}\s*,"
                  r"\s*\w+\s*,\s*0x[Ff]{4}\s*\)", src)
    pos = (num(m.group(1)), num(m.group(2))) if m else (None, None)
    if None not in pos:
        page.mon_pos = pos
    else:
        page.notes.append("monster position: FireRed default")
    m = re.search(r"CreateTrainerPicSprite\(\s*PlayerGenderToFrontTrainerPicId\([^;]*?\)\s*,"
                  rf"\s*\w+\s*,\s*{_V}\s*,\s*{_V}\s*,", src)
    pos = (num(m.group(1)), num(m.group(2))) if m else (None, None)
    if None not in pos:
        page.player_pos = pos
    else:
        page.notes.append("player position: FireRed default")

    # Frame rectangle on BG0: width/height/left/top assignments right before the
    # corner tile is placed at (left, top).
    m = re.search(
        rf"width\s*=\s*{_V}\s*;\s*height\s*=\s*{_V}\s*;\s*left\s*=\s*{_V}\s*;"
        rf"\s*top\s*=\s*{_V}\s*;\s*FillBgTilemapBufferRect_Palette0\(\s*0\s*,\s*{_V}\s*,"
        r"\s*left\s*,\s*top\s*,\s*1\s*,\s*1\s*\)", src)
    vals = [num(g) for g in m.groups()] if m else [None]
    if None not in vals:
        w, h, l, t, corner = vals
        page.frame_rect = (l, t, w, h)
        tail = src[m.end(): m.end() + 1500]
        me = re.search(rf"Palette0\(\s*0\s*,\s*{_V}\s*,\s*left\s*\+\s*1\s*,\s*top\s*,", tail)
        ms = re.search(rf"Palette0\(\s*0\s*,\s*{_V}\s*,\s*left\s*,\s*top\s*\+\s*1\s*,", tail)
        edge = num(me.group(1)) if me else None
        side = num(ms.group(1)) if ms else None
        page.frame_tiles = (corner, corner + 1 if edge is None else edge,
                            corner + 2 if side is None else side)
    else:
        page.notes.append("frame position: FireRed default")

    tiles_png = _incbin_png(src, "sNatDexTiles", root or "", _DEFAULT_TILES_PNG)
    bgpal = _incbin_png(src, "sNationalDexPalette", root or "", _DEFAULT_BGPAL)
    silpal = _incbin_png(src, "sPalette_Silhouette", root or "", _DEFAULT_SILHOUETTE_PAL)

    page.silhouette = _read_jasc(silpal, 16)
    if len(page.silhouette) < 16:
        page.silhouette = [(0, 0, 0)] + [_FALLBACK_SILHOUETTE] * 15
        page.notes.append("silhouette colour: FireRed default")
    pal = _read_jasc(bgpal, 16)
    sheet = _tile_indices(tiles_png)

    l, t, w, h = page.frame_rect
    corner, hedge, vedge = page.frame_tiles
    placements = [(l, t, corner, False, False), (l + 1 + w, t, corner, True, False),
                  (l, t + 1 + h, corner, False, True), (l + 1 + w, t + 1 + h, corner, True, True)]
    for i in range(w):
        placements += [(l + 1 + i, t, hedge, False, False),
                       (l + 1 + i, t + 1 + h, hedge, False, True)]
    for j in range(h):
        placements += [(l, t + 1 + j, vedge, False, False),
                       (l + 1 + w, t + 1 + j, vedge, True, False)]

    if sheet and len(pal) >= 16:
        for (tx, ty, tile, hf, vf) in placements:
            px = _tile(sheet, tile, hf, vf)
            if px is None:
                continue
            for y in range(8):
                for x in range(8):
                    idx = px[y][x]
                    if idx:
                        page.frame_pixels[(tx * 8 + x, ty * 8 + y)] = pal[idx]
        bg = _tile(sheet, _DEFAULT_PAGE_TILE)
        if bg:
            page.page_tile = [[pal[i] for i in row] for row in bg]
    if not page.frame_pixels:
        page.notes.append("frame graphics: FireRed default line")
        x0, y0 = l * 8, t * 8
        x1, y1 = (l + 2 + w) * 8 - 1, (t + 2 + h) * 8 - 1
        for x in range(x0 + 1, x1):
            page.frame_pixels[(x, y0 + 1)] = _FALLBACK_LINE
            page.frame_pixels[(x, y1 - 1)] = _FALLBACK_LINE
        for y in range(y0 + 1, y1):
            page.frame_pixels[(x0 + 1, y)] = _FALLBACK_LINE
            page.frame_pixels[(x1 - 1, y)] = _FALLBACK_LINE

    page.interior = _interior(page)
    return page


def _interior(page: SizePage) -> Box:
    """The open area inside the frame line: walk inward from the frame's
    outer tile edge along its middle row/column until the line is passed."""
    l, t, w, h = page.frame_rect
    ox0, oy0 = l * 8, t * 8
    ox1, oy1 = (l + 2 + w) * 8 - 1, (t + 2 + h) * 8 - 1
    mx, my = (ox0 + ox1) // 2, (oy0 + oy1) // 2
    fp = page.frame_pixels

    def walk(start, stop, step, horizontal):
        last_line = None
        for v in range(start, stop, step):
            key = (v, my) if horizontal else (mx, v)
            if key in fp:
                last_line = v
            elif last_line is not None:
                return v
        return start + step * 8      # no line found: one tile in

    return (walk(ox0, ox1, 1, True), walk(oy0, oy1, 1, False),
            walk(ox1, ox0, -1, True), walk(oy1, oy0, -1, False))


# ═════════════════════════════════════════════════════════════════════════════
# Exact sprite drawing (GBA OBJ affine, normal size)
# ═════════════════════════════════════════════════════════════════════════════

def art_bounds(grid: Optional[Grid]) -> Optional[Box]:
    """Bounding box of the non-transparent pixels of a 64x64 pic."""
    if not grid:
        return None
    rows = [y for y, r in enumerate(grid) if any(r)]
    if not rows:
        return None
    cols = [x for x in range(len(grid[0])) if any(r[x] for r in grid)]
    return (cols[0], rows[0], cols[-1], rows[-1])


def draw_sprite(grid: Optional[Grid], pos: Tuple[int, int], scale: int,
                y2: int) -> List[Tuple[int, int, int]]:
    """Screen pixels ``(x, y, argb)`` the hardware draws for a 64x64 sprite
    whose centre is at *pos*, with affine matrix (scale, 0, 0, scale) and
    vertical nudge *y2* — exactly as the Pokédex size page sets it up.

    Normal (not double-size) affine: the drawing area is the sprite's own
    64x64 box; each box pixel samples texel ``((a * d) >> 8) + 32`` where d
    is its distance from the box centre. Texels outside the pic are blank.
    """
    if not grid:
        return []
    a = s16(scale)
    box_x = (pos[0] - SPRITE_PX // 2) & 0x1FF          # OAM x is 9 bits
    if box_x >= 256:
        box_x -= 512
    box_y = (pos[1] + s16(y2) - SPRITE_PX // 2) & 0xFF  # OAM y is 8 bits
    if box_y + SPRITE_PX > 256:
        box_y -= 256
    half = SPRITE_PX // 2
    cols = [((a * (x - half)) >> 8) + half for x in range(SPRITE_PX)]
    out = []
    for y in range(SPRITE_PX):
        ty = ((a * (y - half)) >> 8) + half
        if not 0 <= ty < SPRITE_PX:
            continue
        row = grid[ty]
        for x, tx in enumerate(cols):
            if 0 <= tx < SPRITE_PX:
                v = row[tx]
                if v:
                    out.append((box_x + x, box_y + y, v))
    return out


def drawn_bounds(grid: Optional[Grid], pos: Tuple[int, int], scale: int,
                 y2: int) -> Optional[Box]:
    px = draw_sprite(grid, pos, scale, y2)
    if not px:
        return None
    xs = [p[0] for p in px]
    ys = [p[1] for p in px]
    return (min(xs), min(ys), max(xs), max(ys))


def overflow(page: SizePage, box: Optional[Box]) -> Dict[str, int]:
    """How many pixels a drawn sprite reaches past the open frame, per side
    (only sides that overflow are listed)."""
    if box is None:
        return {}
    ix0, iy0, ix1, iy1 = page.interior
    out = {"above": iy0 - box[1], "below": box[3] - iy1,
           "left": ix0 - box[0], "right": box[2] - ix1}
    return {k: v for k, v in out.items() if v > 0}


def comparison_height_dm(page: SizePage, mon: Optional[Grid], mon_scale: int,
                         player: Optional[Grid], player_scale: int,
                         player_height_dm: Optional[int] = None) -> Optional[int]:
    """The height the drawing makes the monster look, judged against the player."""
    if not player_height_dm:
        player_height_dm = page.player_height_dm
    mb = drawn_bounds(mon, page.mon_pos, mon_scale, 0)
    pb = drawn_bounds(player, page.player_pos, player_scale, 0)
    if mb is None or pb is None:
        return None
    mh, ph = mb[3] - mb[1] + 1, pb[3] - pb[1] + 1
    return max(1, round(player_height_dm * mh / ph))


# ═════════════════════════════════════════════════════════════════════════════
# Auto-fit
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class FitResult:
    values: Dict[str, int]                # pokemonScale/pokemonOffset/trainerScale/trainerOffset
    fits: bool
    notes: List[str] = field(default_factory=list)


def auto_fit(page: SizePage, mon: Optional[Grid], height_dm: int,
             players: Sequence[Optional[Grid]],
             player_height_dm: Optional[int] = None,
             min_px: int = MIN_VISIBLE_PX) -> Optional[FitResult]:
    """Size the monster and the player true to their heights, inside the frame.

    Both sprites get the same pixels-per-decimetre, never enlarged past their
    natural art size; the shared value is lowered until every drawn pixel of
    both sprites (all player pics given — one value serves either gender) sits
    inside the frame, and each is nudged down so its lowest drawn pixel stands
    on the frame's floor row. Neither sprite is shrunk below *min_px* visible
    pixels, so a giant keeps a visible player beside it (proportion gives way).

    Returns None when the monster or every player pic is missing.
    """
    if not player_height_dm:
        player_height_dm = page.player_height_dm
    players = [p for p in players if p]
    mb0 = art_bounds(mon)
    pbs = [art_bounds(p) for p in players]
    if mb0 is None or not players or any(b is None for b in pbs):
        return None
    h_mon = max(int(height_dm or 0), 1)
    m_occ = mb0[3] - mb0[1] + 1
    p_occ = max(b[3] - b[1] + 1 for b in pbs)
    ix0, iy0, ix1, iy1 = page.fit_box
    ground = page.ground_y

    def scale_for(occ, h, c):
        s = max(NATURAL_SCALE, round(NATURAL_SCALE * occ / (c * h)))
        floor_scale = max(NATURAL_SCALE, (NATURAL_SCALE * occ) // max(min_px, 1))
        return min(s, floor_scale)

    c = min(m_occ / h_mon, p_occ / player_height_dm)
    last = None
    best = None
    for _ in range(600):
        ms = scale_for(m_occ, h_mon, c)
        ps = scale_for(p_occ, player_height_dm, c)
        if (ms, ps) != last:
            last = (ms, ps)
            mbb = drawn_bounds(mon, page.mon_pos, ms, 0)
            pbbs = [drawn_bounds(p, page.player_pos, ps, 0) for p in players]
            if mbb is None or any(b is None for b in pbbs):
                return None
            moff = ground - mbb[3]
            poff = ground - max(b[3] for b in pbbs)
            boxes = [(mbb[0], mbb[1] + moff, mbb[2], mbb[3] + moff)]
            boxes += [(b[0], b[1] + poff, b[2], b[3] + poff) for b in pbbs]
            ok = all(b[0] >= ix0 and b[1] >= iy0 and b[2] <= ix1 and b[3] <= iy1
                     for b in boxes)
            best = FitResult({"pokemonScale": ms, "pokemonOffset": moff,
                              "trainerScale": ps, "trainerOffset": poff}, ok)
            if ok:
                break
            at_floor = (ms == scale_for(m_occ, h_mon, 1e-9)
                        and ps == scale_for(p_occ, player_height_dm, 1e-9))
            if at_floor:
                break
        c *= 0.985
    if best is None:
        return None
    mon_px = m_occ * NATURAL_SCALE / best.values["pokemonScale"]
    ply_px = p_occ * NATURAL_SCALE / best.values["trainerScale"]
    want = h_mon / player_height_dm
    if abs(mon_px / ply_px - want) > 0.15 * want:
        best.notes.append("not true to height: kept both at least "
                          f"{min_px} px tall so neither disappears")
    if not best.fits:
        best.notes.append("the art could not be made to fit the frame completely")
    return best


# ═════════════════════════════════════════════════════════════════════════════
# Which player pics, and is this project scaling automatically?
# ═════════════════════════════════════════════════════════════════════════════

def player_pic_paths(root: str) -> Dict[str, str]:
    """``{"male": png, "female": png}`` — the front pics the size page uses.

    The engine asks ``PlayerGenderToFrontTrainerPicId(gender, TRUE)``, which in
    FireRed looks the player's facility class up in ``gFacilityClassToPicIndex``.
    Both lookups are read from the project; stock names are the fallback."""
    root = root or ""
    fac = {"male": "FACILITY_CLASS_RED", "female": "FACILITY_CLASS_LEAF"}
    src = _strip_c_comments(_read(os.path.join(root, "src", "trainer_pokemon_sprites.c")))
    m = re.search(r"PlayerGenderToFrontTrainerPicId\s*\([^)]*\)\s*\{(.*?)\n\}", src, re.S)
    if m:
        body = m.group(1)
        found = re.findall(r"gFacilityClassToPicIndex\[\s*(\w+)\s*\]", body)
        mf = re.search(r"gender\s*!=\s*MALE\s*\)\s*return\s+gFacilityClassToPicIndex\[\s*(\w+)", body)
        if mf and len(found) >= 2:
            fac["female"] = mf.group(1)
            fac["male"] = next((f for f in found if f != mf.group(1)), fac["male"])
    out: Dict[str, str] = {}
    try:
        from ui.trainer_class_editor import (_parse_facility_lookups,
                                             _parse_trainer_pic_paths)
        fac_to_pic, _ = _parse_facility_lookups(root)
        pic_paths = _parse_trainer_pic_paths(root)
        for g, fc in fac.items():
            p = pic_paths.get(fac_to_pic.get(fc, ""))
            if p and os.path.isfile(p):
                out[g] = p
    except Exception:
        pass
    stock = {"male": "red_front_pic.png", "female": "leaf_front_pic.png"}
    for g, name in stock.items():
        if g not in out:
            p = os.path.join(root, "graphics", "trainers", "front_pics", name)
            if os.path.isfile(p):
                out[g] = p
    return out


@dataclass
class ScalingMode:
    automatic: bool          # True: the game ignores the four stored values
    detail: str              # plain-English reason, shown in the editor


_AUTO_DEFINE = "POKEDEX_SIZE_AUTO_FIT"
_SIZE_FIELDS = ("pokemonScale", "pokemonOffset", "trainerScale", "trainerOffset")


def detect_scaling_mode(root: str) -> ScalingMode:
    """Does this project's engine use the four stored size values?

    * ``#define POKEDEX_SIZE_AUTO_FIT TRUE`` (or 1) in ``include/config.h``
      (or another top-level header), AND engine code under ``src/`` that
      checks it -> automatic; the stored values are ignored.
    * No C file under ``src/`` (data tables excluded) reads any of the four
      fields -> nothing uses them either.
    * Otherwise the game draws exactly the stored values.
    """
    root = root or ""
    inc = os.path.join(root, "include")
    headers = [os.path.join(inc, "config.h")] + sorted(glob.glob(os.path.join(inc, "*.h")))
    define_val = None
    define_file = ""
    for h in headers:
        text = _strip_c_comments(_read(h))
        m = re.search(rf"^\s*#\s*define\s+{_AUTO_DEFINE}\s+\(?\s*(\w+)\s*\)?", text, re.M)
        if m:
            define_val, define_file = m.group(1), os.path.relpath(h, root).replace(os.sep, "/")
            break
    c_files = sorted(glob.glob(os.path.join(root, "src", "*.c")))
    uses_define = False
    reads_fields = False
    for c in c_files:
        text = _read(c)
        if _AUTO_DEFINE in text:
            uses_define = True
        if not reads_fields and any(f in text for f in _SIZE_FIELDS):
            body = _strip_c_comments(text)
            # the Pokédex data table itself is #included into pokedex_screen.c;
            # a reference outside it is a real read
            reads_fields = any(re.search(rf"[.>]\s*{f}\b", body) for f in _SIZE_FIELDS)
        if uses_define and reads_fields:
            break
    on = (define_val or "").upper() in ("TRUE", "1")
    if on and uses_define:
        return ScalingMode(True, f"{_AUTO_DEFINE} is TRUE in {define_file}: the game "
                                 "sizes the comparison itself from Height and the "
                                 "sprites' art, and does not use these four values.")
    if c_files and not reads_fields:
        return ScalingMode(True, "No code in this project's src/ folder reads these "
                                 "four values, so the game does not use them.")
    if on and not uses_define:
        return ScalingMode(False, f"{_AUTO_DEFINE} is set in {define_file}, but no code "
                                  "under src/ checks it, so the game still draws "
                                  "these four values.")
    return ScalingMode(False, "The game draws exactly these four values.")


# ═════════════════════════════════════════════════════════════════════════════
# Loading a pic as a grid
# ═════════════════════════════════════════════════════════════════════════════

def grid_from_image(img) -> Optional[Grid]:
    """First 64x64 frame of an ARGB QImage, transparent pixels as 0."""
    if img is None or img.isNull():
        return None
    try:
        from PyQt6.QtGui import QImage
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
    except Exception:
        return None
    w, h = min(SPRITE_PX, img.width()), min(SPRITE_PX, img.height())
    grid = [[0] * SPRITE_PX for _ in range(SPRITE_PX)]
    for y in range(h):
        row = grid[y]
        for x in range(w):
            v = img.pixel(x, y)
            if (v >> 24) & 0xFF:
                row[x] = v | 0xFF000000
    return grid


def load_grid(path: Optional[str], palette: Optional[List[Color]], *,
              silhouette: bool = False) -> Optional[Grid]:
    """Load a front pic's first frame through the sanctioned sprite renderer,
    with palette slot 0 transparent like the hardware. *palette* decides the
    colours (pass the page's silhouette palette with ``silhouette=True`` to see
    what the game shows; a non-indexed PNG is then painted in its slot 1)."""
    if not path or not os.path.isfile(path):
        return None
    try:
        from core.sprite_render import reskin_indexed_png
        pm = reskin_indexed_png(path, palette) if palette else None
        if pm is not None and not pm.isNull():
            return grid_from_image(pm.toImage())
        # Not an indexed PNG: the colour at (0,0) is the background.
        from PyQt6.QtGui import QImage
        img = QImage(path)
        if img.isNull():
            return None
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
        bg = img.pixel(0, 0) & 0x00FFFFFF
        grid = grid_from_image(img)
        if grid is None:
            return None
        flat = palette[1] if silhouette and palette and len(palette) > 1 else None
        for row in grid:
            for x, v in enumerate(row):
                if (v & 0x00FFFFFF) == bg:
                    row[x] = 0
                elif flat is not None:
                    row[x] = 0xFF000000 | (flat[0] << 16) | (flat[1] << 8) | flat[2]
        return grid
    except Exception:
        return None
