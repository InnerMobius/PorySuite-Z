"""
ui/items_tab_widget.py
Premium Items Editor
  Left  – searchable list of all items with icons
  Right – scrollable detail panel covering every field of the Item struct
          with a large icon in the header
"""

from __future__ import annotations

import os
import re

from PyQt6.QtCore import Qt, pyqtSignal, QRect, QSize
from PyQt6.QtGui import QFont, QIcon, QPixmap, QPainter, QColor
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QSplitter, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from core.item_fling import find_fling_table
from ui.dex_description_edit import DexDescriptionEdit

# ── pocket / type lookup tables (single source of truth in ui.constants) ──────
from ui.constants import (
    POCKET_CHOICES, ITEM_TYPE_CHOICES, HOLD_EFFECT_CHOICES,
    FIELD_USE_FUNC_CHOICES, BATTLE_USE_FUNC_CHOICES,
)

# ── icon resolution ───────────────────────────────────────────────────────────

from ui.open_folder_util import open_in_folder
# Shared sprite + palette infrastructure — items are indexed 4bpp PNGs
# with per-slug .pal files, so flat QPixmap(path) reads show stale
# colours the moment the user edits the palette.
from core.sprite_render import load_sprite_pixmap
from core.sprite_palette_bus import get_bus as _get_palette_bus, CAT_ITEM_ICON


def _parse_item_aliases(project_path: str) -> dict[str, str]:
    """{ITEM_NAME: ITEM_TARGET} for every ``#define ITEM_NAME ITEM_OTHER`` in
    include/constants/items.h, chains followed to the end.

    A project RENAMES an item by aliasing a numbered slot
    (``#define ITEM_ZORA_TUNIC ITEM_0EB``), while ``item_icon_table.h`` keeps
    the row under the slot name (``[ITEM_0EB] = {...}``).  Every lookup or
    write keyed by the item's real constant has to follow the alias, or the
    item looks icon-less and its icon can't be saved.
    """
    path = os.path.join(project_path, "include", "constants", "items.h")
    raw: dict[str, str] = {}
    try:
        text = open(path, encoding="utf-8", errors="surrogateescape").read()
    except OSError:
        return {}
    for m in re.finditer(r'^\s*#define\s+(ITEM_\w+)\s+(ITEM_\w+)\s*(?://.*|/\*.*)?$',
                         text, re.MULTILINE):
        raw[m.group(1)] = m.group(2)
    resolved: dict[str, str] = {}
    for name in raw:
        target, seen = name, set()
        while target in raw and target not in seen:
            seen.add(target)
            target = raw[target]
        resolved[name] = target
    return resolved


def _add_alias_keys(table: dict, aliases: dict[str, str]) -> None:
    """Make every alias look up the same entry as the constant it names."""
    for alias, target in aliases.items():
        if alias not in table and target in table:
            table[alias] = table[target]


def _parse_item_icon_map(project_path: str) -> dict[str, str]:
    """
    Returns {ITEM_CONSTANT: abs_png_path} by chaining two C-header lookups:
      src/data/item_icon_table.h  : [ITEM_X] = {gItemIcon_Y, ...}
      src/data/graphics/items.h   : gItemIcon_Y[] = INCBIN_U32("path.4bpp.lz")
    PNG lives at the same path with .png extension.
    """
    icon_table = os.path.join(project_path, "src", "data", "item_icon_table.h")
    gfx_header  = os.path.join(project_path, "src", "data", "graphics", "items.h")

    # Step 1: ITEM_CONSTANT → gItemIcon_Symbol
    const_to_sym: dict[str, str] = {}
    try:
        text = open(icon_table, encoding="utf-8", errors="surrogateescape").read()
        for m in re.finditer(r'\[(\w+)\]\s*=\s*\{(\w+),', text):
            const_to_sym[m.group(1)] = m.group(2)
    except OSError:
        pass

    # Step 2: gItemIcon_Symbol → relative .4bpp.lz path
    sym_to_rel: dict[str, str] = {}
    try:
        text = open(gfx_header, encoding="utf-8", errors="surrogateescape").read()
        for m in re.finditer(
            r'const u32 (\w+)\[\]\s*=\s*INCBIN_U32\("([^"]+)"\)', text
        ):
            sym_to_rel[m.group(1)] = m.group(2)
    except OSError:
        pass

    # Step 3: chain → absolute PNG path (same path, .png instead of .4bpp.lz)
    result: dict[str, str] = {}
    for const, sym in const_to_sym.items():
        rel = sym_to_rel.get(sym, "")
        if not rel:
            continue
        png_rel = re.sub(r"\.4bpp\.lz$", ".png", rel)
        abs_png = os.path.join(project_path, png_rel)
        if os.path.isfile(abs_png):
            result[const] = abs_png

    _add_alias_keys(result, _parse_item_aliases(project_path))
    return result


def _parse_item_icon_full(project_path: str):
    """Parse full item-icon data for the icon picker.

    Returns:
        item_syms : {ITEM_CONST: (icon_sym, palette_sym)}
        icon_choices : [(icon_sym, abs_png_path)] sorted by display name
        sym_to_png : {icon_sym: abs_png_path}
        icon_to_default_pal : {icon_sym: palette_sym}  (first palette seen)
    """
    icon_table = os.path.join(project_path, "src", "data", "item_icon_table.h")
    gfx_header = os.path.join(project_path, "src", "data", "graphics", "items.h")

    # Step 1: per-item icon+palette symbols
    item_syms: dict[str, tuple[str, str]] = {}
    try:
        text = open(icon_table, encoding="utf-8", errors="surrogateescape").read()
        for m in re.finditer(
            r'\[(\w+)\]\s*=\s*\{(\w+),\s*(\w+)\}', text
        ):
            item_syms[m.group(1)] = (m.group(2), m.group(3))
    except OSError:
        pass
    # Renamed items (ITEM_ZORA_TUNIC -> ITEM_0EB) answer with their slot's row.
    # Callers that count or rewrite rows must dedupe by the slot name -- see
    # ItemsTabWidget._icon_key.
    _add_alias_keys(item_syms, _parse_item_aliases(project_path))

    # Step 2: symbol → relative path (icons only)
    sym_to_rel: dict[str, str] = {}
    try:
        text = open(gfx_header, encoding="utf-8", errors="surrogateescape").read()
        for m in re.finditer(
            r'const u32 (\w+)\[\]\s*=\s*INCBIN_U32\("([^"]+)"\)', text
        ):
            sym_to_rel[m.group(1)] = m.group(2)
    except OSError:
        pass

    # Step 3: resolve icon symbols to PNGs
    sym_to_png: dict[str, str] = {}
    for sym, rel in sym_to_rel.items():
        if not sym.startswith("gItemIcon_"):
            continue
        png_rel = re.sub(r"\.4bpp\.lz$", ".png", rel)
        abs_png = os.path.join(project_path, png_rel)
        if os.path.isfile(abs_png):
            sym_to_png[sym] = abs_png

    # Step 4: build default palette mapping (first palette seen for each icon)
    icon_to_default_pal: dict[str, str] = {}
    for _item, (icon_sym, pal_sym) in item_syms.items():
        if icon_sym not in icon_to_default_pal:
            icon_to_default_pal[icon_sym] = pal_sym

    # Step 5: sorted list of (icon_sym, png_path) for the picker
    icon_choices = sorted(sym_to_png.items(), key=lambda x: x[0])

    return item_syms, icon_choices, sym_to_png, icon_to_default_pal


def _parse_item_palettes(project_path: str) -> dict[str, str]:
    """{gItemIconPalette_X: abs .pal path} from src/data/graphics/items.h."""
    path = os.path.join(project_path, "src", "data", "graphics", "items.h")
    try:
        text = open(path, encoding="utf-8", errors="surrogateescape").read()
    except OSError:
        return {}
    return {
        m.group(1): os.path.join(project_path, m.group(2) + ".pal")
        for m in re.finditer(
            r'(\w+)\[\]\s*=\s*INCBIN_U\d+\("([^"]+)\.gbapal(?:\.lz)?"\)', text)
    }


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def _item_pixmap(png_path: str, pal_path: str = "") -> QPixmap | None:
    """An item icon in the palette the icon table gives it. Several items can
    share one picture and differ only in the palette (the TM discs), so the
    picture's name does not always tell which palette to use."""
    bus = _get_palette_bus()
    colors = []
    if pal_path and _stem(pal_path) != _stem(png_path):
        colors = bus.ensure_item_palette_file(pal_path, _stem(pal_path))
    return load_sprite_pixmap(
        png_path, colors or bus.ensure_item_palette_from_png(png_path))


def write_item_icon_entry(
    project_path: str, item_const: str, icon_sym: str, palette_sym: str
) -> bool:
    """Update a single item's icon entry in item_icon_table.h.
    Returns True on success."""
    icon_table = os.path.join(project_path, "src", "data", "item_icon_table.h")
    try:
        text = open(icon_table, encoding="utf-8", errors="surrogateescape").read()
    except OSError:
        return False

    # Match the line:  [ITEM_CONST] = {gItemIcon_X, gItemIconPalette_Y},
    pattern = re.compile(
        r'(\[\s*' + re.escape(item_const) + r'\s*\]\s*=\s*\{)\w+,\s*\w+(\})'
    )
    new_text, count = pattern.subn(
        r'\g<1>' + icon_sym + ', ' + palette_sym + r'\2', text
    )
    if count == 0:
        # A renamed item's row lives under its slot name ([ITEM_0EB] for
        # ITEM_ZORA_TUNIC) -- follow the alias and try that row.
        target = _parse_item_aliases(project_path).get(item_const)
        if target and target != item_const:
            pattern = re.compile(
                r'(\[\s*' + re.escape(target) + r'\s*\]\s*=\s*\{)\w+,\s*\w+(\})'
            )
            new_text, count = pattern.subn(
                r'\g<1>' + icon_sym + ', ' + palette_sym + r'\2', text
            )
    if count == 0:
        return False
    try:
        with open(icon_table, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_text)
        return True
    except OSError:
        return False


