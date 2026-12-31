"""Windows and panels for adding battle-animation art to the open project.

``core/battle_anim_assets.py`` decides what may be added and writes it; this
file only asks, shows what would change, and passes the answer on. Nothing is
written until "Add" is pressed.
"""

from __future__ import annotations

import logging
import os
import tempfile
from typing import Callable, Dict, List, Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPixmap
from PyQt6.QtWidgets import (
    QComboBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from core import battle_anim_assets as assets
from core.battle_anim_assets import AssetError, Picture, Plan, TooManyColors
from core.battle_anim_templates import Catalog, DUMMY_AFFINE, DUMMY_ANIMS

_log = logging.getLogger("BattleAnims")

_NAME_MAX = 40
_COMMANDS_MAX = 64
_GREY = "color: #aaa; font-size: 11px;"


def _combo(items, editable: bool = False) -> QComboBox:
    c = QComboBox()
    c.addItems(list(items))
    c.wheelEvent = lambda e: e.ignore()      # never changes while scrolling past
    if editable:
        c.setEditable(True)
        c.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        comp = QCompleter(c.model(), c)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        c.setCompleter(comp)
    c.setMinimumContentsLength(24)
    c.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    return c


class _FileRow(QWidget):
    """A file name with a Browse button."""
    picked = pyqtSignal(str)

    def __init__(self, title: str, filt: str, start: str):
        super().__init__()
        self._title, self._filter, self._start = title, filt, start
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._lbl = QLabel("No file chosen")
        self._lbl.setStyleSheet(_GREY)
        lay.addWidget(self._lbl, 1)
        btn = QPushButton("Browse…")
        btn.clicked.connect(self._browse)
        lay.addWidget(btn)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self._title, self._start, self._filter)
        if path:
            self._start = os.path.dirname(path)
            self.picked.emit(path)

    def show_name(self, path: str):
        self._lbl.setText(os.path.basename(path) or "No file chosen")
        self._lbl.setToolTip(path)


