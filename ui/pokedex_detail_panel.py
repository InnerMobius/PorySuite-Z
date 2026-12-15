"""
ui/pokedex_detail_panel.py
Pokédex entry detail panel — shows all fields from pokedex.json
for the currently selected national dex entry.
"""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QDoubleSpinBox, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)


# ── height/weight unit conversions (mirror pokefirered's pokedex display) ─────
def _dm_to_ftin(dm: int) -> tuple[int, int]:
    """Decimeters -> (feet, inches), matching DexScreen_PrintMonHeight."""
    tenths = 10000 * int(dm) // 254          # tenths of an inch
    if tenths % 10 >= 5:
        tenths += 10                         # round to the nearest inch
    feet = tenths // 120
    inches = (tenths - feet * 120) // 10
    return feet, inches


def _ftin_to_dm(feet: int, inches: int) -> int:
    """(feet, inches) -> decimeters (1 in = 0.254 dm)."""
    return round((int(feet) * 12 + int(inches)) * 254 / 1000)


def _hg_to_lbs(hg: int) -> float:
    """Hectograms -> lbs rounded to 0.1, matching DexScreen_PrintMonWeight."""
    hundredths = int(hg) * 100000 // 4536      # game's integer hundredths-of-lb
    return round(hundredths / 10) / 10         # -> nearest 0.1 lb


def _lbs_to_hg(lbs: float) -> int:
    """lbs -> hectograms (1 lb = 4.536 hg)."""
    return round(float(lbs) * 4536 / 1000)


# ── size comparison ──────────────────────────────────────────────────────────
# The four per-entry values (pokemonScale, pokemonOffset, trainerScale,
# trainerOffset) are edited exactly as stored. `core.pokedex_size` draws them the
# way the game does — in the project's own frame, with the project's own player
# pics — and offers Auto-fit, which only ever runs when the user clicks it.
# Background: docs/POKEDEX_SIZE_FACTS.md (private).

from ui.dex_description_edit import DexDescriptionEdit
from core.sprite_render import load_sprite_pixmap
from core.sprite_palette_bus import (
    get_bus as _get_palette_bus, CAT_POKEMON, CAT_TRAINER_PIC,
)
from core import pokedex_size as _size

_SIZE_KEYS = ("pokemonScale", "pokemonOffset", "trainerScale", "trainerOffset")
_SIZE_LABELS = {"pokemonScale": "Pokémon Scale", "pokemonOffset": "Pokémon Offset",
                "trainerScale": "Trainer Scale", "trainerOffset": "Trainer Offset"}

