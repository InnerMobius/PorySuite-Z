"""Item Animation Positions - a visual editor for the special item-use scene.

Opened from the Pokemon editor's Graphics tab ("Item Animation Positions...").
It previews the scene the game plays when a TM/HM or an ordinary item is used
on a party monster from the bag, built from the OPEN project's own files:

* the scene background (tiles, tilemap and the TM/HM or normal palette named
  by the project's scene source),
* the species' real front sprite through the palette bus (unsaved palette
  edits included),
* the item's real icon and palette,
* the engine's own integer positioning maths (``core.special_anim_positions``).

Edits stay in this window until Apply, which stages them in the Graphics tab's
data cache exactly like the tab's other positioning fields; File > Save writes
them. Cancel throws away whatever was not applied. Opening the window, looking
at species and switching modes never changes anything.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from array import array
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QPointF, QRectF, QEvent, QObject, pyqtSignal
from PyQt6.QtGui import (
    QColor, QImage, QPainter, QPen, QBrush, QKeyEvent, QMouseEvent, QPalette,
)
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QSpinBox, QComboBox, QPushButton, QCheckBox, QGroupBox, QScrollArea,
    QRadioButton, QButtonGroup, QMessageBox, QFrame,
    QAbstractSpinBox, QAbstractSlider, QSlider,
)

from core.special_anim_positions import (
    SpecialAnimPositions, SceneGeometry, ROLE_TMHM_X, ROLE_TMHM_Y,
    ROLE_Y_OFFSET, ROLE_ITEM_X, ROLE_ITEM_Y, SCREEN_W, SCREEN_H, MON_PIC,
    ITEM_OAM, _read_bytes, _decode, _mask_comments, _function_body,
)
from core.sprite_palette_bus import get_bus, CAT_POKEMON, CAT_ITEM_ICON
from core.sprite_render import load_sprite_pixmap, mon_sheet_frame

_log = logging.getLogger("PorySuite.ItemAnimPositions")

MODE_TMHM = "tmhm"
MODE_ITEM = "item"

_DIRTY_COLOR = QColor("#3d2e00")


def _set_spin_dirty(spin: QSpinBox, dirty: bool) -> None:
    """Tint a spin box's text area amber, or clear the tint.

    Done through the inner line edit's palette, never a stylesheet: a
    stylesheet hands the spin box to Qt's stylesheet renderer, whose size
    differs from the native Windows style (26 px tall becomes 22), so the box
    shrank whenever a value changed and grew back when it was restored.
    """
    if bool(spin.property("dirty")) == dirty:
        return
    spin.setProperty("dirty", dirty)
    edit = spin.lineEdit()
    if dirty:
        pal = edit.palette()
        pal.setColor(QPalette.ColorRole.Base, _DIRTY_COLOR)
        pal.setColor(QPalette.ColorRole.Window, _DIRTY_COLOR)
        edit.setPalette(pal)
        edit.setAutoFillBackground(True)
    else:
        edit.setAutoFillBackground(False)
        edit.setPalette(QPalette())   # back to the inherited theme palette


class _ModeGroup(QGroupBox):
    """Group box that can be outlined as the active mode.

    The outline is painted here rather than set with a stylesheet: a
    stylesheet on the group box hands every spin box inside it to Qt's
    stylesheet renderer, which makes them shorter (23 px tall becomes 19),
    so switching mode used to resize the boxes.
    """

    _ACTIVE = QColor("#4fc3f7")

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(title, parent)
        self._active = False

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.update()

    def is_active(self) -> bool:
        return self._active

    def paintEvent(self, ev) -> None:   # noqa: N802 (Qt override)
        super().paintEvent(ev)
        if not self._active:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(self._ACTIVE, 1.5))
        top = self.fontMetrics().height() // 2
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, top, -1, -1), 4, 4)
        p.end()


# ═════════════════════════════════════════════════════════════════════════════
# Project assets
# ═════════════════════════════════════════════════════════════════════════════

def _incbins(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for m in re.finditer(r"\b(\w+)\s*\[\s*\]\s*=\s*INCBIN_U(?:8|16|32)\s*\(\s*"
                         r"\"([^\"]+)\"", text):
        out[m.group(1)] = m.group(2)
    return out


def _source_file(root: str, rel: str, exts: List[Tuple[str, str]]) -> str:
    """First existing editable source for an INCBIN path."""
    for suffix, repl in exts:
        if rel.endswith(suffix):
            p = os.path.join(root, rel[: -len(suffix)] + repl)
            if os.path.isfile(p):
                return p
    p = os.path.join(root, rel)
    return p if os.path.isfile(p) else ""


class SceneAssets:
    """The scene background for both modes, resolved from the scene source."""

    def __init__(self, root: str, scene_path: str):
        self.root = root
        self.notes: List[str] = []
        self.bg: Dict[str, Optional[QImage]] = {MODE_TMHM: None,
                                                MODE_ITEM: None}
        raw = _read_bytes(scene_path) if scene_path else None
        if raw is None:
            self.notes.append("The scene source was not found, so the "
                              "background is left black.")
            return
        text = _decode(raw)
        inc = _incbins(_mask_comments(text))
        gfx = tilemap = pal_item = pal_tm = ""
        span = _function_body(text, "LoadBgGfxByAnimType")
        body = _mask_comments(text[span[0]:span[1]]) if span else ""
        m = re.search(r"CopyToBgTilemapBuffer\s*\(\s*\d+\s*,\s*(\w+)", body)
        tilemap = inc.get(m.group(1), "") if m else ""
        m = re.search(r"DecompressAndCopyTileDataToVram\s*\(\s*\d+\s*,\s*(\w+)",
                      body)
        gfx = inc.get(m.group(1), "") if m else ""
        # if (animType != PSA_ITEM_ANIM_TYPE_TMHM) LoadPalette(normal) else (tm)
        pals = re.findall(r"LoadPalette\s*\(\s*(\w+)", body)
        if len(pals) >= 2:
            pal_item, pal_tm = inc.get(pals[0], ""), inc.get(pals[1], "")
        if not (gfx and tilemap and pal_item and pal_tm):
            self.notes.append("The scene's background files could not all be "
                              "read from its source, so the background may "
                              "be missing.")
        gfx_p = _source_file(root, gfx, [(".4bpp.lz", ".png"),
                                         (".4bpp", ".png")]) if gfx else ""
        map_p = _source_file(root, tilemap, [(".bin.lz", ".bin")]) \
            if tilemap else ""
        for mode, rel in ((MODE_ITEM, pal_item), (MODE_TMHM, pal_tm)):
            pal_p = _source_file(root, rel, [(".gbapal.lz", ".pal"),
                                             (".gbapal", ".pal")]) if rel else ""
            self.bg[mode] = self._render(gfx_p, map_p, pal_p)

    def _render(self, gfx: str, tmap: str, pal: str) -> Optional[QImage]:
        if not (gfx and tmap and pal):
            return None
        try:
            from core.tilemap_data import (
                Tilemap, TileSheet, PaletteSet, render_tilemap)
            tm = Tilemap.from_file(tmap, width=32)   # 32-tile BG screen
            sheet = TileSheet.from_file(gfx)
            pals = PaletteSet()
            pals_loaded = PaletteSet.from_pal_files([pal])
            # LoadPalette(..., BG_PLTT_ID(0), ...) - palette bank 0 onward.
            for i, p in enumerate(pals_loaded.palettes):
                pals.set_palette_at(i, p)
            img = render_tilemap(tm, sheet, pals)
            out = QImage(SCREEN_W, SCREEN_H, QImage.Format.Format_RGB32)
            out.fill(QColor(*pals.get_color(0, 0)))
            p = QPainter(out)
            p.drawImage(0, 0, img)      # BG3 scroll is (0, 0)
            p.end()
            return out
        except Exception:
            _log.exception("scene background render failed")
            return None


def _item_icon_index(root: str) -> Tuple[Dict[str, Tuple[str, str]],
                                         List[str], List[str]]:
    """(item -> (icon_sym, pal_sym), tm/hm items, all items) in the order of
    the project's icon table."""
    try:
        from ui.items_tab_widget import _parse_item_icon_full
        item_syms = _parse_item_icon_full(root)[0]
    except Exception:
        _log.exception("item icon table parse failed")
        return {}, [], []
    raw = _read_bytes(os.path.join(root, "src", "data", "item_icon_table.h"))
    order: List[str] = []
    if raw:
        for m in re.finditer(r"\[\s*(ITEM_\w+)\s*\]",
                             _mask_comments(_decode(raw))):
            if m.group(1) not in order:
                order.append(m.group(1))
    order = [i for i in order if i in item_syms and i != "ITEM_NONE"]
    # The engine plays the TM/HM scene for ITEM_TM01..ITEM_HM08.
    tm: List[str] = []
    if "ITEM_TM01" in order and "ITEM_HM08" in order:
        a, b = order.index("ITEM_TM01"), order.index("ITEM_HM08")
        tm = order[a:b + 1]
    if not tm:
        tm = [i for i in order if re.match(r"ITEM_(TM|HM)\d", i)]
    return item_syms, tm, order