def resolve_item_icon_files(
    project_path: str, icon_sym: str, palette_sym: str
) -> tuple[str, str]:
    """Resolve an item's icon symbols to their on-disk SOURCE files.

    Returns ``(icon_png_abs, palette_pal_abs)``.  Either may be empty
    string if the symbol couldn't be resolved.

    The chain: ``src/data/graphics/items.h`` maps each symbol to a
    compressed build artefact —
      ``gItemIcon_X``        -> ``graphics/items/icons/x.4bpp.lz``
      ``gItemIconPalette_Y`` -> ``graphics/items/icon_palettes/y.gbapal.lz``
    The editable SOURCE files sit at the same paths with ``.png`` /
    ``.pal`` extensions.  The palette name is NOT assumed to match the
    icon name — it's resolved independently from ``palette_sym`` because
    several items legitimately share one palette across differently-named
    icons.
    """
    gfx_header = os.path.join(
        project_path, "src", "data", "graphics", "items.h"
    )
    sym_to_rel: dict[str, str] = {}
    try:
        text = open(gfx_header, encoding="utf-8",
                    errors="surrogateescape").read()
        for m in re.finditer(
            r'const u32 (\w+)\[\]\s*=\s*INCBIN_U32\("([^"]+)"\)', text
        ):
            sym_to_rel[m.group(1)] = m.group(2)
    except OSError:
        return "", ""

    icon_png = ""
    icon_rel = sym_to_rel.get(icon_sym, "")
    if icon_rel:
        icon_png = os.path.join(
            project_path, re.sub(r"\.4bpp\.lz$", ".png", icon_rel)
        )

    pal_pal = ""
    pal_rel = sym_to_rel.get(palette_sym, "")
    if pal_rel:
        pal_pal = os.path.join(
            project_path, re.sub(r"\.gbapal\.lz$", ".pal", pal_rel)
        )

    return icon_png, pal_pal


# ── styling ───────────────────────────────────────────────────────────────────

_CARD_SS = """
QGroupBox {
    font-weight: bold;
    font-size: 10px;
    border: 1px solid #383838;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 6px;
    background-color: #252525;
    color: #cccccc;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 5px;
    color: #777777;
    font-size: 9px;
    text-transform: uppercase;
    letter-spacing: 1px;
}
"""

_FIELD_SS = """
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {
    background-color: #1e1e1e;
    border: 1px solid #3a3a3a;
    border-radius: 4px;
    padding: 4px 7px;
    color: #e0e0e0;
    font-size: 12px;
    selection-background-color: #1565c0;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #1976d2;
}
QComboBox::drop-down {
    border: none; padding-right: 4px;
    subcontrol-position: center right;
    width: 18px;
}
QComboBox::down-arrow {
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid #aaa;
    margin-right: 6px;
}
QSpinBox::up-button, QSpinBox::down-button {
    background-color: #333333; border: none; width: 16px;
}
QCheckBox { color: #cccccc; font-size: 12px; spacing: 6px; }
QCheckBox::indicator {
    width: 14px; height: 14px;
    border: 1px solid #555555;
    border-radius: 3px;
    background-color: #1e1e1e;
}
QCheckBox::indicator:checked {
    background-color: #1976d2;
    border-color: #1976d2;
}
"""

_LIST_SS = """
QListWidget {
    background-color: #191919;
    border: none;
    outline: 0;
    font-size: 12px;
}
QListWidget::item {
    padding: 5px 8px;
    border-bottom: 1px solid #1f1f1f;
    color: #cccccc;
}
QListWidget::item:selected {
    background-color: #1565c0;
    color: #ffffff;
    border-bottom: 1px solid #1565c0;
}
QListWidget::item:hover:!selected {
    background-color: #232323;
}
"""

_SEARCH_SS = """
QLineEdit {
    background-color: #1e1e1e;
    border: none;
    border-bottom: 1px solid #383838;
    padding: 6px 10px;
    color: #cccccc;
    font-size: 12px;
    border-radius: 0px;
}
QLineEdit:focus { border-bottom: 1px solid #1976d2; }
"""