# ── shared card style (same palette as items / species panels) ───────────────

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
QLineEdit, QSpinBox, QPlainTextEdit {
    background-color: #1e1e1e;
    border: 1px solid #3a3a3a;
    border-radius: 4px;
    padding: 4px 7px;
    color: #e0e0e0;
    font-size: 12px;
    selection-background-color: #1565c0;
}
QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border: 1px solid #1976d2;
}
QSpinBox::up-button, QSpinBox::down-button {
    background-color: #333333; border: none; width: 16px;
}
"""

_COUNTER_SS = "color: #555555; font-size: 10px; font-family: 'Courier New';"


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


def _lbl(text: str) -> QLabel:
    l = QLabel(text)
    l.setStyleSheet("color: #777777; font-size: 11px;")
    return l


class _SizePreview(QWidget):
    """Pixel-for-pixel re-creation of the Pokédex size page.

    Draws the strip of the game screen that holds the comparison, the way the
    hardware does (see `core.pokedex_size`): the page background, the player
    then the monster as 64x64 normal-affine sprites (the monster was created
    first, so it is in front), and the frame line from background layer 0 on
    top of both, since that layer outranks the sprites. Nothing is clipped to
    the frame, because the game clips nothing to it either; art that reaches
    past the line shows past it here too.

    By default both sprites are silhouettes in the page's silhouette palette,
    which is what the game shows. "Colours" paints them through their real
    palettes instead (RAM-first through the palette bus — finding F8), which
    is easier to recognise but is not what the game draws.
    """

    _ZOOM = 2
    _X0, _Y0, _X1, _Y1 = 0, 48, 112, 160      # screen area shown (end exclusive)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize((self._X1 - self._X0) * self._ZOOM,
                          (self._Y1 - self._Y0) * self._ZOOM)
        self._page = _size.SizePage()
        self._mon_path: str | None = None
        self._mon_pal = None
        self._trainer_path: str | None = None
        self._trainer_pal = None
        self._silhouette = True
        self._mon_grid = None
        self._trainer_grid = None
        self._values = (256, 0, 256, 0)
        self._image: QImage | None = None

    # ── public API ────────────────────────────────────────────────────────────

    def set_page(self, page: "_size.SizePage") -> None:
        self._page = page
        self._reload()

    def set_silhouette(self, on: bool) -> None:
        self._silhouette = bool(on)
        self._reload()

    # Finding F8: both setters take the palette, so a palette edit made on
    # another tab reaches this preview in "Colours" mode.
    def set_trainer(self, path: str | None, palette=None) -> None:
        self._trainer_path, self._trainer_pal = path, palette
        self._trainer_grid = self._load(path, palette)
        self._compose()

    def set_pokemon(self, path: str | None, palette=None) -> None:
        self._mon_path, self._mon_pal = path, palette
        self._mon_grid = self._load(path, palette)
        self._compose()

    def set_values(self, poke_scale: int, poke_offset: int,
                   train_scale: int, train_offset: int) -> None:
        self._values = (int(poke_scale), int(poke_offset),
                        int(train_scale), int(train_offset))
        self._compose()

    def image(self) -> QImage | None:
        """The composed game-screen strip at 1:1 (used by tests)."""
        return self._image

    # ── drawing ───────────────────────────────────────────────────────────────

    def _load(self, path, palette):
        if self._silhouette:
            return _size.load_grid(path, self._page.silhouette, silhouette=True)
        return _size.load_grid(path, palette or self._page.silhouette)

    def _reload(self):
        self._mon_grid = self._load(self._mon_path, self._mon_pal)
        self._trainer_grid = self._load(self._trainer_path, self._trainer_pal)
        self._compose()

    def _compose(self):
        w, h = self._X1 - self._X0, self._Y1 - self._Y0
        img = QImage(w, h, QImage.Format.Format_ARGB32)
        page = self._page
        tile = page.page_tile
        for y in range(h):
            for x in range(w):
                if tile:
                    r, g, b = tile[(self._Y0 + y) % 8][(self._X0 + x) % 8]
                else:
                    r, g, b = 255, 255, 255
                img.setPixel(x, y, 0xFF000000 | (r << 16) | (g << 8) | b)
        ps, po, ts, to = self._values
        # Player first, then the monster in front of it, then the frame line.
        for grid, pos, scale, y2 in ((self._trainer_grid, page.player_pos, ts, to),
                                     (self._mon_grid, page.mon_pos, ps, po)):
            for sx, sy, argb in _size.draw_sprite(grid, pos, scale, y2):
                x, y = sx - self._X0, sy - self._Y0
                if 0 <= x < w and 0 <= y < h:
                    img.setPixel(x, y, argb)
        for (sx, sy), (r, g, b) in page.frame_pixels.items():
            x, y = sx - self._X0, sy - self._Y0
            if 0 <= x < w and 0 <= y < h:
                img.setPixel(x, y, 0xFF000000 | (r << 16) | (g << 8) | b)
        self._image = img
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        if self._image is not None:
            # Nearest-neighbour: every game pixel becomes a crisp square.
            p.drawImage(self.rect(), self._image)
        p.end()


class PokedexDetailPanel(QWidget):
    """
    Displays and allows editing of every field in a Pokédex entry.

    Signals:
        changed — emitted on any field edit
    """

    changed = pyqtSignal()
    play_cry_requested = pyqtSignal()

    _AUTO_FIT_TIP = (
        "Work out all four values from this monster's Height and the art of "
        "both sprites: both drawn true to height against the player, standing "
        "on the frame's floor, every pixel inside the frame. Only runs when "
        "clicked; it changes nothing else.")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._loading   = False
        self._dex_const: str | None = None
        # Bus-aware sprite state. We remember the species const so a live
        # palette edit on another tab (Graphics / Trainer Graphics) can
        # re-render our header sprite without reloading the whole entry.
        self._species_const: str | None = None
        self._sprite_path: str | None = None
        self._project_root: str = ""
        # Size page as the open project draws it, and whether its engine uses
        # the four stored values at all. Refreshed by `set_project_root`.
        self._page = _size.SizePage()
        self._scaling = _size.ScalingMode(False, "")
        self._player_paths: dict[str, str] = {}
        self._player_grids: dict = {}          # gender -> silhouette grid
        self._mon_grid = None                  # current monster, silhouette grid
        self._gender = "male"
        # Stored values that are not plain numbers (a macro, an expression):
        # shown, never edited, written back exactly as they were.
        self._kept_raw: dict = {}
        self._implied_dm: int | None = None    # height the drawing reads as
        # The values `collect` would have written straight after the entry
        # loaded; None when no entry is shown. See `collect`.
        self._shown: dict | None = None
        self.setStyleSheet(_FIELD_SS)
        self._build()
        # Subscribe to palette edits — the bus emits (category, key).
        _get_palette_bus().palette_changed.connect(self._on_palette_changed)

    # ── build ────────────────────────────────────────────────────────────────

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 18)
        root.setSpacing(10)

        # ── Header: sprite + name + constants ────────────────────────────────
        hdr = QHBoxLayout()
        hdr.setSpacing(14)

        self._sprite_lbl = QLabel()
        self._sprite_lbl.setFixedSize(64, 64)
        self._sprite_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sprite_lbl.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(self._sprite_lbl)

        name_block = QVBoxLayout()
        name_block.setSpacing(3)

        self._hdr_name = QLabel("—")
        f = QFont(); f.setPointSize(15); f.setBold(True)
        self._hdr_name.setFont(f)
        self._hdr_name.setStyleSheet("color: #ffffff; background: transparent;")
        name_block.addWidget(self._hdr_name)

        self._hdr_dex = QLabel("")
        self._hdr_dex.setStyleSheet(
            "color: #888888; font-size: 11px; background: transparent;"
        )
        name_block.addWidget(self._hdr_dex)

        self._hdr_const = QLabel("")
        self._hdr_const.setStyleSheet(
            "color: #555555; font-family: 'Courier New'; font-size: 10px; background: transparent;"
        )
        name_block.addWidget(self._hdr_const)
        name_block.addStretch(1)

        hdr.addLayout(name_block)
        hdr.addStretch(1)

        self._play_cry_btn = QPushButton("\u25B6 Play Cry")
        self._play_cry_btn.setToolTip(
            "Play this species' cry sample\n"
            "(sound/direct_sound_samples/cries/*.wav)"
        )
        self._play_cry_btn.setFixedWidth(90)
        self._play_cry_btn.clicked.connect(self.play_cry_requested.emit)
        hdr.addWidget(self._play_cry_btn, 0, Qt.AlignmentFlag.AlignTop)

        root.addLayout(hdr)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #2e2e2e; border: none; max-height: 1px;")
        root.addWidget(sep)

        # ── Description card ──────────────────────────────────────────────────
        desc_card, desc_form = _card("Pokédex Entry")

        self.f_description = DexDescriptionEdit(max_chars_per_line=42, max_lines=3)
        self.f_description.setMinimumHeight(90)
        self.f_description.setMaximumHeight(130)
        self.f_description.setFont(QFont("Courier New", 10))
        self.f_description.setPlaceholderText("Pokédex flavor text…")
        self.f_description.setLineWrapMode(
            self.f_description.LineWrapMode.NoWrap
        )
        desc_form.addRow(self.f_description)

        # Character-count row below the text area
        self._desc_counter = QLabel("")
        self._desc_counter.setStyleSheet(_COUNTER_SS)
        self.f_description.set_counter_label(self._desc_counter)
        desc_form.addRow(self._desc_counter)

        root.addWidget(desc_card)

        # ── Identity card ─────────────────────────────────────────────────────
        id_card, id_form = _card("Identity")

        self.f_category = QLineEdit()
        self.f_category.setMaxLength(11)   # u8 categoryName[12] null-terminated = 11 usable chars
        self.f_category.setPlaceholderText("e.g. SEED")
        self._cat_counter = QLabel("0/11")
        self._cat_counter.setStyleSheet(_COUNTER_SS)
        self._cat_counter.setToolTip(
            "Characters used / character limit\n"
            "(PokedexEntry.categoryName is u8[12] null-terminated = 11 usable chars)"
        )
        def _update_cat_counter(text):
            used = len(text)
            self._cat_counter.setText("{0}/11".format(used))
            self._cat_counter.setStyleSheet(
                _COUNTER_SS + " color: #cc3333;" if used >= 11 else _COUNTER_SS
            )
        self.f_category.textChanged.connect(_update_cat_counter)
        cat_row = QHBoxLayout()
        cat_row.setContentsMargins(0, 0, 0, 0)
        cat_row.setSpacing(6)
        cat_row.addWidget(self.f_category)
        cat_row.addWidget(self._cat_counter)
        id_form.addRow(_lbl("Category"), cat_row)

        # Height: shown as feet'inches" (stored as decimeters), the units the
        # game prints. It is an ordinary stored value: what is shown is what the
        # game prints, and it changes only when it is edited (or when "Use as
        # Height" below is clicked).
        self.f_height_ft = QSpinBox(); self.f_height_ft.setRange(0, 9999)
        self.f_height_ft.setSuffix(" ft")
        self.f_height_in = QSpinBox(); self.f_height_in.setRange(0, 11)
        self.f_height_in.setSuffix(" in")
        for w in (self.f_height_ft, self.f_height_in):
            w.setToolTip("The height the Pokédex prints for this monster. Auto-fit "
                         "uses it to size the comparison, and so does a game that "
                         "sizes the comparison automatically.")
        self._height_conv = QLabel("")
        self._height_conv.setStyleSheet("color: #666; font-size: 10px;")
        height_row = QHBoxLayout()
        height_row.setSpacing(6)
        height_row.addWidget(self.f_height_ft)
        height_row.addWidget(self.f_height_in)
        height_row.addWidget(self._height_conv)
        height_row.addStretch(1)
        id_form.addRow(_lbl("Height"), height_row)

        # Weight: the game shows lbs to one decimal (stored as hectograms).
        self.f_weight_lbs = QDoubleSpinBox()
        self.f_weight_lbs.setRange(0, 9999.9)
        self.f_weight_lbs.setDecimals(1)
        self.f_weight_lbs.setSuffix(" lbs")
        self._weight_conv = QLabel("")
        self._weight_conv.setStyleSheet("color: #666; font-size: 10px;")
        weight_row = QHBoxLayout()
        weight_row.setSpacing(6)
        weight_row.addWidget(self.f_weight_lbs)
        weight_row.addWidget(self._weight_conv)
        weight_row.addStretch(1)
        id_form.addRow(_lbl("Weight"), weight_row)

        root.addWidget(id_card)

        # ── Scale / Offset card ───────────────────────────────────────────────
        # The four boxes ARE the four stored values — what the game feeds to the
        # sprite hardware. Nothing derives or rewrites them except an edit or a
        # click on Auto-fit.
        scale_card, scale_form = _card("Sprite Scale & Offset")

        self._scaling_banner = QLabel("")
        self._scaling_banner.setWordWrap(True)
        self._scaling_banner.setStyleSheet(
            "color: #ffcc80; background: #3a2e14; border: 1px solid #6b5420; "
            "border-radius: 4px; padding: 5px; font-size: 11px;")
        self._scaling_banner.setVisible(False)
        scale_form.addRow(self._scaling_banner)

        self.f_pokemon_scale  = QSpinBox(); self.f_pokemon_scale.setRange(0, 65535)
        self.f_pokemon_offset = QSpinBox(); self.f_pokemon_offset.setRange(-32768, 65535)
        self.f_trainer_scale  = QSpinBox(); self.f_trainer_scale.setRange(0, 65535)
        self.f_trainer_offset = QSpinBox(); self.f_trainer_offset.setRange(-32768, 65535)
        _scale_tip = ("{who}: the sprite's affine scale. 256 draws the art at its "
                      "natural size; a BIGGER number draws it SMALLER (512 = half "
                      "size). Below 256 enlarges it, but the game then cuts the "
                      "art off at the edges of its 64x64 sprite square.")
        _offset_tip = ("{who}: moves the sprite up or down by this many screen "
                       "pixels (positive = down). Use it to stand the art on the "
                       "floor of the frame.")
        self.f_pokemon_scale.setToolTip(_scale_tip.format(who="Monster"))
        self.f_pokemon_offset.setToolTip(_offset_tip.format(who="Monster"))
        self.f_trainer_scale.setToolTip(_scale_tip.format(who="Player"))
        self.f_trainer_offset.setToolTip(_offset_tip.format(who="Player"))
        self._size_spins = {"pokemonScale": self.f_pokemon_scale,
                            "pokemonOffset": self.f_pokemon_offset,
                            "trainerScale": self.f_trainer_scale,
                            "trainerOffset": self.f_trainer_offset}
        for key, spin in self._size_spins.items():
            scale_form.addRow(_lbl(_SIZE_LABELS[key]), spin)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self._auto_fit_btn = QPushButton("Auto-fit to frame")
        self._auto_fit_btn.setToolTip(self._AUTO_FIT_TIP)
        self._auto_fit_btn.clicked.connect(self._on_auto_fit)
        tools.addWidget(self._auto_fit_btn)
        tools.addStretch(1)
        tools.addWidget(_lbl("Player:"))
        self._gender_btns = {}
        for gender, text in (("male", "Male"), ("female", "Female")):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolTip("Which player front pic to show (the game uses the "
                         "player's gender). Auto-fit always checks both.")
            b.clicked.connect(lambda _c=False, g=gender: self._set_gender(g))
            tools.addWidget(b)
            self._gender_btns[gender] = b
        self._gender_btns["male"].setChecked(True)
        self._colour_btn = QPushButton("Colours")
        self._colour_btn.setCheckable(True)
        self._colour_btn.setToolTip(
            "Off (default): grey silhouettes, exactly what the game shows.\n"
            "On: the sprites in their real palettes, easier to recognise.")
        self._colour_btn.toggled.connect(self._on_colour_toggled)
        tools.addWidget(self._colour_btn)
        scale_form.addRow(tools)

        # Live size-comparison preview
        self._size_preview = _SizePreview()
        preview_row = QHBoxLayout()
        preview_row.addStretch(1)
        preview_row.addWidget(self._size_preview)
        preview_row.addStretch(1)
        scale_form.addRow(preview_row)

        self._size_status = QLabel("")
        self._size_status.setWordWrap(True)
        self._size_status.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        self._use_height_btn = QPushButton("Use as Height")
        self._use_height_btn.setToolTip(
            "Set the Height above to the height this drawing makes the monster "
            "look, judged against the player.")
        self._use_height_btn.clicked.connect(self._on_use_implied_height)
        status_row = QHBoxLayout()
        status_row.addWidget(self._size_status, 1)
        status_row.addWidget(self._use_height_btn, 0, Qt.AlignmentFlag.AlignTop)
        scale_form.addRow(status_row)

        self._fit_report = QLabel("")
        self._fit_report.setWordWrap(True)
        self._fit_report.setStyleSheet("color: #81c784; font-size: 11px;")
        self._fit_report.setVisible(False)
        scale_form.addRow(self._fit_report)

        root.addWidget(scale_card)

        # ── Wild Encounters card ──────────────────────────────────────────────
        enc_card, enc_form = _card("Wild Encounters")
        self._enc_list = QLabel("Not found in the wild")
        self._enc_list.setWordWrap(True)
        self._enc_list.setTextFormat(Qt.TextFormat.RichText)
        self._enc_list.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._enc_list.setStyleSheet(
            "color: #c0c0c0; font-size: 11px; "
            "padding: 4px; background: transparent;"
        )
        enc_form.addRow(self._enc_list)
        root.addWidget(enc_card)
        self._enc_card = enc_card

        root.addStretch(1)

        # ── signals ────────────────────────────────────────────────────────────
        self.f_description.textChanged.connect(self._emit)
        self.f_category.textChanged.connect(self._emit)
        self.f_weight_lbs.valueChanged.connect(self._emit)
        self.f_weight_lbs.valueChanged.connect(self._update_weight_conv)
        for w in (self.f_height_ft, self.f_height_in):
            w.valueChanged.connect(self._on_height_edited)
        for spin in self._size_spins.values():
            spin.valueChanged.connect(self._on_size_edited)

    # ── helpers ───────────────────────────────────────────────────────────────

    def _emit(self, *_):
        if not self._loading:
            self.changed.emit()

    def _update_height_conv(self, *_):
        dm = _ftin_to_dm(self.f_height_ft.value(), self.f_height_in.value())
        self._height_conv.setText(f"= {dm} dm ({dm / 10:.1f} m)")

    def _update_weight_conv(self, *_):
        hg = _lbs_to_hg(self.f_weight_lbs.value())
        self._weight_conv.setText(f"= {hg} hg ({hg / 10:.1f} kg)")

    # ── size comparison ───────────────────────────────────────────────────────

    def _height_dm(self) -> int:
        return _ftin_to_dm(self.f_height_ft.value(), self.f_height_in.value())

    def _stored_size(self) -> dict:
        return {k: s.value() for k, s in self._size_spins.items()}

    def _on_height_edited(self, *_):
        self._update_height_conv()
        self._refresh_size_view()
        self._emit()

    def _on_size_edited(self, *_):
        if not self._loading:
            self._fit_report.setVisible(False)
        self._refresh_size_view()
        self._emit()

    def _set_gender(self, gender: str) -> None:
        self._gender = gender
        self._push_trainer_to_preview()
        self._refresh_size_view()

    def _on_colour_toggled(self, on: bool) -> None:
        self._size_preview.set_silhouette(not on)

    def _push_trainer_to_preview(self) -> None:
        path = self._player_paths.get(self._gender)
        pal = None
        if path:
            try:
                pal = _get_palette_bus().ensure_trainer_palette_from_png(path) or None
            except Exception:
                pal = None
        self._size_preview.set_trainer(path, pal)

    def _estimated_auto(self):
        """The game's automatic sizing isn't readable from here, so a project
        that scales automatically is previewed with Auto-fit's own result."""
        return _size.auto_fit(self._page, self._mon_grid, self._height_dm(),
                              list(self._player_grids.values()))

    def _refresh_size_view(self) -> None:
        """Redraw the preview and rewrite the status line. Display only: this
        never writes a value."""
        auto = self._scaling.automatic
        vals = self._stored_size()
        if auto:
            est = self._estimated_auto()
            if est is not None:
                vals = est.values
        self._size_preview.set_values(vals["pokemonScale"], vals["pokemonOffset"],
                                      vals["trainerScale"], vals["trainerOffset"])
        player = self._player_grids.get(self._gender)
        lines = []
        if self._mon_grid is None:
            lines.append("No front pic found for this monster.")
        if player is None:
            lines.append("No player front pic found in this project.")
        if self._mon_grid is not None and player is not None:
            page = self._page
            parts = []
            for who, grid, pos, s, y2 in (
                    ("monster", self._mon_grid, page.mon_pos,
                     vals["pokemonScale"], vals["pokemonOffset"]),
                    ("player", player, page.player_pos,
                     vals["trainerScale"], vals["trainerOffset"])):
                over = _size.overflow(page, _size.drawn_bounds(grid, pos, s, y2))
                if over:
                    edge = {"above": "top", "below": "bottom",
                            "left": "left side", "right": "right side"}
                    sides = ", ".join(f"{n} px past the {edge[side]}"
                                      for side, n in over.items())
                    parts.append(f"the {who}'s art pokes {sides} of the frame")
            prefix = "Estimated in-game: " if auto else "In-game: "
            lines.append(prefix + ("; ".join(parts) + "." if parts
                                   else "both sprites sit inside the frame."))
            implied = _size.comparison_height_dm(page, self._mon_grid,
                                                 vals["pokemonScale"], player,
                                                 vals["trainerScale"])
            if implied is not None and not auto:
                ft, inch = _dm_to_ftin(implied)
                sft, sin = _dm_to_ftin(self._height_dm())
                lines.append(f"Next to the player this drawing reads as about "
                             f"{ft}'{inch:02d}\" (Height is {sft}'{sin:02d}\").")
            self._implied_dm = implied
        else:
            self._implied_dm = None
        self._size_status.setText("\n".join(lines))
        self._use_height_btn.setVisible(
            not auto and self._implied_dm is not None
            and self._implied_dm != self._height_dm()
            and "height" not in self._kept_raw)

    def _apply_scaling_mode(self) -> None:
        auto = self._scaling.automatic
        self._scaling_banner.setVisible(auto)
        if auto:
            self._scaling_banner.setText(
                self._scaling.detail + " The four values below are kept exactly "
                "as stored. The preview is an estimate made with Auto-fit's own "
                "rule from Height; the game's exact placement may differ.")
        for key, spin in self._size_spins.items():
            spin.setEnabled(not auto and key not in self._kept_raw)
        self._auto_fit_btn.setEnabled(not auto)
        self._auto_fit_btn.setToolTip(
            "Not used: this project sizes the comparison automatically in-game."
            if auto else self._AUTO_FIT_TIP)

    def _on_use_implied_height(self) -> None:
        dm = self._implied_dm
        if dm is None:
            return
        ft, inch = _dm_to_ftin(dm)
        self.f_height_ft.setValue(ft)
        self.f_height_in.setValue(inch)

    def _on_auto_fit(self) -> None:
        """Explicit, user-clicked: set the four values so both sprites stand
        true to height inside the frame, and say exactly what changed."""
        if self._scaling.automatic or self._shown is None:
            return
        kept = [k for k in ("height",) + _SIZE_KEYS if k in self._kept_raw]
        if kept:
            self._show_fit_report(
                "Auto-fit did nothing: "
                + ", ".join(_SIZE_LABELS.get(k, "Height") for k in kept)
                + " is stored as text, not a number, and is left as it is.", ok=False)
            return
        res = _size.auto_fit(self._page, self._mon_grid, self._height_dm(),
                             list(self._player_grids.values()))
        if res is None:
            self._show_fit_report(
                "Auto-fit did nothing: it needs this monster's front pic and the "
                "player's front pics.", ok=False)
            return
        before = self._stored_size()
        for key in _SIZE_KEYS:
            self._size_spins[key].setValue(res.values[key])
        changes = [f"{_SIZE_LABELS[k]} {before[k]} → {res.values[k]}"
                   for k in _SIZE_KEYS if before[k] != res.values[k]]
        text = ("Auto-fit changed " + "; ".join(changes) + "." if changes
                else "Auto-fit: the values already fit; nothing changed.")
        if res.notes:
            text += " Note: " + "; ".join(res.notes) + "."
        self._show_fit_report(text, ok=res.fits)

    def _show_fit_report(self, text: str, *, ok: bool = True) -> None:
        self._fit_report.setStyleSheet(
            f"color: {'#81c784' if ok else '#ffb74d'}; font-size: 11px;")
        self._fit_report.setText(text)
        self._fit_report.setVisible(True)

    # ── public API ────────────────────────────────────────────────────────────

    def set_description_limits(self, max_chars_per_line: int, max_lines: int = 3) -> None:
        """Update the per-line and per-entry character limits (call after project load)."""
        self.f_description.set_limits(max_chars_per_line, max_lines)

    def set_project_root(self, root: str) -> None:
        """Read the open project's size page: frame, sprite positions, player
        front pics, and whether its engine uses the four stored values."""
        self._project_root = root or ""
        self._page = _size.read_size_page(self._project_root)
        self._scaling = _size.detect_scaling_mode(self._project_root)
        self._player_paths = _size.player_pic_paths(self._project_root)
        self._player_grids = {
            g: _size.load_grid(p, self._page.silhouette, silhouette=True)
            for g, p in self._player_paths.items()}
        self._player_grids = {g: v for g, v in self._player_grids.items() if v}
        if self._mon_grid is not None and self._sprite_path:
            self._mon_grid = _size.load_grid(self._sprite_path, self._page.silhouette,
                                             silhouette=True)
        self._size_preview.set_page(self._page)
        self._push_trainer_to_preview()
        self._apply_scaling_mode()
        self._refresh_size_view()

    def set_sprite(self, png_path: str | None,
                   species_const: str | None = None) -> None:
        """Render the header sprite re-indexed through the live palette.

        If *species_const* is supplied we resolve the palette through
        :mod:`core.sprite_palette_bus` — RAM-first (unsaved edits),
        disk-fallback. The palette may be mid-edit on the Graphics tab
        and not yet on disk; the bus gives us that edit.

        Without a species const we degrade to a flat :class:`QPixmap`
        load so callers that don't know the species still see something.
        """
        self._sprite_path = png_path
        self._species_const = species_const
        # The monster's art as the game's silhouette — what auto-fit and the
        # status line measure. A palette edit can't change which pixels are
        # transparent, so this needs re-reading only when the pic changes.
        self._mon_grid = _size.load_grid(png_path, self._page.silhouette,
                                         silhouette=True)
        if not png_path or not os.path.isfile(png_path):
            self._sprite_lbl.setPixmap(QPixmap())
            self._size_preview.set_pokemon(png_path)
            return
        pal = None
        if species_const and self._project_root:
            pal = _get_palette_bus().ensure_pokemon_palette(
                self._project_root, species_const, "normal",
                sprite_png_path=png_path,
            )
        pm = load_sprite_pixmap(png_path, pal)
        self._sprite_lbl.setPixmap(pm or QPixmap())
        # F8: the preview gets the SAME palette the header sprite just used,
        # instead of re-reading the PNG's baked-in colours.
        self._size_preview.set_pokemon(png_path, pal)

    # ── bus subscription ─────────────────────────────────────────────────────

    def _on_palette_changed(self, category: str, key: str) -> None:
        """Re-render on a palette edit — header sprite AND size preview.

        Finding F8: this used to refresh only `_sprite_lbl`, so editing a
        palette recoloured the header sprite and left the size-comparison
        preview right beside it on the old colours. Two renderings of the
        same creature, disagreeing, with nothing to explain it.
        """
        if category == CAT_TRAINER_PIC:
            # The player pic is pushed under its const and its PNG path; the
            # const isn't known here, so any trainer-pic edit re-reads it.
            self._push_trainer_to_preview()
            return
        if category != CAT_POKEMON:
            return
        if not self._species_const or not self._sprite_path:
            return
        # Key is "<SPECIES_CONST>:<kind>"; normal is what the dex shows.
        if key != f"{self._species_const}:normal":
            return
        try:
            pal = _get_palette_bus().get_pokemon_palette(
                self._species_const, "normal",
            )
            if pal:
                pm = load_sprite_pixmap(self._sprite_path, pal)
                if pm is not None:
                    self._sprite_lbl.setPixmap(pm)
                self._size_preview.set_pokemon(self._sprite_path, pal)
        except Exception:
            pass

    def _set_number(self, key: str, spin, raw, default: int) -> None:
        """Show a stored number. A value that isn't a plain number (a macro or
        an expression) is kept aside, shown in the tooltip, and its box
        disabled, so it is written back exactly as it was."""
        if raw is None:
            spin.setValue(default)
            return
        if isinstance(raw, bool) or not isinstance(raw, int):
            self._kept_raw[key] = raw
            spin.setValue(default)
            spin.setEnabled(False)
            return
        spin.setValue(raw)

    def load_entry(self, entry: dict, species_name: str = "",
                   sprite_path: str | None = None,
                   species_const: str | None = None):
        """Populate all fields from a pokedex.json entry dict.

        *species_const* (SPECIES_*) is used to resolve the live palette
        through the SpritePaletteBus so unsaved Graphics-tab edits show
        up on the dex card immediately.

        Shows the stored values as they are. Nothing here derives, fits or
        rewrites a value: loading an entry and saving it changes nothing.
        """
        self._loading = True
        try:
            self._dex_const = entry.get("dex_constant", "")
            self._kept_raw = {}
            self._fit_report.setVisible(False)
            for spin in self._size_spins.values():
                spin.setEnabled(True)
            for w in (self.f_height_ft, self.f_height_in, self.f_weight_lbs):
                w.setEnabled(True)

            self._hdr_name.setText(species_name or self._dex_const or "—")
            dex_num = entry.get("dex_num", "")
            self._hdr_dex.setText(f"#{dex_num:0>4}" if isinstance(dex_num, int) else "")
            self._hdr_const.setText(self._dex_const or "")
            self.set_sprite(sprite_path, species_const=species_const)
            self._species_const = species_const

            self.f_description.setPlainText(entry.get("descriptionText") or "")
            self.f_category.setText(entry.get("categoryName") or "")

            raw_w = entry.get("weight")
            if raw_w is not None and not isinstance(raw_w, int):
                self._kept_raw["weight"] = raw_w
                self.f_weight_lbs.setEnabled(False)
                raw_w = 0
            self.f_weight_lbs.setValue(_hg_to_lbs(raw_w or 0))
            self._update_weight_conv()

            raw_h = entry.get("height")
            if raw_h is not None and not isinstance(raw_h, int):
                self._kept_raw["height"] = raw_h
                self.f_height_ft.setEnabled(False)
                self.f_height_in.setEnabled(False)
                raw_h = 0
            ft, inch = _dm_to_ftin(raw_h or 0)
            self.f_height_ft.setValue(ft)
            self.f_height_in.setValue(inch)
            self._update_height_conv()

            defaults = {"pokemonScale": 256, "pokemonOffset": 0,
                        "trainerScale": 256, "trainerOffset": 0}
            for key, spin in self._size_spins.items():
                self._set_number(key, spin, entry.get(key), defaults[key])

            self._apply_scaling_mode()
            self._refresh_size_view()
            self._shown = self._field_values()

        finally:
            self._loading = False

    def set_encounters(self, records: list) -> None:
        """Set the wild encounter display from a list of EncounterRecord.

        Each record has: location, method, min_level, max_level, slot_count.
        """
        if not records:
            self._enc_list.setText(
                '<span style="color: #777; font-style: italic;">'
                'Not found in the wild</span>'
            )
            return

        # Method icons (text-based, no actual graphics needed)
        _METHOD_COLORS = {
            "Grass":      "#4caf50",
            "Surfing":    "#42a5f5",
            "Rock Smash": "#8d6e63",
            "Old Rod":    "#78909c",
            "Good Rod":   "#5c6bc0",
            "Super Rod":  "#7e57c2",
        }

        lines = []
        for r in records:
            color = _METHOD_COLORS.get(r.method, "#999")
            if r.min_level == r.max_level:
                lvl = f"Lv {r.min_level}"
            else:
                lvl = f"Lv {r.min_level}\u2013{r.max_level}"

            # Time-of-day tables: say when, if it is not at every time.
            note = r.time_note() if hasattr(r, "time_note") else ""
            when = f', {note}' if note else ''
            line = (
                f'<span style="color: {color};">\u25CF</span> '
                f'<b>{r.location}</b> \u2014 '
                f'<span style="color: {color};">{r.method}</span>'
                f' <span style="color: #888;">({lvl}{when})</span>'
            )
            lines.append(line)

        self._enc_list.setText("<br>".join(lines))

    def _field_values(self) -> dict:
        """What the fields hold, as the values `collect` writes. A stored value
        that isn't a plain number is returned exactly as it was stored."""
        values = {
            "descriptionText": self.f_description.toPlainText(),
            "categoryName":    self.f_category.text(),
            "height":          self._height_dm(),
            "weight":          _lbs_to_hg(self.f_weight_lbs.value()),
        }
        values.update(self._stored_size())
        values.update(self._kept_raw)
        return values

    def collect(self, base: dict) -> dict:
        """Return updated copy of *base* with the fields the user CHANGED.

        Each field is compared on its own with what it showed straight after
        the entry loaded; only a field that differs is written. A field the
        entry never had is not added unless it was edited, and with no entry
        shown nothing is written at all. Viewing an entry therefore never
        changes it. (Earlier versions re-derived height and both scales on
        every look — 290 of 386 stock entries changed with no edit — and filled
        missing fields with defaults.)
        """
        d = dict(base)
        shown = self._shown
        if shown is None:
            return d
        for key, val in self._field_values().items():
            if val != shown.get(key):
                d[key] = val
        return d

    def clear(self):
        self._loading = True
        try:
            self._shown = None
            self._dex_const = None
            self._species_const = None
            self._sprite_path = None
            self._mon_grid = None
            self._kept_raw = {}
            self._hdr_name.setText("—")
            self._hdr_dex.setText("")
            self._hdr_const.setText("")
            self._sprite_lbl.setPixmap(QPixmap())
            self.f_description.clear()
            self.f_category.clear()
            self.f_height_ft.setValue(0)
            self.f_height_in.setValue(0)
            self.f_weight_lbs.setValue(0)
            for key, spin in self._size_spins.items():
                spin.setValue(256 if key.endswith("Scale") else 0)
            self._height_conv.setText("")
            self._weight_conv.setText("")
            self._fit_report.setVisible(False)
            self._size_preview.set_pokemon(None)
            self._refresh_size_view()
            self._enc_list.setText(
                '<span style="color: #777; font-style: italic;">'
                'Not found in the wild</span>'
            )
        finally:
            self._loading = False