def _pretty(const: str) -> str:
    s = const
    for pre in ("ITEM_", "SPECIES_"):
        if s.startswith(pre):
            s = s[len(pre):]
    return s.replace("_", " ").title() if not re.match(r"(TM|HM)\d", s) else s


# ═════════════════════════════════════════════════════════════════════════════
# GBA-accurate sprite drawing
# ═════════════════════════════════════════════════════════════════════════════

def _argb(img: Optional[QImage], w: int, h: int) -> Optional[List[int]]:
    """w*h ARGB values (0 = transparent) of the top-left of *img*."""
    if img is None or img.isNull():
        return None
    canvas = QImage(w, h, QImage.Format.Format_ARGB32)
    canvas.fill(0)
    p = QPainter(canvas)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    p.drawImage(0, 0, img.convertToFormat(QImage.Format.Format_ARGB32))
    p.end()
    return _image_words(canvas)


def _image_words(img: QImage) -> List[int]:
    """Pixels of a 32-bit QImage as a flat list of 0xAARRGGBB words."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    ptr = img.constBits()
    ptr.setsize(img.sizeInBytes())
    words = array("I")
    words.frombytes(bytes(ptr))
    if sys.byteorder != "little":
        words.byteswap()
    w, h, bpl = img.width(), img.height(), img.bytesPerLine() // 4
    if bpl == w:
        return list(words)
    return [words[y * bpl + x] for y in range(h) for x in range(w)]


def _words_image(words: List[int], w: int, h: int) -> QImage:
    arr = array("I", words)
    if sys.byteorder != "little":
        arr.byteswap()
    return QImage(arr.tobytes(), w, h, w * 4,
                  QImage.Format.Format_ARGB32).copy()


def _blit_affine(dst: List[int], src: Optional[List[int]], w: int, h: int,
                 ox: int, oy: int, pa: int, opacity: float = 1.0) -> None:
    """Draw a w*h sprite with AFFINE_DOUBLE: a 2w*2h box whose top-left is
    (ox, oy). Each screen pixel samples texture ((pa * d) >> 8) + size/2,
    d measured from the box centre - the OBJ affine hardware's rule.
    *opacity* below 1 blends the sprite over what is already drawn (a
    viewing aid only; the game draws sprites solid)."""
    if src is None:
        return
    a = max(0, min(256, int(round(opacity * 256))))
    if a <= 0:
        return
    cols = []
    for bx in range(2 * w):
        sx = ox + bx
        if not (0 <= sx < SCREEN_W):
            continue
        tx = ((pa * (bx - w)) >> 8) + w // 2
        if 0 <= tx < w:
            cols.append((sx, tx))
    if not cols:
        return
    for by in range(2 * h):
        sy = oy + by
        if not (0 <= sy < SCREEN_H):
            continue
        ty = ((pa * (by - h)) >> 8) + h // 2
        if not (0 <= ty < h):
            continue
        base_s, base_d = ty * w, sy * SCREEN_W
        for sx, tx in cols:
            px = src[base_s + tx]
            if not px >> 24:
                continue
            if a >= 256:
                dst[base_d + sx] = px
                continue
            d = dst[base_d + sx]
            b = 256 - a
            r = (((px >> 16) & 0xFF) * a + ((d >> 16) & 0xFF) * b) >> 8
            g = (((px >> 8) & 0xFF) * a + ((d >> 8) & 0xFF) * b) >> 8
            bl = ((px & 0xFF) * a + (d & 0xFF) * b) >> 8
            dst[base_d + sx] = 0xFF000000 | (r << 16) | (g << 8) | bl


# ═════════════════════════════════════════════════════════════════════════════
# Preview canvas
# ═════════════════════════════════════════════════════════════════════════════

class ScenePreview(QWidget):
    """The 240x160 scene at an integer magnification, with overlays."""

    dragged = pyqtSignal(float, float, bool)   # GBA px from press, finished
    nudged = pyqtSignal(int, int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.mag = 3
        self.show_guides = True
        self.show_bounds = False
        self.drag_enabled = True
        # ordinary-item placement aid: a cross over the whole icon
        self.item_crosshair = False
        self._frame: Optional[QImage] = None
        self._geo = SceneGeometry()
        self._closeness = 0
        self._mon_c = (120, 72)
        self._item_c = (124, 72)
        self._yoff = 32
        self._icon_center = (120.0, 72.0)
        self._press: Optional[QPointF] = None
        self._update_size()

    # -- composition --------------------------------------------------------
    def set_scene(self, bg: Optional[QImage], mon: Optional[List[int]],
                  item: Optional[List[int]], geo: SceneGeometry,
                  closeness: int, yoff: int, x: int, y: int,
                  item_opacity: float = 1.0) -> None:
        self._geo, self._closeness, self._yoff = geo, closeness, yoff
        s = geo.scale(closeness)
        pa = geo.matrix_pa(s)
        self._mon_c = geo.mon_center(closeness, yoff)
        self._item_c = geo.item_center(closeness, yoff, x, y)
        # the 24x24 icon fills texels 0..23 of the 32x32 sprite
        k = s / 256.0
        self._icon_center = (self._item_c[0] + (12 - 16) * k,
                             self._item_c[1] + (12 - 16) * k)
        if (bg is not None and not bg.isNull()
                and bg.width() == SCREEN_W and bg.height() == SCREEN_H):
            buf = [w | 0xFF000000 for w in _image_words(bg)]
        else:
            buf = [0xFF000000] * (SCREEN_W * SCREEN_H)
        # draw order: the item (subpriority 1) is in front of the mon (4)
        mx, my = geo.oam_corner(self._mon_c[0], self._mon_c[1], MON_PIC)
        for cx, cy in geo.screen_copies(mx, my):
            _blit_affine(buf, mon, MON_PIC, MON_PIC, cx, cy, pa)
        ix, iy = geo.oam_corner(self._item_c[0], self._item_c[1], ITEM_OAM)
        for cx, cy in geo.screen_copies(ix, iy):
            _blit_affine(buf, item, ITEM_OAM, ITEM_OAM, cx, cy, pa,
                         item_opacity)
        self._frame = _words_image(buf, SCREEN_W, SCREEN_H)
        self.update()

    def set_mag(self, mag: int) -> None:
        self.mag = max(1, int(mag))
        self._update_size()
        self.update()

    def _update_size(self) -> None:
        self.setFixedSize(SCREEN_W * self.mag, SCREEN_H * self.mag)

    # -- painting -----------------------------------------------------------
    def _to_w(self, x: float, y: float) -> QPointF:
        return QPointF(x * self.mag, y * self.mag)

    def _mon_px_to_screen(self, u: float, v: float) -> Tuple[float, float]:
        """Monster sprite pixel (u, v) -> screen, at the current zoom."""
        k = self._geo.scale(self._closeness) / 256.0
        return (self._mon_c[0] + (u - MON_PIC / 2) * k,
                self._mon_c[1] + (v - MON_PIC / 2) * k)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        if self._frame is not None:
            p.drawImage(QRectF(0, 0, SCREEN_W * self.mag,
                               SCREEN_H * self.mag), self._frame)
        k = self._geo.scale(self._closeness) / 256.0
        if self.show_guides:
            pen = QPen(QColor(0, 255, 255, 70))
            pen.setWidth(1)
            p.setPen(pen)
            for i in range(0, MON_PIC + 1, 8):
                a = self._mon_px_to_screen(i, 0)
                b = self._mon_px_to_screen(i, MON_PIC)
                p.drawLine(self._to_w(*a), self._to_w(*b))
                a = self._mon_px_to_screen(0, i)
                b = self._mon_px_to_screen(MON_PIC, i)
                p.drawLine(self._to_w(*a), self._to_w(*b))
            pen = QPen(QColor(0, 255, 255, 170))
            p.setPen(pen)
            a = self._mon_px_to_screen(MON_PIC / 2, 0)
            b = self._mon_px_to_screen(MON_PIC / 2, MON_PIC)
            p.drawLine(self._to_w(*a), self._to_w(*b))
            a = self._mon_px_to_screen(0, MON_PIC / 2)
            b = self._mon_px_to_screen(MON_PIC, MON_PIC / 2)
            p.drawLine(self._to_w(*a), self._to_w(*b))
            if not self.item_crosshair:
                # small cross on the icon's centre
                cx, cy = self._icon_center
                pen = QPen(QColor(255, 80, 200, 230))
                p.setPen(pen)
                c = self._to_w(cx, cy)
                r = 6
                p.drawLine(QPointF(c.x() - r, c.y()),
                           QPointF(c.x() + r, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - r),
                           QPointF(c.x(), c.y() + r))
        if self.item_crosshair:
            self._paint_item_crosshair(p, k)
        if self.show_bounds:
            # monster 64x64 picture and its 128x128 double-size OAM box
            p.setPen(QPen(QColor(120, 255, 120, 200)))
            a = self._mon_px_to_screen(0, 0)
            p.drawRect(QRectF(self._to_w(*a),
                              self._to_w(a[0] + MON_PIC * k,
                                         a[1] + MON_PIC * k)))
            dash = QPen(QColor(120, 255, 120, 120))
            dash.setStyle(Qt.PenStyle.DashLine)
            p.setPen(dash)
            p.drawRect(QRectF(self._to_w(self._mon_c[0] - MON_PIC,
                                         self._mon_c[1] - MON_PIC),
                              self._to_w(self._mon_c[0] + MON_PIC,
                                         self._mon_c[1] + MON_PIC)))
            # item: 24x24 icon, 32x32 sprite, 64x64 double-size box
            ix, iy = self._item_c
            p.setPen(QPen(QColor(255, 210, 80, 230)))
            p.drawRect(QRectF(self._to_w(ix - 16 * k, iy - 16 * k),
                              self._to_w(ix + 8 * k, iy + 8 * k)))
            dash = QPen(QColor(255, 210, 80, 140))
            dash.setStyle(Qt.PenStyle.DashLine)
            p.setPen(dash)
            p.drawRect(QRectF(self._to_w(ix - 16 * k, iy - 16 * k),
                              self._to_w(ix + 16 * k, iy + 16 * k)))
            p.drawRect(QRectF(self._to_w(ix - ITEM_OAM, iy - ITEM_OAM),
                              self._to_w(ix + ITEM_OAM, iy + ITEM_OAM)))
        if self.hasFocus():
            p.setPen(QPen(QColor(255, 255, 255, 60)))
            p.drawRect(0, 0, self.width() - 1, self.height() - 1)
        p.end()

    def _paint_item_crosshair(self, p: QPainter, k: float) -> None:
        """A cross through the icon's centre pixel, spanning the 24x24
        icon, dark-edged so it shows on any colour."""
        cx, cy = self._icon_center
        half = 12 * k
        m = self.mag
        # the centre pixel, as a magnified square
        px, py = int(cx) * m, int(cy) * m
        mid_x, mid_y = px + m / 2.0, py + m / 2.0
        x0, x1 = (cx - half) * m, (cx + half) * m
        y0, y1 = (cy - half) * m, (cy + half) * m
        for colour, width in ((QColor(0, 0, 0, 160), 3),
                              (QColor(255, 80, 200, 240), 1)):
            pen = QPen(colour)
            pen.setWidth(width)
            p.setPen(pen)
            p.drawLine(QPointF(x0, mid_y), QPointF(x1, mid_y))
            p.drawLine(QPointF(mid_x, y0), QPointF(mid_x, y1))
        if m >= 3:
            p.setPen(QPen(QColor(255, 255, 255, 220)))
            p.drawRect(QRectF(px, py, m - 1, m - 1))

    # -- interaction --------------------------------------------------------
    def _icon_hit(self, pos: QPointF) -> bool:
        k = self._geo.scale(self._closeness) / 256.0
        ix, iy = self._item_c
        x, y = pos.x() / self.mag, pos.y() / self.mag
        return (ix - 16 * k - 2 <= x <= ix + 8 * k + 2
                and iy - 16 * k - 2 <= y <= iy + 8 * k + 2)

    def mousePressEvent(self, ev: QMouseEvent) -> None:
        self.setFocus()
        if (ev.button() == Qt.MouseButton.LeftButton and self.drag_enabled
                and self._icon_hit(ev.position())):
            self._press = ev.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ev: QMouseEvent) -> None:
        if self._press is not None:
            d = ev.position() - self._press
            self.dragged.emit(d.x() / self.mag, d.y() / self.mag, False)
        elif self.drag_enabled and self._icon_hit(ev.position()):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, ev: QMouseEvent) -> None:
        if self._press is not None:
            d = ev.position() - self._press
            self._press = None
            self.dragged.emit(d.x() / self.mag, d.y() / self.mag, True)
            self.unsetCursor()

    def keyPressEvent(self, ev: QKeyEvent) -> None:
        step = 8 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        keys = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if ev.key() in keys and self.drag_enabled:
            self.nudged.emit(*keys[ev.key()])
            return
        super().keyPressEvent(ev)


# ═════════════════════════════════════════════════════════════════════════════
# Wheel guard (closed combo boxes and unfocused spin boxes ignore the wheel)
# ═════════════════════════════════════════════════════════════════════════════

class _WheelGuard(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Wheel:
            if isinstance(obj, QComboBox) and not obj.view().isVisible():
                ev.ignore()
                return True
            if isinstance(obj, (QAbstractSpinBox, QAbstractSlider)) \
                    and not obj.hasFocus():
                ev.ignore()
                return True
        return False


# ═════════════════════════════════════════════════════════════════════════════
# The window
# ═════════════════════════════════════════════════════════════════════════════

class ItemAnimPositionsDialog(QDialog):
    """Resizable editor window. *store* is the Graphics tab's staging cache;
    nothing reaches it until Apply."""

    applied = pyqtSignal(list)    # species whose staged values changed

    def __init__(self, project_root: str, store: SpecialAnimPositions,
                 species: List[Tuple[str, str]], start_species: str,
                 front_path_for: Callable[[str], str],
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Item Animation Positions")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setSizeGripEnabled(True)
        self.resize(1080, 720)
        self._root = project_root
        self._store = store
        self._front_path_for = front_path_for
        self._species = list(species)
        if start_species and start_species not in [s for s, _ in species]:
            self._species.insert(0, (start_species, _pretty(start_species)))
        self._local: Dict[str, Dict[str, int]] = {}
        # species whose game-version rows are to be merged, not applied yet
        self._local_merges: set = set()
        self._mode = MODE_TMHM
        self._loading = False
        self._drag_start: Optional[Tuple[int, int]] = None
        self._mon_cache: Dict[Tuple[str, bool], Optional[List[int]]] = {}
        self._item_cache: Dict[str, Optional[List[int]]] = {}
        self._wheel = _WheelGuard(self)

        self._geo = SceneGeometry.from_project(project_root)
        self._assets = SceneAssets(project_root, self._geo.source_path)
        self._item_syms, self._tm_items, self._all_items = \
            _item_icon_index(project_root)

        self._build_ui()
        idx = max(0, [s for s, _ in self._species].index(start_species)
                  if start_species in [s for s, _ in self._species] else 0)
        self._loading = True
        try:
            self._species_combo.setCurrentIndex(idx)
        finally:
            self._loading = False
        get_bus().palette_changed.connect(self._on_palette_changed)
        self._load_species()

    # ── UI ───────────────────────────────────────────────────────────────
    def _guard(self, w: QWidget) -> QWidget:
        w.installEventFilter(self._wheel)
        return w

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(8)

        # species navigation
        nav = QHBoxLayout()
        self._prev_btn = QPushButton("◀ Previous Species")
        self._next_btn = QPushButton("Next Species ▶")
        self._species_combo = self._guard(QComboBox())
        self._species_combo.setMinimumWidth(260)
        self._species_combo.setMaxVisibleItems(25)
        for const, name in self._species:
            self._species_combo.addItem(f"{name}   ({const})", const)
        nav.addWidget(self._prev_btn)
        nav.addWidget(self._species_combo, 1)
        nav.addWidget(self._next_btn)
        outer.addLayout(nav)

        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, 1)

        # left: preview + view controls
        left = QVBoxLayout()
        mode_row = QHBoxLayout()
        self._mode_tm = QRadioButton("TM / HM disc")
        self._mode_item = QRadioButton("Ordinary item")
        self._mode_tm.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self._mode_tm)
        grp.addButton(self._mode_item)
        mode_row.addWidget(QLabel("Preview:"))
        mode_row.addWidget(self._mode_tm)
        mode_row.addWidget(self._mode_item)
        mode_row.addSpacing(12)
        mode_row.addWidget(QLabel("Item:"))
        self._item_combo = self._guard(QComboBox())
        self._item_combo.setMinimumWidth(170)
        self._item_combo.setToolTip(
            "Which item's real icon and palette to show. Preview only - the "
            "position is per species, not per item.")
        mode_row.addWidget(self._item_combo, 1)
        left.addLayout(mode_row)

        view_row = QHBoxLayout()
        view_row.addWidget(QLabel("In-game zoom:"))
        self._zoom_combo = self._guard(QComboBox())
        view_row.addWidget(self._zoom_combo)
        view_row.addSpacing(10)
        view_row.addWidget(QLabel("Magnify:"))
        self._mag_combo = self._guard(QComboBox())
        for m in range(1, 7):
            self._mag_combo.addItem(f"{m}x", m)
        self._mag_combo.setCurrentIndex(2)
        view_row.addWidget(self._mag_combo)
        view_row.addSpacing(10)
        self._guides_cb = QCheckBox("Guides")
        self._guides_cb.setChecked(True)
        self._guides_cb.setToolTip(
            "Grid over the monster's 64x64 picture (every 8 pixels, centre "
            "lines brighter) and a small cross on the TM/HM disc's centre. "
            "Ordinary items always show a full cross on the icon's centre.")
        self._bounds_cb = QCheckBox("Sprite bounds")
        self._bounds_cb.setToolTip(
            "Solid: the monster picture and the 24x24 item icon. Dashed: the "
            "item's 32x32 sprite and both sprites' double-size boxes.")
        self._shiny_cb = QCheckBox("Shiny")
        self._shiny_cb.setToolTip("Show the monster with its shiny palette.")
        view_row.addWidget(self._guides_cb)
        view_row.addWidget(self._bounds_cb)
        view_row.addWidget(self._shiny_cb)
        view_row.addSpacing(10)
        self._opacity_lbl = QLabel("Item opacity:")
        self._opacity_slider = self._guard(QSlider(Qt.Orientation.Horizontal))
        self._opacity_slider.setRange(0, 100)
        self._opacity_slider.setSingleStep(5)
        self._opacity_slider.setPageStep(10)
        self._opacity_slider.setFixedWidth(110)
        self._opacity_slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._opacity_slider.setToolTip(
            "How solid the ordinary item is drawn, to see the monster under "
            "it while placing. Viewing only: not saved, and back to 50% "
            "when the project is opened again.")
        self._opacity_slider.setValue(
            int(round(self._store.view_item_opacity * 100)))
        self._opacity_val = QLabel()
        self._opacity_val.setMinimumWidth(34)
        view_row.addWidget(self._opacity_lbl)
        view_row.addWidget(self._opacity_slider)
        view_row.addWidget(self._opacity_val)
        view_row.addStretch(1)
        left.addLayout(view_row)

        self._preview = ScenePreview()
        scroll = QScrollArea()
        scroll.setWidget(self._preview)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll.setMinimumSize(500, 360)
        scroll.setFrameShape(QFrame.Shape.StyledPanel)
        left.addWidget(scroll, 1)
        hint = QLabel("Drag the item to move it. Click the picture, then use "
                      "the arrow keys to nudge by 1 (Shift = 8).")
        hint.setStyleSheet("color: #999;")
        left.addWidget(hint)
        body.addLayout(left, 1)

        # right: values
        right_w = QWidget()
        right_w.setMinimumWidth(330)
        right_w.setMaximumWidth(420)
        right = QVBoxLayout(right_w)
        right.setContentsMargins(0, 0, 0, 0)

        self._spins: Dict[str, QSpinBox] = {}
        self._spin_notes: Dict[str, QLabel] = {}
        self._groups: Dict[str, _ModeGroup] = {}

        def pair_group(title: str, key: str, xr: str, yr: str) -> QGroupBox:
            g = _ModeGroup(title)
            gl = QGridLayout(g)
            gl.setContentsMargins(8, 14, 8, 8)
            for row, (lab, role) in enumerate((("X:", xr), ("Y:", yr))):
                gl.addWidget(QLabel(lab), row, 0)
                gl.addWidget(self._make_spin(role), row, 1)
                gl.addWidget(self._spin_notes[role], row, 2)
            nud = QGridLayout()
            nud.setSpacing(2)
            for (r, c, txt, dx, dy) in ((0, 1, "▲", 0, -1), (1, 0, "◀", -1, 0),
                                        (1, 2, "▶", 1, 0), (2, 1, "▼", 0, 1)):
                b = QPushButton(txt)
                b.setFixedSize(28, 24)
                b.setToolTip("Nudge by 1 pixel")
                b.clicked.connect(lambda _=False, k=key, a=dx, bb=dy:
                                  self._nudge_mode(k, a, bb))
                nud.addWidget(b, r, c)
            gl.addLayout(nud, 0, 3, 2, 1)
            gl.setColumnStretch(2, 1)
            self._groups[key] = g
            return g

        roles = set(self._store.roles())
        if ROLE_TMHM_X in roles and ROLE_TMHM_Y in roles:
            right.addWidget(pair_group("TM / HM disc position", MODE_TMHM,
                                       ROLE_TMHM_X, ROLE_TMHM_Y))
        if ROLE_ITEM_X in roles and ROLE_ITEM_Y in roles:
            right.addWidget(pair_group("Ordinary item position", MODE_ITEM,
                                       ROLE_ITEM_X, ROLE_ITEM_Y))
        if ROLE_Y_OFFSET in roles:
            g = QGroupBox("Monster")
            gl = QGridLayout(g)
            gl.setContentsMargins(8, 14, 8, 8)
            gl.addWidget(QLabel("Y offset:"), 0, 0)
            gl.addWidget(self._make_spin(ROLE_Y_OFFSET), 0, 1)
            gl.addWidget(self._spin_notes[ROLE_Y_OFFSET], 0, 2)
            gl.setColumnStretch(2, 1)
            right.addWidget(g)

        self._info = QLabel()
        self._info.setWordWrap(True)
        self._info.setTextFormat(Qt.TextFormat.RichText)
        self._info.setStyleSheet("color: #bbb;")
        self._info.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._merge_btn = QPushButton("Merge into one row")
        self._merge_btn.setToolTip(
            "This species has one row per game version inside an #if block. "
            "Keep the row this project builds and remove the other one (and "
            "the #if lines). Staged by Apply, written by File > Save.")
        self._merge_btn.setVisible(False)
        right.addWidget(self._merge_btn)
        right.addWidget(self._info, 1)
        body.addWidget(right_w)

        # buttons
        btns = QHBoxLayout()
        self._status = QLabel()
        self._status.setStyleSheet("color: #ffb74d;")
        btns.addWidget(self._status, 1)
        self._reset_btn = QPushButton("Reset")
        self._reset_btn.setToolTip(
            "Put this species back to the values saved in the project files.")
        self._apply_btn = QPushButton("Apply")
        self._apply_btn.setToolTip(
            "Stage every species changed here in the Pokemon editor. "
            "File > Save writes them.")
        self._cancel_btn = QPushButton("Cancel")
        btns.addWidget(self._reset_btn)
        btns.addWidget(self._apply_btn)
        btns.addWidget(self._cancel_btn)
        outer.addLayout(btns)

        # wiring
        self._prev_btn.clicked.connect(lambda: self._step_species(-1))
        self._next_btn.clicked.connect(lambda: self._step_species(1))
        self._species_combo.currentIndexChanged.connect(
            lambda _i: None if self._loading else self._load_species())
        self._mode_tm.toggled.connect(self._on_mode_toggled)
        self._item_combo.currentIndexChanged.connect(
            lambda _i: None if self._loading else self._render())
        self._zoom_combo.currentIndexChanged.connect(
            lambda _i: None if self._loading else self._render())
        self._mag_combo.currentIndexChanged.connect(
            lambda _i: self._preview.set_mag(self._mag_combo.currentData()))
        self._preview.set_mag(self._mag_combo.currentData())
        self._guides_cb.toggled.connect(self._on_overlay)
        self._bounds_cb.toggled.connect(self._on_overlay)
        self._shiny_cb.toggled.connect(lambda _c: self._render())
        self._opacity_slider.valueChanged.connect(self._on_opacity)
        self._preview.dragged.connect(self._on_dragged)
        self._preview.nudged.connect(
            lambda dx, dy: self._nudge_mode(self._mode, dx, dy))
        self._reset_btn.clicked.connect(self._on_reset)
        self._merge_btn.clicked.connect(self._on_merge)
        self._apply_btn.clicked.connect(self._on_apply)
        self._cancel_btn.clicked.connect(self.reject)

        if not self._store.available:
            self._preview.drag_enabled = False
        self._fill_mode_controls()

    def _make_spin(self, role: str) -> QSpinBox:
        sp = self._guard(QSpinBox())
        sp.setRange(0, 255)
        sp.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        sp.valueChanged.connect(lambda v, r=role: self._on_spin(r, v))
        self._spins[role] = sp
        note = QLabel()
        note.setStyleSheet("color: #999;")
        self._spin_notes[role] = note
        return sp

    # ── values ───────────────────────────────────────────────────────────
    @property
    def _sp(self) -> str:
        return self._species_combo.currentData() or ""

    def _value(self, sp: str, role: str) -> Optional[int]:
        loc = self._local.get(sp, {})
        if role in loc:
            return loc[role]
        return self._store.value(sp, role)

    def _set_local(self, sp: str, role: str, value: int) -> None:
        loc = self._local.setdefault(sp, {})
        if value == self._store.value(sp, role):
            loc.pop(role, None)
        else:
            loc[role] = int(value)
        if not loc:
            self._local.pop(sp, None)

    def _resolved(self, sp: str, role: str) -> int:
        """What the engine ends up using (Menu2_GetMonPosAttribute plus the
        scene's own 0xFF -> 0 rule for the item point)."""
        v = self._value(sp, role)
        r = self._store.table.resolved(v) if self._store.available else None
        if r is None:
            r = 0
        if role != ROLE_Y_OFFSET and r == 0xFF:
            r = 0
        return r

    def _unapplied(self) -> set:
        """Species with changes made in this window and not applied yet."""
        return set(self._local) | self._local_merges

    def _species_dirty(self, sp: str) -> bool:
        if sp in self._unapplied():
            return True
        return sp in self._store.pending_species()

    def _role_dirty(self, sp: str, role: str) -> bool:
        return self._value(sp, role) != self._store.saved_value(sp, role) \
            or (sp in self._local and role in self._local[sp])

    # ── species / mode ───────────────────────────────────────────────────
    def _step_species(self, d: int) -> None:
        n = self._species_combo.count()
        if not n:
            return
        self._species_combo.setCurrentIndex(
            (self._species_combo.currentIndex() + d) % n)

    def _on_mode_toggled(self, tm_checked: bool) -> None:
        self._mode = MODE_TMHM if tm_checked else MODE_ITEM
        self._fill_mode_controls()
        self._render()

    def _on_opacity(self, value: int) -> None:
        # RAM only: kept on the project's loaded data, never written
        self._store.view_item_opacity = max(0, min(100, int(value))) / 100.0
        self._render()

    def _fill_mode_controls(self) -> None:
        self._loading = True
        try:
            self._item_combo.clear()
            items = self._tm_items if self._mode == MODE_TMHM \
                else [i for i in self._all_items if i not in self._tm_items]
            for it in items:
                self._item_combo.addItem(_pretty(it), it)
            if self._mode == MODE_ITEM and "ITEM_RARE_CANDY" in items:
                self._item_combo.setCurrentIndex(items.index("ITEM_RARE_CANDY"))
            self._zoom_combo.clear()
            n = self._geo.zoom_levels
            for c in range(n):
                if self._mode == MODE_TMHM:
                    lab = (f"{c} - disc placed (start)" if c == n - 1
                           else f"{c} - zooming out")
                else:
                    lab = f"{c} - " + ("friendship 0-100", "friendship 101-150",
                                       "friendship 151-200",
                                       "friendship 201+")[c] if n == 4 \
                        else f"{c}"
                self._zoom_combo.addItem(lab, c)
            self._zoom_combo.setCurrentIndex(
                min(self._geo.tmhm_closeness, n - 1)
                if self._mode == MODE_TMHM else 0)
            for key, g in self._groups.items():
                g.set_active(key == self._mode)
        finally:
            self._loading = False

    def _load_species(self) -> None:
        sp = self._sp
        self._loading = True
        try:
            for role, spin in self._spins.items():
                reason = self._store.check_edit(sp, role)
                v = self._value(sp, role)
                spin.setEnabled(not reason)
                written = self._store.written_as(sp, role)
                spin.setToolTip(reason or "")
                spin.setSpecialValueText("")
                spin.setValue(int(v) if isinstance(v, int) else 0)
                if v is None and written:
                    spin.setSpecialValueText(written)   # shown, never saved
        finally:
            self._loading = False
        self._refresh_notes()
        self._render()

    def _refresh_notes(self) -> None:
        sp = self._sp
        st = self._store
        for role, spin in self._spins.items():
            _set_spin_dirty(spin, self._role_dirty(sp, role))
            v = self._value(sp, role)
            note = self._spin_notes[role]
            if v is not None and (v & 0xFF) == 0xFF and st.available:
                note.setText(f"= default ({st.table.layout.default_value})")
            elif v is None:
                note.setText("(not a plain number)")
            else:
                note.setText("")
        lines: List[str] = []
        if not st.available:
            lines.append("<b>This project has no special-animation position "
                         "table PorySuite can read.</b> "
                         + (st.table.error if st.table else ""))
        else:
            lay = st.table.layout
            if st.has_row(sp):
                prob = st.row_problem(sp)
                if prob:
                    lines.append(f"<b>Read-only:</b> {sp}'s row cannot be "
                                 f"edited because {prob}. The preview shows "
                                 "the first variant.")
                vnote = st.row_note(sp)
                if vnote:
                    lines.append(f"<b>Build version:</b> {vnote[0].upper()}"
                                 f"{vnote[1:]}.")
                if sp in self._local_merges or st.merge_pending(sp):
                    lines.append("<b>Merge staged:</b> the other version's "
                                 "row and the #if lines are removed when "
                                 "you save"
                                 + (" (press Apply first)."
                                    if sp in self._local_merges else "."))
            else:
                past = st.past_table_end(sp)
                reason = st.check_edit(sp, self._store.roles()[0]) \
                    if st.roles() else ""
                if reason:
                    lines.append(f"<b>Read-only:</b> {reason}.")
                elif past:
                    lines.append("<b>No row in the table.</b> This species is "
                                 "numbered past the table's last row, so the "
                                 "game reads whatever memory follows the "
                                 "table. Changing a value adds a row (other "
                                 "values 0).")
                else:
                    lines.append("<b>No row in the table.</b> The game reads "
                                 "0 for every value. Changing a value adds a "
                                 "row (other values stay 0).")
            extra = st.extra_fields(sp)
            if extra:
                lines.append("Extra values in this row, kept as written: "
                             + ", ".join(extra))
            lines.append(
                f"X and Y are pixels of the monster's 64x64 front picture "
                f"(0,0 = top-left, 32,32 = centre); at zoom 0 the item icon's "
                f"centre sits on that pixel. A stored 255 means the default "
                f"({lay.default_value}). The Y offset moves the monster's "
                f"zoom pivot: at zoom 3 its centre is at Y offset + "
                f"{self._geo.y2_add}.")
            rel = os.path.relpath(st.table.path, self._root) \
                if st.table.path else ""
            if not lay.columns_from_project:
                lines.append("<span style='color:#ffb74d'>The PSA_MON_ATTR_* "
                             "column list was not found in include/constants/"
                             "menu.h; stock FireRed's column order is "
                             "assumed.</span>")
            if not lay.accessor_found:
                lines.append("<span style='color:#ffb74d'>Menu2_GetMonPosAttribute "
                             "was not found; the stock default (32) and "
                             "'- 1' row index are assumed.</span>")
            lines.append(f"<span style='color:#888'>Table: {lay.table_name} "
                         f"in {rel}</span>")
            if sp == "SPECIES_UNOWN" and any(
                    s.startswith("SPECIES_OLD_UNOWN") for s in st.table.rows):
                lines.append("Unown letters other than A use their own "
                             "SPECIES_OLD_UNOWN_* rows.")
        if self._geo.not_found:
            lines.append("<span style='color:#ffb74d'>The scene source "
                         "differs from stock FireRed; stock values were used "
                         "for: " + ", ".join(self._geo.not_found) + "</span>")
        for n in self._assets.notes:
            lines.append(f"<span style='color:#ffb74d'>{n}</span>")
        self._info.setText("<br><br>".join(lines))
        # species combo amber marks + status
        for i in range(self._species_combo.count()):
            c = self._species_combo.itemData(i)
            self._species_combo.setItemData(
                i, QBrush(QColor(255, 183, 77, 90)) if self._species_dirty(c)
                else None, Qt.ItemDataRole.BackgroundRole)
        merge_staged = sp in self._local_merges or (
            st.available and st.merge_pending(sp))
        can_merge = st.available and not st.can_merge(sp)
        self._merge_btn.setVisible(can_merge)
        self._merge_btn.setEnabled(can_merge and not merge_staged)
        self._merge_btn.setText("Merge staged" if merge_staged
                                else "Merge into one row")
        n = len(self._unapplied())
        self._status.setText(f"{n} species changed here, not applied yet"
                             if n else "")
        self._cancel_btn.setText("Cancel" if n else "Close")
        self._apply_btn.setEnabled(bool(n))

    # ── rendering ────────────────────────────────────────────────────────
    def _mon_pixels(self, sp: str, shiny: bool) -> Optional[List[int]]:
        key = (sp, shiny)
        if key in self._mon_cache:
            return self._mon_cache[key]
        path = ""
        try:
            path = self._front_path_for(sp) or ""
        except Exception:
            _log.exception("front path lookup failed for %s", sp)
        pix = None
        if path and os.path.isfile(path):
            pal = get_bus().ensure_pokemon_palette(
                self._root, sp, "shiny" if shiny else "normal",
                sprite_png_path=path)
            pix = load_sprite_pixmap(path, pal)
            # the scene loads one MON_PIC_SIZE frame: the sheet's first
            pix = mon_sheet_frame(pix, 0)
        px = _argb(pix.toImage() if pix is not None else None, MON_PIC,
                   MON_PIC)
        self._mon_cache[key] = px
        return px

    def _item_pixels(self, item: str) -> Optional[List[int]]:
        if item in self._item_cache:
            return self._item_cache[item]
        px = None
        syms = self._item_syms.get(item)
        if syms:
            try:
                from ui.items_tab_widget import resolve_item_icon_files
                png, pal_path = resolve_item_icon_files(self._root, *syms)
                if png and os.path.isfile(png):
                    slug = os.path.splitext(os.path.basename(pal_path))[0] \
                        if pal_path else ""
                    pal = get_bus().ensure_item_palette_file(pal_path, slug)
                    pix = load_sprite_pixmap(png, pal)
                    if pix is not None:
                        # AddItemIconObject copies the 24x24 icon into the
                        # top-left of a 32x32 sprite.
                        img = QImage(ITEM_OAM, ITEM_OAM,
                                     QImage.Format.Format_ARGB32)
                        img.fill(0)
                        p = QPainter(img)
                        p.drawPixmap(0, 0, pix.copy(0, 0, 24, 24))
                        p.end()
                        px = _argb(img, ITEM_OAM, ITEM_OAM)
            except Exception:
                _log.exception("item icon load failed for %s", item)
        self._item_cache[item] = px
        return px

    def _render(self) -> None:
        sp = self._sp
        if not sp:
            return
        if self._mode == MODE_TMHM:
            xr, yr = ROLE_TMHM_X, ROLE_TMHM_Y
        else:
            xr, yr = ROLE_ITEM_X, ROLE_ITEM_Y
        closeness = self._zoom_combo.currentData() or 0
        item = self._item_combo.currentData() or ""
        self._preview.drag_enabled = (
            self._store.available and xr in self._spins
            and not self._store.check_edit(sp, xr)
            and not self._store.check_edit(sp, yr))
        item_mode = self._mode == MODE_ITEM
        for w in (self._opacity_lbl, self._opacity_slider,
                  self._opacity_val):
            w.setVisible(item_mode)
        self._opacity_val.setText(f"{self._opacity_slider.value()}%")
        self._preview.item_crosshair = item_mode
        opacity = self._store.view_item_opacity if item_mode else 1.0
        self._preview.set_scene(
            self._assets.bg.get(self._mode),
            self._mon_pixels(sp, self._shiny_cb.isChecked()),
            self._item_pixels(item) if item else None,
            self._geo, int(closeness),
            self._resolved(sp, ROLE_Y_OFFSET),
            self._resolved(sp, xr), self._resolved(sp, yr),
            item_opacity=opacity)

    def _on_overlay(self, _c: bool = False) -> None:
        self._preview.show_guides = self._guides_cb.isChecked()
        self._preview.show_bounds = self._bounds_cb.isChecked()
        self._preview.update()

    def _on_palette_changed(self, category: str, key: str) -> None:
        if category == CAT_POKEMON:
            sp = key.split(":")[0]
            for k in [k for k in self._mon_cache if k[0] == sp]:
                self._mon_cache.pop(k, None)
            if sp == self._sp:
                self._render()
        elif category == CAT_ITEM_ICON:
            self._item_cache.clear()
            self._render()

    # ── editing ──────────────────────────────────────────────────────────
    def _edit(self, role: str, value: int) -> None:
        sp = self._sp
        if role not in self._spins or self._store.check_edit(sp, role):
            return
        self._set_local(sp, role, max(0, min(255, int(value))))
        spin = self._spins[role]
        if spin.value() != value:
            self._loading = True
            try:
                spin.setValue(int(value))
            finally:
                self._loading = False
        self._refresh_notes()
        self._render()

    def _on_spin(self, role: str, v: int) -> None:
        if self._loading:
            return
        self._edit(role, v)

    def _mode_roles(self, mode: str) -> Tuple[str, str]:
        return ((ROLE_TMHM_X, ROLE_TMHM_Y) if mode == MODE_TMHM
                else (ROLE_ITEM_X, ROLE_ITEM_Y))

    def _nudge_mode(self, mode: str, dx: int, dy: int) -> None:
        xr, yr = self._mode_roles(mode)
        sp = self._sp
        for role, d in ((xr, dx), (yr, dy)):
            if d and role in self._spins:
                v = self._value(sp, role)
                if isinstance(v, int):
                    # from where the item really is (255 = the default);
                    # never lands on 255 by accident
                    base = self._resolved(sp, role)
                    self._edit(role, max(0, min(254, base + d)))

    def _on_dragged(self, dx: float, dy: float, finished: bool) -> None:
        xr, yr = self._mode_roles(self._mode)
        sp = self._sp
        if self._drag_start is None:
            vx, vy = self._value(sp, xr), self._value(sp, yr)
            if not (isinstance(vx, int) and isinstance(vy, int)):
                return
            # drag from where the item really is (255 = default value)
            self._drag_start = (self._resolved(sp, xr),
                                self._resolved(sp, yr))
        c = self._zoom_combo.currentData() or 0
        nx = self._geo.value_from_drag(self._drag_start[0], dx, c)
        ny = self._geo.value_from_drag(self._drag_start[1], dy, c)
        for role, new in ((xr, nx), (yr, ny)):
            cur = self._value(sp, role)
            # A stored 255 ("use the default") is left as it is until the
            # item really moves off the default position on that axis.
            if new == cur or (cur == 255 and new == self._resolved(sp, role)):
                continue
            self._edit(role, new)
        if finished:
            self._drag_start = None

    def _on_reset(self) -> None:
        sp = self._sp
        self._local_merges.discard(sp)
        for role in self._spins:
            if self._store.check_edit(sp, role):
                continue
            saved = self._store.saved_value(sp, role)
            if isinstance(saved, int):
                self._set_local(sp, role, saved)
        self._load_species()

    def _on_merge(self) -> None:
        sp = self._sp
        st = self._store
        reason = st.can_merge(sp)
        if reason:
            QMessageBox.information(self, "Cannot merge",
                                    f"{sp} cannot be merged: {reason}.")
            return
        ver = st.table.layout.game_version or "this build's"
        ans = QMessageBox.question(
            self, "Merge into one row?",
            f"{sp} has one row per game version. This project builds "
            f"{ver}, so the {ver} row is kept exactly as it is, and the "
            "other version's row and the #if lines around them are removed."
            "\n\nPress Apply and then File > Save to write it.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._local_merges.add(sp)
        self._refresh_notes()

    def _on_apply(self) -> None:
        changed: List[str] = []
        for sp, roles in self._local.items():
            hit = False
            for role, v in roles.items():
                if self._store.set(sp, role, v):
                    hit = True
            if hit:
                changed.append(sp)
        for sp in sorted(self._local_merges):
            if self._store.stage_merge(sp) and sp not in changed:
                changed.append(sp)
        self._local.clear()
        self._local_merges.clear()
        self._refresh_notes()
        if changed:
            _log.info("item animation positions staged for %s", changed)
            self.applied.emit(changed)

    # ── closing ──────────────────────────────────────────────────────────
    def unapplied_count(self) -> int:
        return len(self._unapplied())

    def reject(self) -> None:
        if self._unapplied():
            n = len(self._unapplied())
            ans = QMessageBox.question(
                self, "Discard changes?",
                f"{n} species have changes that were not applied.\n\n"
                "Close and discard them?",
                QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if ans != QMessageBox.StandardButton.Discard:
                return
            self._local.clear()
            self._local_merges.clear()
        try:
            get_bus().palette_changed.disconnect(self._on_palette_changed)
        except (TypeError, RuntimeError):
            pass
        super().reject()

    def closeEvent(self, ev) -> None:
        if self._unapplied():
            ev.ignore()
            self.reject()
            return
        super().closeEvent(ev)