_SCROLL_SS = """
QScrollArea { background-color: #1a1a1a; border: none; }
QScrollBar:vertical {
    background-color: #1a1a1a; width: 8px; border: none;
}
QScrollBar::handle:vertical {
    background-color: #444444; border-radius: 4px; min-height: 20px;
}
QScrollBar::handle:vertical:hover { background-color: #555555; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

_PLACEHOLDER_ICON_SS = """
QLabel {
    background-color: #252525;
    border: 1px solid #383838;
    border-radius: 4px;
    color: #555555;
    font-size: 9px;
}
"""


# ── Two-line list delegate ────────────────────────────────────────────────────

class _TwoLineDelegate(QStyledItemDelegate):
    """Renders each list row as two lines: display name (top) + constant ID (bottom)."""

    _ROW_H    = 44
    _ICON_SZ  = 24
    _PAD_LEFT = 8
    _PAD_ICON = 6   # gap between icon right edge and text

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        painter.save()

        # ── background ──────────────────────────────────────────────────────
        # PyQt6 renamed individual state flags to QStyle.StateFlag.*
        try:
            _sel_flag  = QStyle.StateFlag.State_Selected
            _over_flag = QStyle.StateFlag.State_MouseOver
        except AttributeError:
            # Older PyQt6 / PyQt5 compat
            _sel_flag  = QStyle.State.State_Selected   # type: ignore[attr-defined]
            _over_flag = QStyle.State.State_MouseOver  # type: ignore[attr-defined]

        selected = bool(option.state & _sel_flag)
        hovered  = bool(option.state & _over_flag)
        if selected:
            painter.fillRect(option.rect, QColor("#1565c0"))
        elif hovered:
            painter.fillRect(option.rect, QColor("#232323"))
        else:
            painter.fillRect(option.rect, QColor("#191919"))

        r   = option.rect
        ix  = r.left() + self._PAD_LEFT
        iy  = r.top() + (r.height() - self._ICON_SZ) // 2
        # Available text width: from icon-right-edge to widget right minus padding.
        # Use r.width() (not r.right()) to avoid the inclusive-coordinate pitfall.
        text_w = r.left() + r.width() - (ix + self._ICON_SZ + self._PAD_ICON) - 4

        # ── icon ────────────────────────────────────────────────────────────
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon and not icon.isNull():
            # PyQt6: QIcon.paint() requires a QRect, not individual ints
            icon_rect = QRect(ix, iy, self._ICON_SZ, self._ICON_SZ)
            icon.paint(painter, icon_rect)

        tx = ix + self._ICON_SZ + self._PAD_ICON

        # ── display name ─────────────────────────────────────────────────────
        name_font = QFont()
        name_font.setPointSize(11)
        painter.setFont(name_font)
        painter.setPen(QColor("#ffffff") if selected else QColor("#d0d0d0"))
        name_rect = QRect(tx, r.top() + 5, max(text_w, 0), 17)
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        painter.drawText(name_rect,
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         name)

        # ── constant ID ───────────────────────────────────────────────────────
        id_font = QFont("Courier New")
        id_font.setPointSize(8)
        painter.setFont(id_font)
        painter.setPen(QColor("#aaaaaa") if selected else QColor("#555555"))
        id_rect = QRect(tx, r.top() + 24, max(text_w, 0), 14)
        const = index.data(Qt.ItemDataRole.UserRole) or ""
        painter.drawText(id_rect,
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         const)

        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(0, self._ROW_H)


def _card(title: str) -> tuple[QGroupBox, QFormLayout]:
    box = QGroupBox(title)
    box.setStyleSheet(_CARD_SS)
    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    form.setContentsMargins(12, 6, 12, 12)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(9)
    box.setLayout(form)
    return box, form


class _NamePicker(QComboBox):
    """The names of the numbers a spin box can hold, for a field whose number
    stands for a constant. Hidden for a field without names."""

    def __init__(self, spin: QSpinBox, parent: QWidget | None = None):
        super().__init__(parent)
        self._spin = spin
        self.setVisible(False)
        self.activated.connect(self._on_picked)
        spin.valueChanged.connect(self._show_value)

    def wheelEvent(self, event):
        event.ignore()

    def set_names(self, names: list[tuple[str, int]]) -> None:
        self.clear()
        for name, value in names:
            if self._spin.minimum() <= value <= self._spin.maximum():
                self.addItem(name, value)
        self.setVisible(self.count() > 0)
        self._show_value()

    def _show_value(self, *_):
        # No entry for a number without a name: it is shown as it is.
        self.setCurrentIndex(self.findData(self._spin.value()))

    def _on_picked(self, index: int) -> None:
        self._spin.setValue(self.itemData(index))


def _spin_with_names(spin: QSpinBox) -> tuple[QWidget, _NamePicker]:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    picker = _NamePicker(spin, box)
    row.addWidget(spin)
    row.addWidget(picker, 1)
    return box, picker


def _lbl(text: str) -> QLabel:
    l = QLabel(text)
    l.setStyleSheet("color: #777777; font-size: 11px;")
    return l


# ── Detail panel ─────────────────────────────────────────────────────────────

class ItemDetailPanel(QWidget):
    """Full-detail editor for a single item."""

    changed = pyqtSignal()
    import_icon_requested = pyqtSignal()   # user clicked "Import PNG as Icon…"

    # Scaled sizes for icon display
    _ICON_SIZE = 56    # pixels displayed in header

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._loading = False
        self._dirty = False
        # Max DISPLAYABLE item-name length = ITEM_NAME_LENGTH - 1 (the buffer's
        # last byte is the string terminator). Default to vanilla 14-1=13;
        # set_name_limit() overrides it from the loaded project's source.
        self._name_limit = 13
        self._sym_to_png: dict[str, str] = {}
        self._pal_files: dict[str, str] = {}
        self._icon_to_default_pal: dict[str, str] = {}
        self._current_icon_path: str = ""
        self.setStyleSheet(_FIELD_SS)
        self._build()

    # ── build ────────────────────────────────────────────────────────────────

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 20)
        root.setSpacing(12)

        # ── Header: icon + name + constant ───────────────────────────────────
        hdr = QHBoxLayout()
        hdr.setSpacing(14)

        # Icon placeholder / actual icon
        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(self._ICON_SIZE, self._ICON_SIZE)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_lbl.setStyleSheet(_PLACEHOLDER_ICON_SS)
        self._icon_lbl.setText("?")
        self._icon_lbl.setToolTip("Item icon (from graphics/items/icons/)")
        hdr.addWidget(self._icon_lbl)

        name_block = QVBoxLayout()
        name_block.setSpacing(3)

        self._hdr_name = QLabel("—")
        f = QFont()
        f.setPointSize(15)
        f.setBold(True)
        self._hdr_name.setFont(f)
        self._hdr_name.setStyleSheet("color: #ffffff; background: transparent;")
        name_block.addWidget(self._hdr_name)

        self._hdr_const = QLabel("")
        self._hdr_const.setStyleSheet(
            "color: #555555; font-family: 'Courier New'; font-size: 10px; background: transparent;"
        )
        name_block.addWidget(self._hdr_const)
        name_block.addStretch(1)

        hdr.addLayout(name_block)
        hdr.addStretch(1)
        root.addLayout(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #2e2e2e; border: none; max-height: 1px;")
        root.addWidget(sep)

        # ── Icon card (picker + open folder) ──────────────────────────────────
        icon_card, icon_form = _card("Icon")

        self.f_icon_combo = QComboBox()
        self.f_icon_combo.setIconSize(QSize(24, 24))
        self.f_icon_combo.setMinimumHeight(32)
        self.f_icon_combo.setEditable(True)
        self.f_icon_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.f_icon_combo.setToolTip("Choose which sprite icon this item displays")
        icon_form.addRow(_lbl("Sprite"), self.f_icon_combo)

        icon_btn_row = QHBoxLayout()
        icon_btn_row.setContentsMargins(0, 0, 0, 0)
        icon_btn_row.setSpacing(8)
        self._open_icon_btn = QPushButton("Open Icon in Folder")
        self._open_icon_btn.setFixedHeight(26)
        self._open_icon_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_icon_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2a2a; color: #aaaaaa;
                border: 1px solid #3a3a3a; border-radius: 4px;
                padding: 0 12px; font-size: 11px;
            }
            QPushButton:hover  { background-color: #333333; color: #cccccc; }
            QPushButton:pressed { background-color: #222222; }
        """)
        self._open_icon_btn.clicked.connect(self._on_open_icon)
        icon_btn_row.addWidget(self._open_icon_btn)

        self._import_icon_btn = QPushButton("Import PNG as Icon…")
        self._import_icon_btn.setFixedHeight(26)
        self._import_icon_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_icon_btn.setToolTip(
            "Replace this item's icon with a PNG.  An indexed 8-bit PNG\n"
            "(≤16 colours) is used directly; any other PNG opens the\n"
            "manual palette picker so you choose the 16 colours and the\n"
            "image is remapped.  Item icons are 24×24.  Writes the icon\n"
            "PNG + palette to disk — run Make to rebuild."
        )
        self._import_icon_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2a2a; color: #aaaaaa;
                border: 1px solid #3a3a3a; border-radius: 4px;
                padding: 0 12px; font-size: 11px;
            }
            QPushButton:hover  { background-color: #333333; color: #cccccc; }
            QPushButton:pressed { background-color: #222222; }
        """)
        self._import_icon_btn.clicked.connect(self.import_icon_requested.emit)
        icon_btn_row.addWidget(self._import_icon_btn)

        icon_btn_row.addStretch(1)
        icon_form.addRow(icon_btn_row)

        root.addWidget(icon_card)

        # ── Identity card ─────────────────────────────────────────────────────
        id_card, id_form = _card("Identity")

        self.f_name = QLineEdit()
        # DO NOT put the name limit on the widget. setMaxLength truncates
        # inside setText(), so loading an item whose stored name measured
        # "too long" silently shortened the user's data before they touched
        # anything — that is what destroyed '{POKEBLOCK} CASE' on 2026-10-29.
        # The real limit is ENCODED BYTES (see core/gba_text_bytes) and is
        # enforced in collect(), which refuses an over-limit name and keeps the
        # previous value. This ceiling exists only so the box cannot grow
        # without bound; it is far above any nameable length.
        self.f_name.setMaxLength(self._TYPING_CEILING)
        self.f_name.setPlaceholderText("In-game display name")
        self._name_counter = QLabel(f"0/{self._name_limit}")
        self._name_counter.setStyleSheet("color: #888888; font-size: 10px; font-family: 'Courier New';")
        self._name_counter.setToolTip("Characters used / max name length (ITEM_NAME_LENGTH - 1)")
        def _update_name_counter(text):
            # Counts ENCODED BYTES, not characters: '{POKEBLOCK}' is 11
            # characters but 5 bytes. '?' means this project's charmap cannot
            # resolve part of the text (a custom code) — never guessed at, and
            # never treated as overflow.
            used = self._encoded_name_len(text)
            cap = self._usable_name_bytes()
            self._name_counter.setText(
                f"{'?' if used is None else used}/{cap}")
            over = used is not None and used > cap
            at_limit = used is not None and used == cap
            colour = "#e57373" if over else ("#ffb74d" if at_limit else "#888888")
            self._name_counter.setStyleSheet(
                f"color: {colour}; font-size: 10px; font-family: 'Courier New';"
            )
            self._name_counter.setToolTip(
                f"Encoded bytes used / available ({cap}; the engine buffer is "
                f"{self._name_limit_bytes} including the terminator). "
                f"Control codes such as {{POKEBLOCK}} cost their real byte "
                f"count, not their letters."
            )
        self._update_name_counter = _update_name_counter
        self.f_name.textChanged.connect(_update_name_counter)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(6)
        name_row.addWidget(self.f_name)
        name_row.addWidget(self._name_counter)
        id_form.addRow(_lbl("Name"), name_row)

        self.f_pocket = QComboBox()
        for display, val in POCKET_CHOICES:
            self.f_pocket.addItem(display, val)
        id_form.addRow(_lbl("Pocket"), self.f_pocket)

        self.f_price = QSpinBox()
        self.f_price.setRange(0, 999_999)
        self.f_price.setSingleStep(100)
        self.f_price.setGroupSeparatorShown(True)
        id_form.addRow(_lbl("Price"), self.f_price)

        root.addWidget(id_card)

        # ── Description card ──────────────────────────────────────────────────
        desc_card, desc_form = _card("Description")

        self.f_description = DexDescriptionEdit(max_chars_per_line=36, max_lines=3)
        self.f_description.setMinimumHeight(70)
        self.f_description.setMaximumHeight(110)
        self.f_description.setFont(QFont("Courier New", 10))
        self.f_description.setPlaceholderText("Bag description shown in-game…")
        self._desc_counter = QLabel()
        self._desc_counter.setTextFormat(Qt.TextFormat.RichText)
        self.f_description.set_counter_label(self._desc_counter)
        desc_form.addRow(self.f_description)
        desc_form.addRow(self._desc_counter)

        root.addWidget(desc_card)

        # ── Hold effect card ──────────────────────────────────────────────────
        hold_card, hold_form = _card("Hold Effect")

        self.f_holdEffect = QComboBox()
        self.f_holdEffect.setEditable(True)
        self.f_holdEffect.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._hold_effects: dict = {}
        hold_form.addRow(_lbl("Effect"), self.f_holdEffect)

        self.f_holdEffectParam = QSpinBox()
        self.f_holdEffectParam.setRange(0, 255)
        param_box, self._param_names = _spin_with_names(self.f_holdEffectParam)
        hold_form.addRow(_lbl("Param"), param_box)
        self._hold_note = QLabel()
        self._hold_note.setWordWrap(True)
        self._hold_note.setStyleSheet("color: #888;")
        hold_form.addRow(self._hold_note)

        # Only for projects that have a Fling table (see core/item_fling.py)
        self.f_fling = QSpinBox()
        self.f_fling.setSpecialValueText("0 (cannot be thrown)")
        self._fling_touched = False
        hold_form.addRow(_lbl("Fling Power"), self.f_fling)
        self._hold_form = hold_form
        hold_form.setRowVisible(self._hold_note, False)
        self.set_fling_table(None)

        root.addWidget(hold_card)

        # ── Use functions card ─────────────────────────────────────────────────
        use_card, use_form = _card("Use Functions")

        self.f_fieldUseFunc = QComboBox()
        self.f_fieldUseFunc.setEditable(True)
        self.f_fieldUseFunc.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for fn in FIELD_USE_FUNC_CHOICES:
            self.f_fieldUseFunc.addItem(fn)
        self.f_fieldUseFunc.setToolTip(
            "What happens when the player uses this item from the Bag.\n"
            "EvoItem = evolution stone, Medicine = heal HP, etc."
        )
        use_form.addRow(_lbl("Field Use"), self.f_fieldUseFunc)

        self.f_battleUsage = QSpinBox()
        self.f_battleUsage.setRange(0, 255)
        self.f_battleUsage.setToolTip("0 = not usable  |  1 = usable  |  2 = Poké Ball")
        use_form.addRow(_lbl("Battle Usage"), self.f_battleUsage)

        self.f_battleUseFunc = QComboBox()
        self.f_battleUseFunc.setEditable(True)
        self.f_battleUseFunc.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for fn in BATTLE_USE_FUNC_CHOICES:
            self.f_battleUseFunc.addItem(fn)
        self.f_battleUseFunc.setToolTip(
            "What happens when the player uses this item during battle.\n"
            "Medicine = heal, PokeBallEtc = catch, StatBooster = X Attack/etc."
        )
        use_form.addRow(_lbl("Battle Use Func"), self.f_battleUseFunc)

        root.addWidget(use_card)

        # ── Properties card ────────────────────────────────────────────────────
        prop_card, prop_form = _card("Properties")

        # Editable: the engine's item "type" field is overloaded — most items
        # use an ITEM_TYPE_* constant, but Poké Balls store a numeric ball id
        # in the same field. set_enum_choices() fills the ITEM_TYPE_* names
        # (parsed from the project source) as suggestions; any value (name or
        # number) is accepted and preserved verbatim.
        self.f_type = QComboBox()
        self.f_type.setEditable(True)
        self.f_type.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.f_type.setToolTip(
            "Item-type value. Most items use an ITEM_TYPE_* constant (from the "
            "project's source); Poké Balls store a numeric ball id here, so a "
            "raw number is also accepted."
        )
        prop_form.addRow(_lbl("Item Type"), self.f_type)

        self.f_importance = QCheckBox("Important item  (Key Item behaviour)")
        prop_form.addRow(self.f_importance)

        self.f_registrability = QCheckBox("Registerable via Select button")
        prop_form.addRow(self.f_registrability)

        self.f_secondaryId = QSpinBox()
        self.f_secondaryId.setRange(0, 255)
        secondary_box, self._secondary_names = _spin_with_names(self.f_secondaryId)
        prop_form.addRow(_lbl("Secondary ID"), secondary_box)

        root.addWidget(prop_card)
        root.addStretch(1)

        # ── signals ───────────────────────────────────────────────────────────
        self.f_name.textChanged.connect(self._emit)
        self.f_description.textChanged.connect(self._emit)
        self.f_fieldUseFunc.currentTextChanged.connect(self._emit)
        self.f_battleUseFunc.currentTextChanged.connect(self._emit)
        self.f_holdEffect.currentTextChanged.connect(self._emit)
        self.f_holdEffect.currentTextChanged.connect(self._show_hold_effect)
        self.f_type.currentTextChanged.connect(self._emit)
        for w in (self.f_price, self.f_holdEffectParam, self.f_battleUsage, self.f_secondaryId):
            w.valueChanged.connect(self._emit)
        self.f_fling.valueChanged.connect(self._on_fling_changed)
        self.f_pocket.currentIndexChanged.connect(self._emit)
        for w in (self.f_importance, self.f_registrability):
            w.checkStateChanged.connect(self._emit)
        self.f_icon_combo.currentIndexChanged.connect(self._on_icon_changed)
        self.set_hold_effects([])

    def set_hold_effects(self, effects) -> None:
        """Offer the hold effects of the open project (``core.item_enums``
        ``HoldEffect`` entries). An empty list means it declares none: the
        built-in list is offered then."""
        self._loading = True
        try:
            self._hold_effects = {e.name: e for e in effects}
            self.f_holdEffect.clear()
            self.f_holdEffect.addItems(list(self._hold_effects) or HOLD_EFFECT_CHOICES)
            self._show_hold_effect()
        finally:
            self._loading = False

    def _show_hold_effect(self, *_):
        """What the project's own comment says about the chosen effect, and the
        names of the numbers it takes."""
        effect = self._hold_effects.get(self.f_holdEffect.currentText())
        note = effect.note if effect else ""
        self._hold_note.setText(note)
        self._hold_form.setRowVisible(self._hold_note, bool(note))
        values = effect.values if effect else {}
        self._param_names.set_names(values.get("param") or values.get("holdEffectParam") or [])
        self._secondary_names.set_names(values.get("secondaryId") or [])

    @staticmethod
    def _load_number(spin: QSpinBox, value, tip: str) -> None:
        """Show a number. A value the project writes as text, or one the box
        has no room for, is kept as it is and cannot be changed here."""
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = None
        fits = number is not None and spin.minimum() <= number <= spin.maximum()
        spin.setEnabled(fits)
        spin.setValue(number if fits else 0)
        spin.setToolTip(tip if fits else
                        f"Written as \"{value}\" in the project's item data, so "
                        f"it is kept and can only be changed there.")

    def _emit(self, *_):
        if not self._loading:
            self._dirty = True
            # Live-update the header name as the user types
            if self.sender() is self.f_name:
                self._hdr_name.setText(self.f_name.text() or "—")
            self.changed.emit()

    def _on_fling_changed(self, *_):
        if not self._loading:
            self._fling_touched = True
            self._emit()

    def set_fling_table(self, table) -> None:
        """Offer the Fling power only in a project that has a table for it."""
        self._hold_form.setRowVisible(self.f_fling, table is not None)
        if table is not None:
            self.f_fling.setRange(0, table.maximum)

    def load_fling(self, power: int, locked: str | None) -> None:
        """Show an item's power. *locked* is the text of an entry that is not
        a plain number; it is shown and left alone."""
        self._loading = True
        try:
            self._fling_touched = False
            self.f_fling.setEnabled(locked is None)
            self.f_fling.setValue(power)
            self.f_fling.setToolTip(
                "Power of the move Fling when a Pok\u00e9mon throws this held item.\n"
                "0 = it cannot be thrown." if locked is None else
                f"Written as \"{locked}\" in the project's source, so it can "
                f"only be changed there.")
        finally:
            self._loading = False

    def _on_icon_changed(self, idx):
        """User picked a different icon from the combo."""
        if self._loading or idx < 0:
            return
        sym = self.f_icon_combo.itemData(Qt.ItemDataRole.UserRole)
        if sym is None:
            sym = self.f_icon_combo.itemData(idx, Qt.ItemDataRole.UserRole)
        if not sym:
            return
        png = self._sym_to_png.get(sym, "")
        self.set_icon(png, self._pal_files.get(self.get_default_palette(sym), ""))
        self._current_icon_path = png
        self._dirty = True
        self.changed.emit()

    def _on_open_icon(self):
        path = getattr(self, "_current_icon_path", "")
        if path:
            open_in_folder(path)

    # ── public API ────────────────────────────────────────────────────────────

    def set_icon_choices(self, icon_choices: list[tuple[str, str]],
                         sym_to_png: dict[str, str],
                         icon_to_default_pal: dict[str, str],
                         pal_files: dict[str, str]):
        """Populate the icon picker combo.
        icon_choices: [(gItemIcon_Symbol, abs_png_path)]
        pal_files: {gItemIconPalette_Symbol: abs_pal_path}
        """
        self._pal_files = pal_files
        self._sym_to_png = sym_to_png
        self._icon_to_default_pal = icon_to_default_pal
        self.f_icon_combo.blockSignals(True)
        self.f_icon_combo.clear()
        for sym, png_path in icon_choices:
            # Display name: strip "gItemIcon_" prefix
            display = sym.replace("gItemIcon_", "")
            icon = QIcon()
            if png_path and os.path.isfile(png_path):
                # Re-index through the live palette (bus-cached or
                # disk-loaded) so mid-edit palette changes show up in
                # the combo's icon thumbs.
                pm = _item_pixmap(
                    png_path, pal_files.get(icon_to_default_pal.get(sym, ""), ""))
                if pm is not None and not pm.isNull():
                    pm = pm.scaled(
                        24, 24,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.FastTransformation,
                    )
                    icon = QIcon(pm)
            self.f_icon_combo.addItem(icon, display, sym)
        self.f_icon_combo.blockSignals(False)

    def set_icon(self, png_path: str | None, pal_path: str = ""):
        """Display the item icon from a PNG path, or a placeholder if None.

        Re-indexes through the live .pal (RAM-cached edits first, then
        disk) so Graphics-tab palette edits propagate to this detail
        header immediately.
        """
        if png_path and os.path.isfile(png_path):
            pm = _item_pixmap(png_path, pal_path)
            if pm is not None and not pm.isNull():
                pm = pm.scaled(
                    self._ICON_SIZE, self._ICON_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                self._icon_lbl.setPixmap(pm)
                self._icon_lbl.setStyleSheet(
                    "QLabel { background: transparent; border: none; }"
                )
                self._icon_lbl.setText("")
                return
            # Fall through to placeholder if reskin failed.
        self._icon_lbl.setPixmap(QPixmap())
        self._icon_lbl.setStyleSheet(_PLACEHOLDER_ICON_SS)
        self._icon_lbl.setText("?")

    @staticmethod
    def _select_or_add_combo_data(combo: "QComboBox", value) -> None:
        """Select the combo entry whose userData == *value*.

        If the project uses a custom/unknown enum constant that isn't in our
        built-in choice list (e.g. a project-added POCKET_EQUIPMENT or
        ITEM_TYPE_BAG_MENU), append it verbatim and select it — so it
        round-trips on save instead of being silently coerced to the default
        (index 0). The data is stored as a string so currentData() returns the
        original constant unchanged.
        """
        sval = str(value)
        idx = combo.findData(sval)
        if idx < 0:
            combo.addItem(sval, sval)
            idx = combo.count() - 1
        combo.setCurrentIndex(idx)

    @staticmethod
    def _coerce_type_value(value):
        """Normalise the Item Type field back to its source form.

        Built-in numeric types (vanilla items.json stores ``type`` as a small
        integer) become an int; custom enum constants (``ITEM_TYPE_*`` strings
        a project may add) are preserved verbatim as strings so they aren't
        destroyed by an ``int()`` coercion.
        """
        if value is None or value == "":
            return 0
        s = str(value)
        if s.lstrip("+-").isdigit():
            return int(s)
        return s

    @staticmethod
    def _keep_if_unrepresentable(base: dict, field: str, widget_value):
        """Guard for fields backed by a numeric spinbox / bool checkbox.

        Those widgets can only hold a number — but a project may store a string
        ENUM in such a field (e.g. a fishing rod's ``secondaryId`` is
        ``"OLD_ROD"``/``"GOOD_ROD"``/``"SUPER_ROD"``). That value loads as 0 and
        would be saved back as 0, silently destroying it. So if the item's
        stored value is a non-numeric string the widget can't represent, return
        it VERBATIM instead of the widget's coerced number — never coerce an
        unrecognized value to 0. A genuinely numeric field is unaffected (the
        widget round-trips it), so real edits still save.
        """
        orig = base.get(field)
        if isinstance(orig, str) and not orig.lstrip("+-").isdigit():
            return orig
        return widget_value

    def merge_pocket_values(self, pockets) -> None:
        """Ensure every pocket constant actually used by the project is a
        selectable option, even one the source headers didn't define (stale or
        hand-authored), so it's preserved verbatim rather than coerced.

        Item type needs no equivalent — its combo is editable and preserves any
        value (name or numeric ball id) on its own.
        """
        self._loading = True
        try:
            for val in pockets:
                if val is None:
                    continue
                if self.f_pocket.findData(str(val)) < 0:
                    self.f_pocket.addItem(str(val), str(val))
        finally:
            self._loading = False

    def set_enum_choices(self, pocket_choices, type_choices) -> None:
        """Rebuild the Pocket / Item-Type combos from the PROJECT'S OWN parsed
        constants (``core.item_enums``), not a hardcoded vanilla list — the
        user's hack is not Kanto. Each arg is ``[(display, stored_value)]``.
        Falls back to the built-in lists ONLY if a list is empty (a project
        that defines no such constants), so a dropdown is never empty.
        """
        self._loading = True
        try:
            self.f_pocket.clear()
            for display, val in (pocket_choices or POCKET_CHOICES):
                self.f_pocket.addItem(display, val)
            # f_type is an editable combo (overloaded engine field): add the
            # parsed ITEM_TYPE_* names as suggestions; load_item shows whatever
            # each item actually stores (name OR numeric ball id) and collect
            # preserves it. Fall back to the built-in numeric values.
            self.f_type.clear()
            type_values = [v for _d, v in type_choices] if type_choices \
                else [v for _d, v in ITEM_TYPE_CHOICES]
            for val in type_values:
                self.f_type.addItem(str(val))
        finally:
            self._loading = False

    # A ceiling only, so the box cannot grow without bound. It is NOT the
    # name limit — see collect() for the real, byte-based enforcement.
    _TYPING_CEILING = 120

    # CLASS-LEVEL DEFAULTS, and they must stay class-level. The panel is
    # constructed before any project is loaded (and directly, by tests), but
    # _update_name_counter runs on every textChanged. PyQt6 routes a slot
    # exception out of band and ABORTS THE PROCESS — an AttributeError here
    # crashed the whole test run with STATUS_STACK_BUFFER_OVERRUN rather than
    # failing a test. Do not move these into set_name_limit_for_project().
    _name_limit_bytes = 14        # vanilla ITEM_NAME_LENGTH; refined per project
    _text_bytes = None            # no charmap yet -> everything unmeasurable

    def set_name_limit_for_project(self, project_path: str) -> None:
        """Point the name field at this project's charmap and buffer size.

        Replaces the old character cap. Nothing is truncated here or later;
        the limit is applied when the edit is committed.
        """
        self._project_root_for_text = project_path or ""
        try:
            from core.gba_text_bytes import load_text_bytes
            self._text_bytes = load_text_bytes(project_path)
            self._name_limit_bytes = self._text_bytes.name_limit()
        except Exception:
            # No charmap / unreadable project: measure nothing and block
            # nothing. Degrading to "unmeasurable" is the safe direction.
            self._text_bytes = None
        self.f_name.setMaxLength(self._TYPING_CEILING)
        self._update_name_counter(self.f_name.text())

    def _encoded_name_len(self, text: str):
        """Encoded byte length, or None when it cannot be measured."""
        tb = getattr(self, "_text_bytes", None)
        if tb is None:
            return None
        try:
            return tb.encoded_len(text)
        except Exception:
            return None

    def _usable_name_bytes(self) -> int:
        """Bytes available for the name once the terminator is reserved.

        Never raises: this runs inside a Qt slot, where an exception aborts
        the process instead of failing cleanly.
        """
        try:
            return max(0, int(self._name_limit_bytes) - 1)
        except Exception:
            return 13          # vanilla ITEM_NAME_LENGTH - 1

    def _name_is_acceptable(self, text: str) -> bool:
        """False only when the name is MEASURABLY over the engine's buffer."""
        used = self._encoded_name_len(text)
        if used is None:
            return True          # unmeasurable is never rejected
        return used <= self._usable_name_bytes()

    def set_name_limit(self, max_chars: int) -> None:
        """Cap the item-name field at *max_chars* (the project's
        ITEM_NAME_LENGTH - 1, i.e. the max DISPLAYABLE name length). Blocks
        typing past it and refreshes the counter. Called from the tab's load so
        the cap follows the loaded project, not a hardcoded value."""
        try:
            cap = int(max_chars)
        except (TypeError, ValueError):
            return
        if cap < 1:
            return
        self._name_limit = cap
        # Kept working for existing callers, but it no longer caps the WIDGET:
        # setMaxLength truncates inside setText(), which is what shortened
        # stored names on load. `cap` is the max displayable length, so the
        # buffer it implies is cap + 1 (the extra byte is the terminator).
        self._name_limit_bytes = cap + 1
        self._update_name_counter(self.f_name.text())

    def load_item(self, const: str, data: dict, icon_path: str | None = None,
                  icon_sym: str | None = None, pal_path: str = ""):
        self._loading = True
        try:
            name = data.get("english") or data.get("name") or ""
            self._hdr_name.setText(name or const)
            self._hdr_const.setText(const)
            self.set_icon(icon_path, pal_path)
            self._current_icon_path = icon_path or ""

            # Select icon in combo. ALWAYS set it -- never leave the previous
            # item's selection standing. A stale selection is not just a wrong
            # label: get_selected_icon_sym() reads it on _flush, so editing any
            # other field of an icon-less item queued the PREVIOUS item's icon
            # as a change. No entry, or a symbol not in the picker, shows as
            # no selection (index -1 -> get_selected_icon_sym() is None).
            idx = (self.f_icon_combo.findData(icon_sym, Qt.ItemDataRole.UserRole)
                   if icon_sym else -1)
            self.f_icon_combo.setCurrentIndex(idx)
            if idx < 0:
                self.f_icon_combo.setEditText(
                    icon_sym.replace("gItemIcon_", "") if icon_sym else "(no icon entry)"
                )

            self.f_name.setText(name)

            try:
                self.f_price.setValue(int(data.get("price", 0)))
            except (TypeError, ValueError):
                self.f_price.setValue(0)

            # Custom/unknown pockets are added verbatim by the helper so the
            # value survives a save instead of snapping to index 0.
            self._select_or_add_combo_data(
                self.f_pocket, data.get("pocket", "POCKET_ITEMS")
            )

            desc = data.get("description_english") or data.get("description") or ""
            # stored with literal \n; convert to real newlines for the editor
            self.f_description.setPlainText(desc.replace("\\n", "\n"))

            he = str(data.get("holdEffect", "HOLD_EFFECT_NONE"))
            he_idx = self.f_holdEffect.findText(he)
            if he_idx >= 0:
                self.f_holdEffect.setCurrentIndex(he_idx)
            else:
                self.f_holdEffect.setCurrentText(he)

            self._load_number(
                self.f_holdEffectParam, data.get("holdEffectParam", 0),
                "Number the effect works with (e.g. HP restored by RESTORE_HP)")
            self._param_names.setEnabled(self.f_holdEffectParam.isEnabled())

            field_fn = str(data.get("fieldUseFunc") or "NULL")
            fi = self.f_fieldUseFunc.findText(field_fn)
            if fi >= 0:
                self.f_fieldUseFunc.setCurrentIndex(fi)
            else:
                self.f_fieldUseFunc.setCurrentText(field_fn)

            battle_fn = str(data.get("battleUseFunc") or "NULL")
            bi = self.f_battleUseFunc.findText(battle_fn)
            if bi >= 0:
                self.f_battleUseFunc.setCurrentIndex(bi)
            else:
                self.f_battleUseFunc.setCurrentText(battle_fn)

            try:
                self.f_battleUsage.setValue(int(data.get("battleUsage", 0)))
            except (TypeError, ValueError):
                self.f_battleUsage.setValue(0)

            # Item type is an editable combo: show whatever the item stores —
            # an ITEM_TYPE_* name or a numeric ball id — preserved verbatim.
            type_val = str(data.get("type", 0))
            ti = self.f_type.findText(type_val)
            if ti >= 0:
                self.f_type.setCurrentIndex(ti)
            else:
                self.f_type.setCurrentText(type_val)

            self.f_importance.setChecked(bool(data.get("importance", 0)))
            self.f_registrability.setChecked(bool(data.get("registrability", 0)))

            self._load_number(self.f_secondaryId, data.get("secondaryId", 0),
                              "Secondary ID (rod tier, etc.)")
            self._secondary_names.setEnabled(self.f_secondaryId.isEnabled())

        finally:
            self._loading = False
            self._dirty = False

    def get_selected_icon_sym(self) -> str | None:
        """Return the currently selected icon symbol, or None if unchanged."""
        idx = self.f_icon_combo.currentIndex()
        if idx >= 0:
            return self.f_icon_combo.itemData(idx, Qt.ItemDataRole.UserRole)
        return None

    def get_default_palette(self, icon_sym: str) -> str:
        """Return a suitable palette for *icon_sym*."""
        pal_map = getattr(self, "_icon_to_default_pal", {})
        return pal_map.get(icon_sym, "gItemIconPalette_QuestionMark")

    def collect(self, base: dict) -> dict:
        # Starts from the loaded item dict, so any field the editor doesn't
        # touch at all is preserved as-is. Each numeric/bool field below is run
        # through _keep_if_unrepresentable so a string-enum value the spinbox /
        # checkbox can't hold (e.g. a rod's secondaryId) is never coerced to 0.
        keep = self._keep_if_unrepresentable
        d = dict(base)
        # The name limit is applied HERE, not by the widget. An over-limit name
        # is refused and the previous value kept intact — never trimmed, and
        # never when the text could not be measured.
        _name = self.f_name.text()
        if self._name_is_acceptable(_name):
            d["english"] = _name
        else:
            self._last_name_rejection = (
                f"That name needs {self._encoded_name_len(_name)} bytes but "
                f"only {self._usable_name_bytes()} are available, so it was "
                f"not applied. The previous name was kept.")
            d["english"] = base.get("english", base.get("name", ""))
        d["price"] = keep(base, "price", self.f_price.value())
        d["pocket"] = self.f_pocket.currentData()
        # convert real newlines back to the GBA literal \n separator
        d["description_english"] = self.f_description.toPlainText().replace("\n", "\\n")
        d["holdEffect"] = self.f_holdEffect.currentText()
        if self.f_holdEffectParam.isEnabled():
            d["holdEffectParam"] = self.f_holdEffectParam.value()
        d["fieldUseFunc"] = self.f_fieldUseFunc.currentText() or "NULL"
        d["battleUsage"] = keep(base, "battleUsage", self.f_battleUsage.value())
        d["battleUseFunc"] = self.f_battleUseFunc.currentText() or "NULL"
        d["type"] = self._coerce_type_value(self.f_type.currentText())
        d["importance"] = keep(base, "importance", int(self.f_importance.isChecked()))
        d["registrability"] = keep(base, "registrability", int(self.f_registrability.isChecked()))
        if self.f_secondaryId.isEnabled():
            d["secondaryId"] = self.f_secondaryId.value()
        return d

    def clear(self):
        self._loading = True
        try:
            self._hdr_name.setText("—")
            self._hdr_const.setText("")
            self.set_icon(None)
            self._current_icon_path = ""
            if self.f_icon_combo.count():
                self.f_icon_combo.setCurrentIndex(0)
            self.f_name.clear()
            self.f_price.setValue(0)
            self.f_pocket.setCurrentIndex(0)
            self.f_description.clear()
            self.f_holdEffect.setCurrentIndex(0)
            self.f_holdEffectParam.setValue(0)
            self.f_fieldUseFunc.setCurrentIndex(0)
            self.f_battleUsage.setValue(0)
            self.f_battleUseFunc.setCurrentIndex(0)
            self.f_type.setCurrentIndex(0)
            self.f_importance.setChecked(False)
            self.f_registrability.setChecked(False)
            self.f_secondaryId.setValue(0)
            self.f_fling.setValue(0)
            self._fling_touched = False
        finally:
            self._loading = False
            self._dirty = False


# ── Main tab widget ───────────────────────────────────────────────────────────

class ItemsTabWidget(QWidget):
    """
    Premium Items Editor:
      Left  — searchable list of all items, each showing its in-game icon
      Right — scrollable form with every Item struct field + large icon header

    Signals:
      item_modified    — any field edit (for dirty-flag in MainWindow)
      reset_requested  — Reset to Vanilla button clicked
    """

    item_modified    = pyqtSignal()
    reset_requested  = pyqtSignal()
    rename_requested = pyqtSignal(str)   # emits the current item constant

    _LIST_ICON = 24     # px for list-row icons
    _LIST_ROW_H = 34    # forced row height for consistent icon display

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._items:    dict[str, dict] = {}   # const → data
        self._order:    list[str]       = []   # display order
        self._icons:    dict[str, str]  = {}   # const → abs png path
        self._current:  str | None      = None
        self._icon_cache: dict[str, QIcon] = {}
        self._item_syms:  dict[str, tuple[str, str]] = {}  # const → (icon_sym, pal_sym); aliases included
        self._item_aliases: dict[str, str] = {}             # ITEM_ZORA_TUNIC → ITEM_0EB (items.h #defines)
        self._project_path: str = ""
        self._icon_dirty: dict[str, tuple[str, str]] = {}  # const → (new_icon, new_pal)
        self._fling = None                        # FlingTable, if the project has one
        self._fling_dirty: dict[str, int] = {}    # name in the table → new power
        self._build()
        # Prevent scroll-wheel from changing combos/spins unless clicked
        try:
            from ui.custom_widgets.scroll_guard import install_scroll_guard_recursive
            install_scroll_guard_recursive(self)
        except Exception:
            pass
        # Subscribe to cross-tab palette edits so item thumbnails update
        # the moment the Graphics → Items palette changes — even without
        # a save.
        try:
            _get_palette_bus().palette_changed.connect(
                self._on_item_palette_changed
            )
        except Exception:
            pass

    def _on_item_palette_changed(self, category: str, key: str) -> None:
        """Drop stale thumbnail caches and re-render visible rows."""
        if category != CAT_ITEM_ICON:
            return
        # Wipe the thumbnail cache unconditionally — an item's list-row
        # cache-key is the ITEM_* const, but the bus key might be the
        # PNG path (when pushed by ensure_* helpers) or the item slug
        # (when pushed by the Graphics editor). Easier to nuke the
        # whole cache than reverse-map.
        self._icon_cache.clear()
        try:
            # Force visible rows to repaint with new icons.
            vp = self._list.viewport() if hasattr(self, "_list") else None
            if vp is not None:
                vp.update()
        except Exception:
            pass
        # Re-render the currently open detail header too.
        try:
            if self._current and self._detail is not None:
                png = self._icons.get(self._current, "")
                if png:
                    self._detail.set_icon(png, self._pal_path_for(self._current))
        except Exception:
            pass

    # ── build ────────────────────────────────────────────────────────────────

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── top toolbar ───────────────────────────────────────────────────────
        toolbar = QFrame()
        toolbar.setFixedHeight(38)
        toolbar.setStyleSheet(
            "QFrame { background-color: #1f1f1f; border-bottom: 1px solid #2e2e2e; }"
        )
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(10, 0, 10, 0)
        tb.setSpacing(8)

        title_lbl = QLabel("Items")
        title_lbl.setStyleSheet(
            "color: #999999; font-size: 11px; font-weight: bold;"
        )
        tb.addWidget(title_lbl)
        tb.addStretch(1)

        self._reset_btn = QPushButton("↺  Reset to Vanilla")
        self._reset_btn.setFixedHeight(26)
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2a2a; color: #999999;
                border: 1px solid #3a3a3a; border-radius: 4px;
                padding: 0 12px; font-size: 11px;
            }
            QPushButton:hover  { background-color: #333333; color: #cccccc; }
            QPushButton:pressed { background-color: #222222; }
        """)
        self._reset_btn.clicked.connect(self.reset_requested)
        tb.addWidget(self._reset_btn)

        self._rename_btn = QPushButton("✎  Rename…")
        self._rename_btn.setFixedHeight(26)
        self._rename_btn.setEnabled(False)
        self._rename_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rename_btn.setToolTip(
            "Rename this item — its in-game name, its constant, or both.\n"
            "A constant rename is applied across the whole project on Save.")
        self._rename_btn.setStyleSheet("""
            QPushButton {
                background-color: #2a2a2a; color: #aaaaaa;
                border: 1px solid #3a3a3a; border-radius: 4px;
                padding: 0 12px; font-size: 11px;
            }
            QPushButton:hover  { background-color: #333333; color: #cccccc; }
            QPushButton:pressed { background-color: #222222; }
            QPushButton:disabled { color: #555555; border-color: #2a2a2a; }
        """)
        self._rename_btn.clicked.connect(
            lambda: self.rename_requested.emit(self._current or "")
        )
        tb.addWidget(self._rename_btn)

        outer.addWidget(toolbar)

        # ── splitter ──────────────────────────────────────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setStyleSheet("QSplitter::handle { background-color: #2e2e2e; }")

        # Left panel
        left = QWidget()
        left.setMinimumWidth(190)
        left.setMaximumWidth(300)
        left.setStyleSheet("background-color: #191919;")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)

        self._search = QLineEdit()
        self._search.setPlaceholderText("  Search items…")
        self._search.setClearButtonEnabled(True)
        self._search.setStyleSheet(_SEARCH_SS)
        self._search.setFixedHeight(34)
        self._search.textChanged.connect(self._filter)
        lv.addWidget(self._search)

        self._list = QListWidget()
        self._list.setStyleSheet(_LIST_SS)
        self._list.setIconSize(QSize(self._LIST_ICON, self._LIST_ICON))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setUniformItemSizes(False)
        self._list.setItemDelegate(_TwoLineDelegate(self._list))
        self._list.currentItemChanged.connect(self._on_selected)
        lv.addWidget(self._list)

        # Right panel
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(_SCROLL_SS)

        self._detail = ItemDetailPanel()
        self._detail.setStyleSheet(
            "ItemDetailPanel { background-color: #1a1a1a; }" + _FIELD_SS
        )
        self._detail.changed.connect(self._on_changed)
        self._detail.import_icon_requested.connect(self._on_import_icon)
        scroll.setWidget(self._detail)

        splitter.addWidget(left)
        splitter.addWidget(scroll)
        splitter.setSizes([230, 800])

        outer.addWidget(splitter)

    # ── public API ────────────────────────────────────────────────────────────

    def load_items(self, items: dict | list, project_path: str = ""):
        """Populate from a dict {const: data} or list of data dicts.
        Pass *project_path* to resolve item icons from the ROM source tree.
        """
        self._items.clear()
        self._order.clear()
        self._current = None
        self._icon_cache.clear()
        self._icon_dirty.clear()
        self._fling_dirty.clear()
        self._project_path = project_path
        self._fling = find_fling_table(project_path)
        self._detail.set_fling_table(self._fling)

        if isinstance(items, list):
            for entry in items:
                const = entry.get("itemId") or entry.get("constant") or ""
                if const:
                    self._items[const] = dict(entry)
                    self._order.append(const)
        else:
            for const, entry in items.items():
                self._items[const] = dict(entry)
                self._order.append(const)

        # Build the Pocket / Item-Type dropdowns from the PROJECT'S OWN source
        # constants (parsed from include/**/*.h) — never a hardcoded vanilla
        # list, since the user's hack is not Kanto and may rename/add pockets
        # or reorder the item-type enum.
        from core.item_enums import (
            parse_hold_effects, parse_pockets, parse_item_types,
        )
        src_pockets = parse_pockets(project_path) if project_path else []
        src_types = parse_item_types(project_path) if project_path else []
        pocket_choices = [(n, n) for n, _v in src_pockets]
        type_choices = [(n, n) for n, _i in src_types]
        self._detail.set_enum_choices(pocket_choices, type_choices)
        self._detail.set_hold_effects(parse_hold_effects(project_path) if project_path else [])

        # Point the name field at this project's charmap. The limit is the
        # engine's name BUFFER in encoded bytes (ITEM_NAME_LENGTH, terminator
        # included) — NOT a character count, and NOT applied to the widget.
        # Counting characters is what silently shortened '{POKEBLOCK} CASE'
        # (16 characters, 10 bytes) to '{POKEBLOCK} C' on load.
        if project_path:
            self._detail.set_name_limit_for_project(project_path)

        # Pocket safety net: surface any pocket the DATA uses that the source
        # headers didn't define (stale or hand-authored), preserved verbatim so
        # a save never coerces an unknown constant to the default. (Item type
        # needs no equivalent — its combo is editable and preserves any value.)
        used_pockets = []
        for entry in self._items.values():
            p = entry.get("pocket")
            if p is not None and p not in used_pockets:
                used_pockets.append(p)
        self._detail.merge_pocket_values(used_pockets)

        # Resolve icons (simple map for list thumbnails)
        self._icons = _parse_item_icon_map(project_path) if project_path else {}
        self._item_aliases = _parse_item_aliases(project_path) if project_path else {}

        # Full icon data for the picker
        if project_path:
            (self._item_syms, icon_choices,
             sym_to_png, icon_to_default_pal) = _parse_item_icon_full(project_path)
            self._detail.set_icon_choices(
                icon_choices, sym_to_png, icon_to_default_pal,
                _parse_item_palettes(project_path),
            )
        else:
            self._item_syms = {}

        # Clear FIRST: the rebuild selects a row and fills the panel. Cleared
        # afterwards, that item was selected behind an empty panel, and the next
        # edit wrote the empty fields over it.
        self._detail.clear()
        self._rebuild_list()

    def collect_all(self) -> dict:
        """Flush current panel → return full {const: data}."""
        self._flush()
        return dict(self._items)

    # ── internal ──────────────────────────────────────────────────────────────

    def _pal_path_for(self, const: str) -> str:
        """The .pal file the icon table names for this item ("" = none)."""
        syms = self._item_syms.get(const)
        return self._detail._pal_files.get(syms[1], "") if syms else ""

    def _icon_for(self, const: str) -> QIcon:
        """Resolve the list-row thumbnail for an ITEM_*.

        Renders through the SpritePaletteBus so unsaved Graphics-tab
        palette edits show up on the list rows immediately. The cache
        is invalidated by ``_on_palette_changed`` when an item palette
        moves.
        """
        if const in self._icon_cache:
            return self._icon_cache[const]
        png = self._icons.get(const, "")
        if png and os.path.isfile(png):
            pm = _item_pixmap(png, self._pal_path_for(const))
            if pm is not None and not pm.isNull():
                pm = pm.scaled(
                    self._LIST_ICON, self._LIST_ICON,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                icon = QIcon(pm)
            else:
                icon = QIcon()
        else:
            icon = QIcon()
        self._icon_cache[const] = icon
        return icon

    def _rebuild_list(self, needle: str = ""):
        self._list.blockSignals(True)
        self._list.clear()
        needle_lc = needle.lower()
        for const in self._order:
            if const == "ITEM_NONE":
                continue
            data   = self._items[const]
            name   = data.get("english") or data.get("name") or const
            if needle_lc and needle_lc not in name.lower() and needle_lc not in const.lower():
                continue
            row = QListWidgetItem(self._icon_for(const), name)
            row.setData(Qt.ItemDataRole.UserRole, const)
            row.setToolTip(const)
            row.setSizeHint(QSize(0, _TwoLineDelegate._ROW_H))
            self._list.addItem(row)
        self._list.blockSignals(False)

        # Re-select current if still visible
        if self._current:
            for i in range(self._list.count()):
                if self._list.item(i).data(Qt.ItemDataRole.UserRole) == self._current:
                    self._list.setCurrentRow(i)
                    return
        if self._list.count():
            self._list.setCurrentRow(0)

    def _filter(self, text: str):
        self._flush()
        self._rebuild_list(text)

    def _on_selected(self, current: QListWidgetItem | None, _prev):
        if current is None:
            self._rename_btn.setEnabled(False)
            return
        self._flush()
        const = current.data(Qt.ItemDataRole.UserRole)
        self._current = const
        data = self._items.get(const, {})
        icon_sym = self._item_syms.get(const, (None, None))[0]
        self._detail.load_item(
            const, data,
            icon_path=self._icons.get(const),
            icon_sym=icon_sym,
            pal_path=self._pal_path_for(const),
        )
        if self._fling is not None:
            key = self._fling_key(const)
            self._detail.load_fling(
                self._fling_dirty.get(key, self._fling.powers.get(key, 0)),
                self._fling.locked.get(key))
        self._rename_btn.setEnabled(bool(const))

    def _on_changed(self):
        # Sync list item text with edited name
        if self._current:
            self._flush()
            name = self._items[self._current].get("english") or self._current
            for i in range(self._list.count()):
                itm = self._list.item(i)
                if itm and itm.data(Qt.ItemDataRole.UserRole) == self._current:
                    itm.setText(name)
                    break
        self.item_modified.emit()

    def _on_import_icon(self):
        """Replace the current item's icon with a user-picked PNG.

        Indexed ≤16-colour PNGs are used directly; any other PNG opens
        the manual palette picker (same auto-route as the Trainer and
        Pokémon graphics tabs).  Writes the icon's `.png` SOURCE and the
        icon palette's `.pal` SOURCE, then clears the stale compressed
        build artefacts (`.4bpp` / `.4bpp.lz` / `.gbapal` / `.gbapal.lz`)
        so the next Make regenerates them.
        """
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        from PyQt6.QtGui import QImage
        from core.gba_image_utils import clamp_to_gba

        const = self._current
        if not const or not self._project_path:
            QMessageBox.information(
                self, "No Item Selected",
                "Select an item first, then import an icon.",
            )
            return

        syms = self._item_syms.get(const)
        if not syms:
            QMessageBox.warning(
                self, "No Icon Entry",
                f"{const} has no entry in item_icon_table.h — there's no\n"
                "icon file to replace.",
            )
            return
        icon_sym, pal_sym = syms

        icon_png, pal_pal = resolve_item_icon_files(
            self._project_path, icon_sym, pal_sym,
        )
        if not icon_png:
            QMessageBox.warning(
                self, "Couldn't Resolve Icon",
                f"Couldn't resolve the on-disk PNG for {icon_sym} from\n"
                "src/data/graphics/items.h.",
            )
            return

        start = (os.path.dirname(icon_png) if os.path.isfile(icon_png)
                 else self._project_path)
        path, _ = QFileDialog.getOpenFileName(
            self, "Select PNG for Item Icon", start, "PNG Images (*.png)",
        )
        if not path:
            return

        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(
                self, "Import Failed", f"Could not load image:\n{path}",
            )
            return

        # Auto-route: a project-format indexed PNG (≤16 colours) is used
        # directly; anything else goes through the manual palette picker.
        colors: list = []
        ct = (img.colorTable()
              if img.format() == QImage.Format.Format_Indexed8 else [])
        if (img.format() == QImage.Format.Format_Indexed8
                and ct and len(set(ct)) <= 16):
            for entry in ct[:16]:
                colors.append(clamp_to_gba(
                    (entry >> 16) & 0xFF, (entry >> 8) & 0xFF, entry & 0xFF))
            while len(colors) < 16:
                colors.append((0, 0, 0))
            remapped = img
        else:
            from ui.dialogs.manual_palette_pick_dialog import (
                import_image_manually_from_path,
            )
            result = import_image_manually_from_path(
                path, target_colors=16, parent=self,
            )
            if result is None:
                return  # user cancelled the picker
            colors, remapped = result
            colors = list(colors)

        # Soft size check — item icons are 24×24.
        if (remapped.width(), remapped.height()) != (24, 24):
            ans = QMessageBox.question(
                self, "Unusual Icon Size",
                f"Item icons are normally 24×24 pixels — this image is "
                f"{remapped.width()}×{remapped.height()}.\n\n"
                "Import anyway?  The build may fail or the icon may render "
                "wrong if it isn't 24×24.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        # Shared-icon warning — the icon symbol may be referenced by
        # several items; replacing the PNG changes the icon for ALL of them.
        # One entry per icon-table ROW: an alias and its slot name are the same
        # item. Show the readable name (ITEM_ZORA_TUNIC, not ITEM_0EB).
        by_row: dict[str, str] = {}
        for c, (i, _p) in self._item_syms.items():
            if i == icon_sym:
                row = self._icon_key(c)
                if row not in by_row or c != row:
                    by_row[row] = c
        sharers = list(by_row.values())
        if len(sharers) > 1:
            preview = ", ".join(sorted(sharers)[:8])
            if len(sharers) > 8:
                preview += " …"
            ans = QMessageBox.question(
                self, "Shared Icon",
                f"{len(sharers)} items share the icon '{icon_sym}':\n"
                f"{preview}\n\n"
                "Replacing the PNG changes the icon for ALL of them.\n"
                "Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        # Write the icon PNG SOURCE.
        from ui.dialogs.manual_palette_pick_dialog import save_remapped_image
        from ui.palette_utils import write_jasc_pal
        if not save_remapped_image(remapped, colors, icon_png):
            QMessageBox.warning(
                self, "Save Failed",
                f"Couldn't write the icon PNG:\n{icon_png}",
            )
            return

        # Write the icon palette .pal SOURCE so the colours match.
        pal_written = bool(pal_pal) and write_jasc_pal(pal_pal, colors)

        # Clear stale compressed build artefacts so the next Make
        # regenerates them from the freshly-written sources.  Relying on
        # mtime alone is fragile (see the sample-corruption bug), so the
        # artefacts are deleted outright.
        stale = [
            re.sub(r"\.png$", ".4bpp", icon_png),
            re.sub(r"\.png$", ".4bpp.lz", icon_png),
        ]
        if pal_written:
            stale += [
                re.sub(r"\.pal$", ".gbapal", pal_pal),
                re.sub(r"\.pal$", ".gbapal.lz", pal_pal),
            ]
        for f in stale:
            try:
                if os.path.isfile(f):
                    os.remove(f)
            except OSError:
                pass

        # Refresh.  Push the new palette to the bus FIRST — otherwise
        # set_icon's `ensure_item_palette_from_png` would return a stale
        # cached palette and the header would render the old colours.
        try:
            own = not pal_pal or _stem(pal_pal) == _stem(icon_png)
            _get_palette_bus().set_item_palette(
                icon_png if own else _stem(pal_pal), colors)
        except Exception:
            pass
        self._detail.set_icon(icon_png, pal_pal)

        msg = (
            f"Icon imported for {const}.\n\n"
            f"Wrote: {os.path.relpath(icon_png, self._project_path)}\n"
        )
        if pal_written:
            msg += f"Wrote: {os.path.relpath(pal_pal, self._project_path)}\n"
        else:
            msg += (
                "\nNote: the icon's palette source couldn't be resolved, "
                "so the image was remapped to the existing palette's "
                "colours instead of writing a new one.\n"
            )
        msg += "\nRun Make to rebuild the compressed icon data."
        QMessageBox.information(self, "Icon Imported", msg)

    # ── name access for the Rename dialog ─────────────────────────────────────

    def item_name(self, const: str) -> str:
        """The item's current in-game name, including anything typed into the
        Name box but not yet committed."""
        self._flush()
        data = self._items.get(const) or {}
        return data.get("english") or data.get("name") or ""

    def item_name_limit(self):
        """``(measure, usable)`` for item names in the loaded project.

        *measure* maps text to its encoded byte count, or ``None`` when this
        project's charmap cannot measure it; *usable* is how many bytes a name
        may occupy. The same pair the Name box's own counter uses, so the
        Rename dialog and the editor can never disagree about what fits."""
        return self._detail._encoded_name_len, self._detail._usable_name_bytes()

    def set_item_name(self, const: str, name: str) -> bool:
        """Set the SELECTED item's name exactly as if it had been typed into
        the Name box, so the same limit check and the same edited/dirty path
        apply. Returns False — changing nothing — if *const* is not the
        selected item or the name is measurably too long for the engine."""
        if const != self._current or const not in self._items:
            return False
        if not self._detail._name_is_acceptable(name):
            return False
        self._detail.f_name.setText(name)
        self._flush()
        return self._items[const].get("english") == name

    def _icon_key(self, const: str) -> str:
        """The item_icon_table.h row a constant uses: its slot name if it is
        an items.h alias (ITEM_ZORA_TUNIC -> ITEM_0EB), else itself."""
        return self._item_aliases.get(const, const)

    def _names_for_row(self, row: str) -> set[str]:
        """Every constant that resolves to icon-table row *row*."""
        return {row} | {a for a, t in self._item_aliases.items() if t == row}

    def _flush(self):
        if self._current and self._current in self._items and self._detail._dirty:
            self._items[self._current] = self._detail.collect(
                self._items[self._current]
            )
            if self._fling is not None and self._detail._fling_touched:
                key = self._fling_key(self._current)
                power = self._detail.f_fling.value()
                if power == self._fling.powers.get(key, 0):
                    self._fling_dirty.pop(key, None)
                else:
                    self._fling_dirty[key] = power
            # Track icon changes for writing back to item_icon_table.h
            new_sym = self._detail.get_selected_icon_sym()
            if new_sym:
                orig = self._item_syms.get(self._current, (None, None))
                if new_sym != orig[0]:
                    pal = self._detail.get_default_palette(new_sym)
                    self._icon_dirty[self._current] = (new_sym, pal)
                    # Update internal tracking under EVERY name of this row
                    # (an alias and its slot name), or they disagree.
                    png = getattr(self._detail, "_sym_to_png", {}).get(new_sym, "")
                    for name in self._names_for_row(self._icon_key(self._current)) | {self._current}:
                        self._item_syms[name] = (new_sym, pal)
                        # Refresh the icon in the list sidebar
                        if png:
                            self._icons[name] = png
                            self._icon_cache.pop(name, None)

    def _fling_key(self, const: str) -> str:
        """The name the project's Fling table uses for this item (a slot can
        go by two names), or the item's own when it has no entry yet."""
        for name in [const, *sorted(self._names_for_row(self._icon_key(const)))]:
            if name in self._fling.powers or name in self._fling.locked:
                return name
        return const

    def save_fling_changes(self) -> None:
        """Write pending Fling powers. Raises if they cannot be written; they
        then stay pending."""
        self._flush()
        if self._fling is not None and self._fling_dirty:
            self._fling.save(self._fling_dirty)
            self._fling_dirty.clear()

    def save_icon_changes(self) -> bool:
        """Write any pending icon changes to item_icon_table.h.
        Returns True if all writes succeeded."""
        if not self._icon_dirty or not self._project_path:
            return True
        self._flush()
        ok = True
        for item_const, (icon_sym, pal_sym) in self._icon_dirty.items():
            if not write_item_icon_entry(
                self._project_path, item_const, icon_sym, pal_sym
            ):
                ok = False
        if ok:
            self._icon_dirty.clear()
        return ok

    def has_icon_changes(self) -> bool:
        """Return True if there are pending icon changes."""
        return bool(self._icon_dirty)
