"""
Heal Locations editor — set where the player lands and reappears.

Lists every heal location, lets you add/remove entries and edit each one:
where flying or teleporting lands you (map + tile), where you reappear after
the whole party faints (map + the person you face), and flags any entry that
points at a map constant the project no longer defines — the exact break you
get after renaming a map. Writes `src/data/heal_locations.json`; the build
regenerates the headers from it.

What a project's engine reads per entry is decided by that project's own
generator template (`src/data/heal_locations.json.txt`), so the extra respawn
controls — the tile you reappear on, the way you face — appear only when that
template reads them, and any other key the template reads gets a plain text
box. On a stock project the dialog shows exactly the stock fields.

Only a field the user actually changes is written back into an entry; every
other key, including ones this dialog does not know, is saved exactly as it
was (see `heal_locations.save`).
"""

from __future__ import annotations

import json

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QListWidget,
    QListWidgetItem, QLineEdit, QSpinBox, QPushButton, QLabel, QMessageBox,
    QCheckBox, QSplitter, QWidget, QAbstractItemView, QComboBox, QGroupBox, QScrollArea,
)

from eventide.backend import heal_locations as hl
from eventide.backend.constants_manager import ConstantsManager
from eventide.ui.widgets import ConstantPicker

#: Shown in a spin box / combo for "leave the key out of the entry".
_DEFAULT_TEXT = "Engine default"

_DIR_LABELS = {
    "DIR_SOUTH": "Down (south)",
    "DIR_NORTH": "Up (north)",
    "DIR_WEST": "Left (west)",
    "DIR_EAST": "Right (east)",
}

_NOBODY = "0"