class _AddDialog(QDialog):
    """Name, choices, and a live list of what "Add" will write."""

    def __init__(self, title: str, root: str, name_hint: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(620)
        self.root = root
        self.plan: Optional[Plan] = None
        outer = QVBoxLayout(self)
        self.form = QFormLayout()
        outer.addLayout(self.form)
        name_row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setMaxLength(_NAME_MAX)
        self.name.setPlaceholderText(name_hint)
        self._name_count = QLabel("0/%d" % _NAME_MAX)
        self._name_count.setStyleSheet("color: #888888; font-size: 10px;")
        name_row.addWidget(self.name, 1)
        name_row.addWidget(self._name_count)
        self.form.addRow("Name:", name_row)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #111; padding: 4px;")
        self.preview.setVisible(False)
        outer.addWidget(self.preview)
        outer.addWidget(QLabel("What will be added:"))
        self.what = QPlainTextEdit()
        self.what.setReadOnly(True)
        self.what.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("Consolas")
        font.setPointSize(8)
        self.what.setFont(font)
        self.what.setMinimumHeight(150)
        outer.addWidget(self.what, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_btn = self.buttons.addButton(
            "Add", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self._add)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)
        self.name.textChanged.connect(self._name_changed)

    def _name_changed(self, text: str):
        self._name_count.setText("%d/%d" % (len(text), _NAME_MAX))
        self.refresh()

    def make_plan(self) -> Plan:
        raise NotImplementedError

    def show_preview(self, plan: Optional[Plan]):
        pass

    def refresh(self, *_):
        self.plan = None
        if not self.name.text().strip():
            self.what.setPlainText("Type a name.")
        else:
            try:
                self.plan = self.make_plan()
                self.what.setPlainText(self.plan.describe())
            except AssetError as exc:
                self.what.setPlainText(str(exc))
            except Exception as exc:
                _log.exception("planning new battle animation art")
                self.what.setPlainText("This could not be prepared: %s" % exc)
        self.add_btn.setEnabled(self.plan is not None)
        self.show_preview(self.plan)

    def _add(self):
        if self.plan is None:
            return
        try:
            self.plan.apply()
        except (AssetError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            self.refresh()
            return
        self.accept()

    # shared by the two picture dialogs
    def _open_picture(self, path: str) -> Optional[Picture]:
        try:
            return assets.load_picture(path)
        except TooManyColors:
            from ui.dialogs.manual_palette_pick_dialog import (
                import_image_manually_from_path)
            got = import_image_manually_from_path(path, target_colors=16, parent=self)
            return assets.picture_from_qimage(got[1], got[0]) if got else None
        except AssetError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return None

    def _open_palette(self, path: str) -> Optional[list]:
        try:
            return assets.read_palette_file(path)
        except AssetError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return None


_NEW, _SHARED = 0, 1


class AddSpriteDialog(_AddDialog):
    def __init__(self, root: str, tags: List[str], current: str = "", parent=None):
        super().__init__("Add Sprite", root, "for example: FAST BALL", parent)
        folder = os.path.join(root, *assets.SPRITE_DIR.split("/"))
        self._picture: Optional[Picture] = None
        self._palette = None
        self.pic_mode = _combo(["A new picture", "The same picture as…"])
        self.pic_file = _FileRow("Choose the sprite sheet", "PNG Images (*.png)", folder)
        self.pic_tag = _combo(tags)
        self.frame = _combo(["As wide as the picture"]
                            + ["%d x %d" % s for s in assets.FRAME_SIZES])
        self.frame.setToolTip(
            "Only matters for a sheet with frames side by side: they are put\n"
            "in one column, which is how the game reads them.")
        self.pal_mode = _combo(["The picture's own", "From a .pal file",
                                "The same palette as…"])
        self.pal_file = _FileRow("Choose the palette", "JASC palettes (*.pal)", folder)
        self.pal_tag = _combo(tags)
        for c in (self.pic_tag, self.pal_tag):
            c.setCurrentText(current)
        self.form.addRow("Picture:", self.pic_mode)
        self.form.addRow("", self.pic_file)
        self.form.addRow("", self.pic_tag)
        self.form.addRow("One frame is:", self.frame)
        self.form.addRow("Palette:", self.pal_mode)
        self.form.addRow("", self.pal_file)
        self.form.addRow("", self.pal_tag)
        self.pic_file.picked.connect(self._pick_picture)
        self.pal_file.picked.connect(self._pick_palette)
        for c in (self.pic_mode, self.pic_tag, self.frame, self.pal_mode, self.pal_tag):
            c.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def _pick_picture(self, path):
        pic = self._open_picture(path)
        if pic is not None:
            self._picture = pic
            self.pic_file.show_name(path)
            if not self.name.text().strip():
                self.name.setText(os.path.splitext(os.path.basename(path))[0][:_NAME_MAX])
            self.refresh()

    def _pick_palette(self, path):
        pal = self._open_palette(path)
        if pal is not None:
            self._palette = pal
            self.pal_file.show_name(path)
            self.refresh()

    def refresh(self, *_):
        new = self.pic_mode.currentIndex() == _NEW
        mode = self.pal_mode.currentIndex()
        self.form.setRowVisible(self.pic_file, new)
        self.form.setRowVisible(self.pic_tag, not new)
        self.form.setRowVisible(self.frame, new)
        self.form.setRowVisible(self.pal_file, mode == 1)
        self.form.setRowVisible(self.pal_tag, mode == 2)
        super().refresh()

    def make_plan(self) -> Plan:
        new = self.pic_mode.currentIndex() == _NEW
        mode = self.pal_mode.currentIndex()
        if new and self._picture is None:
            raise AssetError("Choose the picture.")
        if mode == 1 and self._palette is None:
            raise AssetError("Choose the palette file.")
        if not new and mode == 0:
            raise AssetError("A sprite that shares a picture needs a palette of its "
                             "own, or it would be the same sprite.")
        i = self.frame.currentIndex()
        frame = None
        if new and i:
            frame = assets.FRAME_SIZES[i - 1]
        return assets.plan_add_sprite(
            self.root, self.name.text(), self._picture if new else None, frame=frame,
            picture_of="" if new else self.pic_tag.currentText(),
            palette=self._palette if mode == 1 else None,
            palette_of=self.pal_tag.currentText() if mode == 2 else "")

    def show_preview(self, plan):
        data = next((d for r, d in plan.files.items() if r.endswith(".png")), None) \
            if plan else None
        pix = QPixmap()
        if data:
            pix.loadFromData(data, "PNG")
        self.preview.setVisible(not pix.isNull())
        if not pix.isNull():
            k = 2 if pix.height() <= 96 else 1
            pix = pix.scaled(pix.width() * k, min(pix.height() * k, 256),
                             Qt.AspectRatioMode.KeepAspectRatio)
            self.preview.setPixmap(pix)


class AddBackgroundDialog(_AddDialog):
    def __init__(self, root: str, ids: List[str], current: str = "", parent=None):
        super().__init__("Add Background", root, "for example: RED SKY", parent)
        folder = os.path.join(root, *assets.BG_DIR.split("/"))
        self._picture: Optional[Picture] = None
        self._palette = None
        self._tilemap: Optional[bytes] = None
        self.pic_mode = _combo(["A whole screen (256 wide)", "A tile sheet",
                                "The same picture as…"])
        self.pic_file = _FileRow("Choose the picture", "PNG Images (*.png)", folder)
        self.pic_bg = _combo(ids)
        self.map_mode = _combo(["From a .bin tilemap file", "The same layout as…"])
        self.map_file = _FileRow("Choose the tilemap", "Tilemaps (*.bin)", folder)
        self.map_bg = _combo(ids)
        self.pal_mode = _combo(["The picture's own", "From a .pal file",
                                "The same palette as…"])
        self.pal_file = _FileRow("Choose the palette", "JASC palettes (*.pal)", folder)
        self.pal_bg = _combo(ids)
        for c in (self.pic_bg, self.map_bg, self.pal_bg):
            c.setCurrentText(current)
        for label, w in (("Picture:", self.pic_mode), ("", self.pic_file),
                         ("", self.pic_bg), ("Layout:", self.map_mode),
                         ("", self.map_file), ("", self.map_bg),
                         ("Palette:", self.pal_mode), ("", self.pal_file),
                         ("", self.pal_bg)):
            self.form.addRow(label, w)
        self.pic_file.picked.connect(self._pick_picture)
        self.map_file.picked.connect(self._pick_map)
        self.pal_file.picked.connect(self._pick_palette)
        for c in (self.pic_mode, self.pic_bg, self.map_mode, self.map_bg,
                  self.pal_mode, self.pal_bg):
            c.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def _pick_picture(self, path):
        pic = self._open_picture(path)
        if pic is not None:
            self._picture = pic
            self.pic_file.show_name(path)
            if not self.name.text().strip():
                self.name.setText(os.path.splitext(os.path.basename(path))[0][:_NAME_MAX])
            self.refresh()

    def _pick_palette(self, path):
        pal = self._open_palette(path)
        if pal is not None:
            self._palette = pal
            self.pal_file.show_name(path)
            self.refresh()

    def _pick_map(self, path):
        try:
            with open(path, "rb") as f:
                self._tilemap = f.read()
        except OSError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.map_file.show_name(path)
        self.refresh()

    def refresh(self, *_):
        pic, tmap, pal = (c.currentIndex() for c in (
            self.pic_mode, self.map_mode, self.pal_mode))
        self.form.setRowVisible(self.pic_file, pic != 2)
        self.form.setRowVisible(self.pic_bg, pic == 2)
        self.form.setRowVisible(self.map_mode, pic != 0)
        self.form.setRowVisible(self.map_file, pic != 0 and tmap == 0)
        self.form.setRowVisible(self.map_bg, pic != 0 and tmap == 1)
        self.form.setRowVisible(self.pal_file, pal == 1)
        self.form.setRowVisible(self.pal_bg, pal == 2)
        super().refresh()

    def make_plan(self) -> Plan:
        pic, tmap, pal = (c.currentIndex() for c in (
            self.pic_mode, self.map_mode, self.pal_mode))
        if pic != 2 and self._picture is None:
            raise AssetError("Choose the picture.")
        if pic != 0 and tmap == 0 and self._tilemap is None:
            raise AssetError("Choose the tilemap file.")
        if pal == 1 and self._palette is None:
            raise AssetError("Choose the palette file.")
        return assets.plan_add_background(
            self.root, self.name.text(), self._picture if pic != 2 else None,
            picture_of=self.pic_bg.currentText() if pic == 2 else "",
            tilemap=self._tilemap if pic and tmap == 0 else None,
            tilemap_of=self.map_bg.currentText() if pic and tmap == 1 else "",
            palette=self._palette if pal == 1 else None,
            palette_of=self.pal_bg.currentText() if pal == 2 else "")

    def show_preview(self, plan):
        pix = background_pixmap(self.root, plan) if plan else None
        self.preview.setVisible(pix is not None)
        if pix is not None:
            self.preview.setPixmap(pix)


def background_pixmap(root: str, plan: Plan) -> Optional[QPixmap]:
    """What a planned background will look like, before anything is written."""
    from core.battle_anim_bg import _gfx_var_files, assemble_bg
    have = _gfx_var_files(root)
    with tempfile.TemporaryDirectory() as tmp:
        for rel, data in plan.files.items():
            with open(os.path.join(tmp, os.path.basename(rel)), "wb") as f:
                f.write(data)
        base = os.path.join(tmp, plan.name[len("BG_"):].lower())
        paths = [have.get(sym) or base + ext for sym, ext in zip(
            plan.symbols, (".4bpp", ".gbapal", ".bin"))]
        pix = assemble_bg(*paths)
    return _screen_part(pix)


def _screen_part(pix: Optional[QPixmap]) -> Optional[QPixmap]:
    """The part of a background a battle shows."""
    return pix.copy(0, 0, 240, 112).scaled(480, 224) if pix is not None else None


_SAME, _STILL, _OTHER, _TYPED = range(4)


class AddTemplateDialog(_AddDialog):
    def __init__(self, root: str, tags: List[str], base: str = "", parent=None):
        super().__init__("Add Sprite Template", root,
                         "for example: gFastBallSpriteTemplate", parent)
        self._cat = Catalog(root)
        names = sorted(n for n, t in self._cat.templates.items() if not t.static)
        self._oams = assets.object_types(root)
        self.base = _combo(names, editable=True)
        self.tile = _combo(tags, editable=True)
        self.pal = _combo(tags, editable=True)
        self.oam = _combo(self._oams)
        self.frames = _combo(["Same as the template above", "One still picture",
                              "Same as another template…", "Typed here"])
        self.frames_of = _combo(names, editable=True)
        self.frames_text = self._commands(
            "frame TILE DURATION [hflip] [vflip]\njump COMMAND   (or: loop COUNT, end)")
        self.scaling = _combo(["Same as the template above", "None",
                               "Same as another template…", "Typed here"])
        self.scaling_of = _combo(names, editable=True)
        self.scaling_text = self._commands(
            "frame XSCALE YSCALE ROTATION DURATION\njump COMMAND   (or: loop COUNT, end)")
        for label, w in (("Moves like:", self.base), ("Picture:", self.tile),
                         ("Palette:", self.pal), ("Object type:", self.oam),
                         ("Frames:", self.frames), ("", self.frames_of),
                         ("", self.frames_text), ("Scaling and turning:", self.scaling),
                         ("", self.scaling_of), ("", self.scaling_text)):
            self.form.addRow(label, w)
        if base in names:
            self.base.setCurrentText(base)
        self._take_base()
        self.base.currentTextChanged.connect(self._take_base)
        for c in (self.tile, self.pal, self.oam, self.frames, self.frames_of,
                  self.scaling, self.scaling_of):
            c.currentTextChanged.connect(self.refresh)
        for t in (self.frames_text, self.scaling_text):
            t.textChanged.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _commands(hint: str) -> QPlainTextEdit:
        t = QPlainTextEdit()
        t.setPlaceholderText(hint)
        t.setToolTip("Leave a blank line between lists. A move picks one by its\n"
                     "place, counted from 0.")
        t.setMaximumHeight(90)
        return t

    def _take_base(self, *_):
        """Start from what the chosen template uses."""
        t = self._cat.templates.get(self.base.currentText())
        if t is None:
            self.refresh()
            return
        for combo, value in ((self.tile, t.tile_tag), (self.pal, t.palette_tag)):
            combo.setCurrentText(value)
        i = self.oam.findText(t.symbol("oam"))
        if i < 0 and t.symbol("oam"):        # an object type private to its file
            self.oam.addItem(t.symbol("oam"))
            i = self.oam.count() - 1
        self.oam.setCurrentIndex(i)
        for edit, key, dummy, affine in (
                (self.frames_text, "anims", DUMMY_ANIMS, False),
                (self.scaling_text, "affineAnims", DUMMY_AFFINE, True)):
            seqs = None if t.symbol(key) == dummy else \
                self._cat.sequences(t.symbol(key), t.file)
            edit.setPlainText(assets.format_sequences(seqs, affine) if seqs else "")
        self.refresh()

    def refresh(self, *_):
        for mode, other, text in ((self.frames, self.frames_of, self.frames_text),
                                  (self.scaling, self.scaling_of, self.scaling_text)):
            self.form.setRowVisible(other, mode.currentIndex() == _OTHER)
            self.form.setRowVisible(text, mode.currentIndex() == _TYPED)
        super().refresh()

    def _typed(self, edit: QPlainTextEdit, affine: bool):
        if edit.document().blockCount() > _COMMANDS_MAX:
            raise AssetError("At most %d lines." % _COMMANDS_MAX)
        return assets.parse_sequences(edit.toPlainText(), affine)

    def make_plan(self) -> Plan:
        base = self._cat.templates.get(self.base.currentText())
        oam = self.oam.currentText()
        f, s = self.frames.currentIndex(), self.scaling.currentIndex()
        return assets.plan_add_template(
            self.root, self.name.text().strip(), self.base.currentText(),
            tile_tag=self.tile.currentText(), palette_tag=self.pal.currentText(),
            oam="" if base and oam == base.symbol("oam") else oam,
            still=f == _STILL,
            frames_of=self.frames_of.currentText() if f == _OTHER else "",
            frames=self._typed(self.frames_text, False) if f == _TYPED else None,
            no_scaling=s == _STILL,
            scaling_of=self.scaling_of.currentText() if s == _OTHER else "",
            scaling=self._typed(self.scaling_text, True) if s == _TYPED else None)


class _ListPanel(QWidget):
    """A searchable list with details beside it and an Add button."""
    add_requested = pyqtSignal(str)            # the selected name

    def __init__(self, add_text: str, add_tip: str):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        split = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(split)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setMaxLength(60)
        self.search.setPlaceholderText("Search…")
        self.search.textChanged.connect(self._filter)
        lv.addWidget(self.search)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(
            lambda it, _old: self.show_item(it.text() if it else ""))
        lv.addWidget(self.list, 1)
        btn = QPushButton(add_text)
        btn.setToolTip(add_tip)
        btn.clicked.connect(lambda: self.add_requested.emit(self.current()))
        self.add_button = btn
        lv.addWidget(btn)
        split.addWidget(left)
        right = QWidget()
        self.detail = QVBoxLayout(right)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setStyleSheet("background: #111; padding: 6px;")
        self.picture.setMinimumHeight(236)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info.setStyleSheet(_GREY)
        self.detail.addWidget(self.picture)
        self.detail.addWidget(self.info)
        self.detail.addStretch(1)
        split.addWidget(right)
        split.setSizes([320, 700])

    def current(self) -> str:
        it = self.list.currentItem()
        return it.text() if it else ""

    def set_names(self, names: List[str], select: str = ""):
        self.list.clear()
        self.picture.clear()
        self.info.clear()
        for n in names:
            self.list.addItem(QListWidgetItem(n))
        self.add_button.setEnabled(bool(names))
        self._filter(self.search.text())
        for it in self.list.findItems(select, Qt.MatchFlag.MatchExactly) if select else []:
            it.setHidden(False)
            self.list.setCurrentItem(it)
            self.list.scrollToItem(it)

    def _filter(self, text: str):
        needle = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(needle not in it.text().lower())

    def show_item(self, name: str):
        raise NotImplementedError


class BackgroundsPanel(_ListPanel):
    """The full-screen pictures moves put behind the battlers."""

    def __init__(self, pixmap_of: Callable[[str], Optional[QPixmap]]):
        super().__init__("Add Background…",
                         "Add a full-screen picture that a move can fade to.")
        self._pixmap_of = pixmap_of
        self._table: Dict[str, tuple] = {}

    def load(self, root: str, select: str = ""):
        self._table = assets.parse_backgrounds(root)
        self.set_names(list(self._table), select)

    def show_item(self, name):
        if name not in self._table:
            return
        pix = _screen_part(self._pixmap_of(name))
        if pix is None:
            self.picture.setText("No picture found")
        else:
            self.picture.setPixmap(pix)
        shared = [n for n, c in self._table.items() if n != name
                  and set(c) & set(self._table[name])]
        self.info.setText(
            "Picture: %s\nPalette: %s\nLayout: %s\n\nIn a move's timeline: "
            "fadetobg %s%s" % (*self._table[name], name,
                               "\nShares parts with: " + ", ".join(shared)
                               if shared else ""))


class TemplatesPanel(_ListPanel):
    """What ``createsprite`` can spawn."""

    def __init__(self, pixmap_of: Callable[[str, str], Optional[QPixmap]]):
        super().__init__(
            "Add Template…",
            "Add a sprite template that moves like the selected one, with a\n"
            "picture, palette, size or frames of your choice.")
        self._pixmap_of = pixmap_of
        self._cat: Optional[Catalog] = None

    def load(self, root: str, select: str = ""):
        self._cat = Catalog(root)
        self.set_names(sorted(n for n, t in self._cat.templates.items()
                              if not t.static), select)

    def show_item(self, name):
        t = self._cat.templates.get(name) if self._cat else None
        if t is None:
            return
        pix = self._pixmap_of(t.tile_tag, t.palette_tag)
        if pix is None:
            self.picture.setText("No picture found")
        else:
            k = 2 if pix.height() <= 110 else 1
            self.picture.setPixmap(pix.scaled(pix.width() * k, pix.height() * k))
        self.info.setText(
            "Picture: %s\nPalette: %s\nObject type: %s\nFrames: %s\n"
            "Scaling and turning: %s\nMovement: %s\nFile: %s" % (
                t.tile_tag, t.palette_tag, t.symbol("oam"),
                "one still picture" if t.symbol("anims") == DUMMY_ANIMS
                else t.symbol("anims"),
                "none" if t.symbol("affineAnims") == DUMMY_AFFINE
                else t.symbol("affineAnims"), t.symbol("callback"), t.file))