class _ChoiceBox(QComboBox):
    """Editable combo of ``(label, raw value)`` choices.

    ``value()`` returns the raw value of the picked choice, the typed text
    when it matches none, or None for the "engine default" choice.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._choices: list[tuple[str, object]] = []

    def set_choices(self, choices, keep_value=True):
        cur = self.value() if keep_value else None
        had = keep_value and self.count() > 0
        self.blockSignals(True)
        try:
            self.clear()
            self._choices = list(choices)
            for label, _raw in self._choices:
                self.addItem(label)
        finally:
            self.blockSignals(False)
        if had:
            self.set_value(cur)

    def set_value(self, raw):
        self.blockSignals(True)
        try:
            for i, (_label, r) in enumerate(self._choices):
                if r == raw:
                    self.setCurrentIndex(i)
                    return
            self.setCurrentIndex(-1)
            self.setEditText("" if raw is None else str(raw))
        finally:
            self.blockSignals(False)

    def value(self):
        text = self.currentText().strip()
        for label, raw in self._choices:
            if label == text:
                return raw
        return text


class HealLocationsDialog(QDialog):
    def __init__(self, root, parent=None):
        super().__init__(parent)
        self._root = root
        self.setWindowTitle("Heal Locations[*]")
        self.resize(820, 600)
        self._locs = hl.load(root)
        self._valid_maps = set(ConstantsManager.MAP_CONSTANTS or [])
        self._loading = False
        self._shown: dict = {}          # field -> value as displayed on select
        self._map_index: dict | None = None   # MAP_ const -> map.json (lazy)
        # Does an entry with no respawn tile reappear on its own x / y (when
        # both maps are the same)? Ticking the box turns it on at Save.
        self._one_spot = hl.template_uses_one_spot(root)

        # What this project's engine reads per entry. Empty template (or none)
        # = stock behaviour: only the stock fields, all required.
        self._engine = hl.engine_fields(root)
        self._has = lambda k: k in self._engine
        self._optional = lambda k: self._engine.get(k, False)
        known = set(hl.CORE_FIELDS) | set(hl.EXTENDED_INT_FIELDS) | {
            hl.EXTENDED_DIR_FIELD}
        self._extra_keys = [k for k in self._engine if k not in known]

        v = QVBoxLayout(self)
        intro = QLabel(
            "Places the game can send the player back to: where flying or "
            "teleporting lands you, and where you reappear after the whole "
            "party faints. Red entries point at a map that no longer exists "
            "(usually after a map rename) — pick a real map for them.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#888;")
        v.addWidget(intro)

        split = QSplitter(Qt.Orientation.Horizontal)
        v.addWidget(split, 1)

        # ── Left: the list ──────────────────────────────────────────────
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self._list = QListWidget()
        self._list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setToolTip(
            "Every heal location in this project, in file order.\n"
            "Red = it points at a map that does not exist, or lacks a value "
            "this project's engine needs.")
        self._list.currentRowChanged.connect(self._on_select)
        ll.addWidget(self._list, 1)
        row = QHBoxLayout()
        self._btn_add = QPushButton("Add")
        self._btn_add.setToolTip(
            "Add a new heal location at the end of the list.\n"
            "It gets its own HEAL_LOCATION_ constant when you next build.")
        self._btn_add.clicked.connect(self._on_add)
        self._btn_del = QPushButton("Remove")
        self._btn_del.setToolTip(
            "Remove the selected heal location. Scripts that still use its "
            "constant will stop building.")
        self._btn_del.clicked.connect(self._on_del)
        row.addWidget(self._btn_add)
        row.addWidget(self._btn_del)
        ll.addLayout(row)
        split.addWidget(left)

        # ── Right: the detail form ──────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        right = QWidget()
        rv = QVBoxLayout(right)
        scroll.setWidget(right)

        top = QFormLayout()
        self._id_edit = QLineEdit()
        self._id_edit.setPlaceholderText("HEAL_LOCATION_PALLET_TOWN")
        self._id_edit.setToolTip(
            "The constant scripts use for this place (for example in the "
            "Set Respawn Point command).\nMust start with HEAL_LOCATION_ and "
            "be unique.")
        self._id_edit.textEdited.connect(lambda *_: self._commit())
        top.addRow("ID:", self._id_edit)
        rv.addLayout(top)

        maps = list(ConstantsManager.MAP_CONSTANTS or [])

        # Flying / teleporting
        fly = QGroupBox("Where you land when flying or teleporting")
        ff = QFormLayout(fly)
        self._map = ConstantPicker(maps, prefix="MAP_")
        self._map.setToolTip(
            "The map Fly and Teleport bring you to for this place "
            "(usually the town outside the healing building).")
        self._map.currentTextChanged.connect(lambda *_: self._commit())
        ff.addRow("Map:", self._map)
        xy = QHBoxLayout()
        self._x = QSpinBox(); self._x.setRange(0, 999)
        self._x.setToolTip("Tile column you land on (0 = left edge).")
        self._x.valueChanged.connect(lambda *_: self._commit())
        self._y = QSpinBox(); self._y.setRange(0, 999)
        self._y.setToolTip("Tile row you land on (0 = top edge).")
        self._y.valueChanged.connect(lambda *_: self._commit())
        xy.addWidget(QLabel("X")); xy.addWidget(self._x)
        xy.addWidget(QLabel("Y")); xy.addWidget(self._y)
        xy.addStretch()
        ff.addRow("Tile:", xy)
        rv.addWidget(fly)

        # Respawn after fainting
        resp = QGroupBox("Where you reappear after the whole party faints")
        rf = QFormLayout(resp)
        self._respawn = ConstantPicker(maps, prefix="MAP_")
        self._respawn.setToolTip(
            "The map you wake up on after losing every battle-ready "
            "monster, once this place is your respawn point.")
        self._respawn.currentTextChanged.connect(self._on_respawn_map_changed)
        rf.addRow("Map:", self._respawn)

        self._npc = _ChoiceBox()
        npc_tip = ("The person on the respawn map you appear in front of "
                   "(for example the nurse at the counter).\nChoose Nobody "
                   "(0) for none. The list shows everyone on the map picked "
                   "above.")
        if self._optional("respawn_npc"):
            npc_tip += ("\n" + _DEFAULT_TEXT + " leaves the value out of the "
                        "entry; this project's engine then does what it "
                        "normally does.")
        self._npc.setToolTip(npc_tip)
        self._npc.currentTextChanged.connect(lambda *_: self._commit())
        rf.addRow("Person you face:", self._npc)

        # Extended respawn controls — only when this project's engine reads
        # them. Each has an "Engine default" state that writes no key.
        self._rx = self._ry = self._rdir = None
        if self._has("respawn_x") or self._has("respawn_y"):
            rxy = QHBoxLayout()
            if self._has("respawn_x"):
                self._rx = self._default_spin(
                    "Tile column you reappear on in the respawn map.\n"
                    f"{_DEFAULT_TEXT} leaves it out: the engine then picks "
                    "the spot as it normally does.")
                rxy.addWidget(QLabel("X")); rxy.addWidget(self._rx)
            if self._has("respawn_y"):
                self._ry = self._default_spin(
                    "Tile row you reappear on in the respawn map.\n"
                    f"{_DEFAULT_TEXT} leaves it out: the engine then picks "
                    "the spot as it normally does.")
                rxy.addWidget(QLabel("Y")); rxy.addWidget(self._ry)
            rxy.addStretch()
            rf.addRow("Tile:", rxy)
        self._same = None
        if (self._rx is not None and self._ry is not None
                and hl.can_use_one_spot(root)):
            self._same = QCheckBox("Same tile as above")
            self._same.setToolTip(
                "Reappear on the tile set at the top, so there is only one "
                "spot to keep right.\nMoving this place's heal marker on the "
                "map then moves where you reappear too.\nOnly possible when "
                "both maps above are the same.")
            self._same.clicked.connect(self._on_same_clicked)
            rf.addRow("", self._same)
        if self._has(hl.EXTENDED_DIR_FIELD):
            self._rdir = _ChoiceBox()
            self._rdir.setEditable(False)
            self._rdir.setToolTip(
                "Which way the player faces when they reappear.\n"
                f"{_DEFAULT_TEXT} leaves it out: the engine then faces them "
                "the way it normally does.")
            self._rdir.currentIndexChanged.connect(lambda *_: self._commit())
            rf.addRow("Facing:", self._rdir)
        rv.addWidget(resp)

        # Any other key this project's template reads — plain text boxes.
        self._extra: dict[str, QLineEdit] = {}
        if self._extra_keys:
            other = QGroupBox("Other values this project's engine reads")
            of = QFormLayout(other)
            for key in self._extra_keys:
                ed = QLineEdit()
                opt = self._optional(key)
                ed.setPlaceholderText(
                    _DEFAULT_TEXT + " (left out)" if opt else "")
                ed.setToolTip(
                    f"'{key}' — read by this project's heal-location "
                    "template (src/data/heal_locations.json.txt).\n"
                    "A whole number is saved as a number, anything else as "
                    "text." + ("\nLeave empty to leave it out of the entry."
                               if opt else
                               "\nThe engine needs it on every entry."))
                ed.textEdited.connect(lambda *_: self._commit())
                self._extra[key] = ed
                of.addRow(f"{key}:", ed)
            rv.addWidget(other)

        self._warn = QLabel("")
        self._warn.setStyleSheet("color:#d9a441;font-size:11px;")
        self._warn.setWordWrap(True)
        rv.addWidget(self._warn)
        rv.addStretch()
        split.addWidget(scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)

        # ── Buttons ─────────────────────────────────────────────────────
        brow = QHBoxLayout()
        brow.addStretch()
        save = QPushButton("Save")
        save.setToolTip("Write every change to src/data/heal_locations.json.")
        save.clicked.connect(self._on_save)
        close = QPushButton("Close")
        close.setToolTip("Close without saving.")
        close.clicked.connect(self.reject)
        brow.addWidget(save)
        brow.addWidget(close)
        v.addLayout(brow)

        self._rebuild_list()
        if self._locs:
            self._list.setCurrentRow(0)
        else:
            self._set_form_enabled(False)

        # The wheel never changes a value (CLAUDE.md UI rule).
        try:
            from ui.custom_widgets.scroll_guard import (
                install_scroll_guard_recursive)
            install_scroll_guard_recursive(self)
        except Exception:
            pass

    # ── widgets ─────────────────────────────────────────────────────────
    def _default_spin(self, tip: str) -> QSpinBox:
        sp = QSpinBox()
        sp.setRange(-1, 999)            # -1 = engine default (no key)
        sp.setSpecialValueText(_DEFAULT_TEXT)
        sp.setToolTip(tip)
        sp.valueChanged.connect(lambda *_: self._commit())
        return sp

    def _set_form_enabled(self, on: bool):
        for w in (self._id_edit, self._map, self._x, self._y, self._respawn,
                  self._npc, self._rx, self._ry, self._rdir, self._same,
                  *self._extra.values()):
            if w is not None:
                w.setEnabled(on)

    def _on_same_clicked(self, on: bool):
        """Ticked: name no respawn tile. Unticked: name the one in use now."""
        if on and not self._one_spot:
            others = [str(loc.get("id", "?")) for n, loc in
                      enumerate(self._locs)
                      if n != self._cur_index() and hl.uses_one_spot(loc)]
            if others and QMessageBox.question(
                    self, "Heal Locations",
                    "These places also respawn on their own map and name no "
                    "tile. They will use their own tile above too:\n\n"
                    + "\n".join(others) + "\n\nContinue?",
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) \
                    != QMessageBox.StandardButton.Yes:
                self._same.setChecked(False)
                return
            self._one_spot = True
            self.setWindowModified(True)
        for box, spot in ((self._rx, self._x), (self._ry, self._y)):
            box.setValue(-1 if on else spot.value())
        self._sync_same(self._locs[self._cur_index()])

    def _sync_same(self, loc: dict):
        if self._same is None:
            return
        same_map = loc.get("map") and loc.get("map") == loc.get("respawn_map")
        follows = self._one_spot and hl.uses_one_spot(loc)
        self._same.setEnabled(bool(same_map))
        self._same.setChecked(follows)
        for box in (self._rx, self._ry):
            box.setEnabled(not follows)
            box.setSpecialValueText(
                "Same as above" if follows else _DEFAULT_TEXT)

    def _npc_choices(self, map_const: str):
        choices = []
        if self._optional("respawn_npc"):
            choices.append((_DEFAULT_TEXT + "  (leave out)", None))
        choices.append(("Nobody  (0)", _NOBODY))
        if self._map_index is None:
            self._map_index = hl.map_json_index(self._root)
        mj = self._map_index.get(map_const)
        for lid in (hl.map_local_ids(mj) if mj else []):
            choices.append((lid, lid))
        return choices

    def _dir_choices(self, current=None):
        choices = [(_DEFAULT_TEXT, None)]
        choices += [(f"{label}  ({d})", d) for d, label in _DIR_LABELS.items()]
        if current is not None and current not in _DIR_LABELS:
            choices.append((str(current), current))   # keep what is there
        return choices

    # ── list / selection ────────────────────────────────────────────────
    def _problems(self) -> dict:
        probs = {k: list(v) for k, v in hl.validate(
            self._root, self._locs, self._valid_maps).items()}
        for lid, keys in hl.missing_required(self._root, self._locs).items():
            probs.setdefault(lid, []).extend(
                f"has no {k}, which this project's engine needs"
                for k in keys)
        return probs

    def _rebuild_list(self):
        problems = self._problems()
        cur = self._list.currentRow()
        self._list.blockSignals(True)
        self._list.clear()
        for loc in self._locs:
            lid = str(loc.get("id", "?"))
            short = lid[len("HEAL_LOCATION_"):] if lid.startswith(
                "HEAL_LOCATION_") else lid
            item = QListWidgetItem(short.replace("_", " ").title() or lid)
            item.setToolTip(lid)
            if lid in problems:
                item.setForeground(QColor("#e06c6c"))
                item.setToolTip(lid + "\n" + "\n".join(problems[lid]))
            self._list.addItem(item)
        self._list.blockSignals(False)
        if 0 <= cur < self._list.count():
            self._list.setCurrentRow(cur)

    def _cur_index(self) -> int:
        return self._list.currentRow()

    def _read_form(self) -> dict:
        """Every field as the form shows it now (None = engine default)."""
        out = {
            "id": self._id_edit.text().strip(),
            "map": self._map.selected_constant().strip(),
            "x": self._x.value(),
            "y": self._y.value(),
            "respawn_map": self._respawn.selected_constant().strip(),
            "respawn_npc": self._npc.value(),
        }
        if self._rx is not None:
            out["respawn_x"] = None if self._rx.value() < 0 else self._rx.value()
        if self._ry is not None:
            out["respawn_y"] = None if self._ry.value() < 0 else self._ry.value()
        if self._rdir is not None:
            out[hl.EXTENDED_DIR_FIELD] = self._rdir.value()
        for key, ed in self._extra.items():
            out[key] = ed.text()
        return out

    def _on_select(self, idx):
        if not (0 <= idx < len(self._locs)):
            self._set_form_enabled(False)
            return
        self._set_form_enabled(True)
        loc = self._locs[idx]
        self._loading = True
        try:
            self._id_edit.setText(str(loc.get("id", "")))
            self._map.set_constant(str(loc.get("map", "")))
            self._x.setValue(_int_or(loc.get("x"), 0))
            self._y.setValue(_int_or(loc.get("y"), 0))
            rmap = str(loc.get("respawn_map", ""))
            self._respawn.set_constant(rmap)
            self._npc.set_choices(self._npc_choices(rmap), keep_value=False)
            npc = loc.get("respawn_npc")
            if npc is None and not self._optional("respawn_npc"):
                npc = ""                # missing on a stock entry: show blank
            self._npc.set_value(npc)
            if self._rx is not None:
                self._rx.setValue(_int_or(loc.get("respawn_x"), -1))
            if self._ry is not None:
                self._ry.setValue(_int_or(loc.get("respawn_y"), -1))
            if self._rdir is not None:
                cur = loc.get(hl.EXTENDED_DIR_FIELD)
                self._rdir.set_choices(self._dir_choices(cur),
                                       keep_value=False)
                self._rdir.set_value(cur)
            for key, ed in self._extra.items():
                val = loc.get(key)
                editable = val is None or isinstance(val, (str, int)) \
                    and not isinstance(val, bool)
                ed.setText("" if val is None else (
                    str(val) if editable else json.dumps(val)))
                ed.setReadOnly(not editable)
            self._shown = self._read_form()
        finally:
            self._loading = False
        self._sync_same(loc)
        self._update_warning(loc)

    def _on_respawn_map_changed(self, *_):
        if not self._loading:
            self._npc.blockSignals(True)
            self._npc.set_choices(
                self._npc_choices(self._respawn.selected_constant().strip()))
            self._npc.blockSignals(False)
        self._commit()

    def _update_warning(self, loc):
        probs = []
        for field, label in (("map", "Fly-to map"),
                              ("respawn_map", "Respawn map")):
            val = str(loc.get(field, "")).strip()
            if val and self._valid_maps and val not in self._valid_maps:
                probs.append(f"{label} '{val}' doesn't exist — pick a real map.")
        for k in hl.missing_required(self._root, [loc]).get(
                str(loc.get("id", "?")), []):
            probs.append(f"This entry has no '{k}', which this project's "
                         "engine needs on every entry — set it.")
        self._warn.setText("  ".join(f"⚠ {p}" for p in probs))

    def _commit(self):
        """Write each field the user CHANGED since this entry was shown into
        the entry. Untouched fields are left exactly as loaded, so looking at
        an entry (or a box clamping a value on display) never rewrites it."""
        if self._loading:
            return
        idx = self._cur_index()
        if not (0 <= idx < len(self._locs)):
            return
        loc = self._locs[idx]
        now = self._read_form()
        changed = False
        for key, val in now.items():
            if self._shown.get(key, object()) == val:
                continue
            changed = True
            if key in self._extra:
                if val.strip() == "" and self._optional(key):
                    loc.pop(key, None)
                else:
                    s = val.strip()
                    loc[key] = int(s) if _is_int(s) else val
            elif val is None:
                loc.pop(key, None)          # engine default: no key at all
            elif key == "respawn_npc" and val == "":
                # Field emptied by the user: where this project's engine
                # lets an entry leave it out, leave it out; where every
                # entry needs one, "0" (nobody) keeps the build working.
                if self._optional(key):
                    loc.pop(key, None)
                else:
                    loc[key] = _NOBODY
            else:
                loc[key] = val
        self._shown = now
        if changed:
            self.setWindowModified(True)
            self._sync_same(loc)
            self._update_warning(loc)
            self._rebuild_list()

    def _on_add(self):
        new = {"id": "HEAL_LOCATION_NEW", "map": "", "x": 0, "y": 0,
               "respawn_map": "", "respawn_npc": _NOBODY}
        if self._optional("respawn_npc"):
            new.pop("respawn_npc")
        # Any other key this project's engine needs on every entry gets an
        # empty value to fill in (it is flagged until it is).
        for key, opt in self._engine.items():
            if not opt and key not in new:
                new[key] = ""
        self._locs.append(new)
        self.setWindowModified(True)
        self._rebuild_list()
        self._list.setCurrentRow(len(self._locs) - 1)

    def _on_del(self):
        idx = self._cur_index()
        if not (0 <= idx < len(self._locs)):
            return
        lid = self._locs[idx].get("id", "this heal location")
        if QMessageBox.question(
                self, "Remove", f"Remove {lid}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._locs.pop(idx)
        self.setWindowModified(True)
        self._rebuild_list()
        if not self._locs:
            self._set_form_enabled(False)

    def _on_save(self):
        self._commit()
        # The rule first: without it, an entry that names no respawn tile
        # would go to the engine's default spot.
        ok, msg = True, ""
        if self._one_spot and any(map(hl.uses_one_spot, self._locs)):
            ok, msg = hl.enable_one_spot(self._root)
        if ok:
            ok, msg = hl.save(self._root, self._locs)
        if ok:
            self.setWindowModified(False)
            # Offer the saved ids in the Set Respawn picker right away, not
            # after the next build regenerates the header.
            try:
                from pathlib import Path
                cm_root = ConstantsManager.root()
                if cm_root is not None and Path(cm_root).resolve() == \
                        Path(self._root).resolve():
                    ConstantsManager.refresh_heal_locations()
            except Exception:
                pass
            QMessageBox.information(self, "Heal Locations", msg)
            self.accept()
        else:
            QMessageBox.warning(self, "Heal Locations", msg)

    def reject(self):
        if self.isWindowModified() and QMessageBox.question(
                self, "Heal Locations",
                "Close without saving your changes?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        super().reject()


def _is_int(s: str) -> bool:
    s = s.strip()
    return bool(s) and (s.isdigit() or (s[0] == "-" and s[1:].isdigit()))


def _int_or(val, default: int) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, int):
        return val
    if isinstance(val, str) and _is_int(val):
        return int(val.strip())
    return default
