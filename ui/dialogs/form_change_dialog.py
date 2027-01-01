"""Form-change editor (PorySuite-Z Layer B).

A form change in the (pokeemerald-expansion) model is simply "this species turns
into THAT species" under a trigger — so the **Becomes** target is any mon in the
dex. The editor is a reusable ``FormChangePanel`` (embedded inline in the Pokémon
**Forms** sub-tab) plus a thin ``FormChangeDialog`` wrapper (used by the tree's
right-click menu). Each rule: hold an item / use an item / time of day / overworld
weather → becomes <species>, with the **Parameter** a project-loaded dropdown that
swaps to match the trigger. A project whose ``struct FormChange`` has more fields
(an ability, a level …) gets a column for each. A target, parameter or field value
the editor does not know is shown as it is written and saved unchanged. They collect
entries only; core.append_species.
set_form_change writes them.
"""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QComboBox,
    QLineEdit, QPushButton, QLabel, QDialogButtonBox, QHeaderView)

from ui.custom_widgets.scroll_guard import install_scroll_guard

# (display label, FORM_CHANGE_* constant)
_METHODS = [
    ("Holds an item", "FORM_CHANGE_ITEM_HOLD"),
    ("Has an item used on it", "FORM_CHANGE_ITEM_USE"),
    ("Time of day", "FORM_CHANGE_TIME_OF_DAY"),
    ("Overworld weather", "FORM_CHANGE_WEATHER"),
    ("After a story flag is set", "FORM_CHANGE_FLAG"),
    ("Has a status condition", "FORM_CHANGE_STATUS"),
]


class FormChangePanel(QWidget):
    """Embeddable editor for one species' in-game form-change rules. Call
    ``load(who_label, species_choices, param_options, entries)`` to populate and
    ``entries()`` to read the edited rules back. Emits ``modified`` on any
    user edit (so the host can mark the section dirty); ``load()`` repopulates
    without emitting (guarded by ``_loading``)."""

    modified = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._choices = []
        self._param_options = {}
        self._methods = list(_METHODS)   # replaced by load() with the project-parsed set
        self._loading = False
        self._fields = []       # further columns, see load()
        self._notes = {}        # method -> what the project says about it

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self._intro = QLabel()
        self._intro.setWordWrap(True)
        v.addWidget(self._intro)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["When (trigger)", "Becomes", "Parameter"])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        v.addWidget(self.table)

        bar = QHBoxLayout()
        self._add_btn = QPushButton("Add rule")
        self._rem_btn = QPushButton("Remove selected")
        self._add_btn.clicked.connect(lambda: self._add_row())
        self._rem_btn.clicked.connect(self._remove_row)
        bar.addWidget(self._add_btn)
        bar.addWidget(self._rem_btn)
        bar.addStretch(1)
        v.addLayout(bar)

    def load(self, who_label, species_choices, param_options, entries, methods=None,
             fields=None, notes=None):
        """*fields*: one dict per field of a rule past the parameter, in the
        project's order: ``label``, ``tip`` and ``options`` ([(value, label)],
        or None for a number that is typed). *notes*: {method: text} shown as
        the tooltip of the trigger and its parameter."""
        self._choices = species_choices or []
        self._param_options = param_options or {}
        # Trigger choices are project-parsed and passed in (host reads the engine's
        # form_change_types.h). Fall back to the built-in friendly list if none given.
        self._methods = list(methods) if methods else list(_METHODS)
        self._intro.setText(
            f"Rules for what makes <b>{who_label}</b> turn into another species "
            f"in-game — the target can be any mon in the dex. The change holds "
            f"while its condition is true and reverts to <b>{who_label}</b> when it "
            f"no longer applies. Time of day needs a clock in your project.")
        self._fields = list(fields or [])
        self._notes = dict(notes or {})
        # Repopulating is not a user edit — guard so it never fires `modified`.
        self._loading = True
        try:
            self.table.setRowCount(0)
            self._set_columns()
            for e in (entries or []):
                self._add_row(e)
        finally:
            self._loading = False

    def _set_columns(self):
        labels = ["When (trigger)", "Becomes", "Parameter"]
        labels += [x["label"] for x in self._fields]
        self.table.setColumnCount(len(labels))
        self.table.setHorizontalHeaderLabels(labels)
        for i, x in enumerate(self._fields):
            self.table.horizontalHeaderItem(3 + i).setToolTip(x.get("tip", ""))
        header = self.table.horizontalHeader()
        if not self._fields:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            return
        # Too many to squeeze into the panel: readable widths, and it scrolls.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i in range(len(labels)):
            self.table.setColumnWidth(i, (230, 190, 170)[i] if i < 3 else 150)

    def set_enabled(self, on):
        self.table.setEnabled(on)
        self._add_btn.setEnabled(on)
        self._rem_btn.setEnabled(on)

    def _combo(self, options, selected):
        c = QComboBox()
        for label, const in options:
            c.addItem(label, const)
        self._select(c, selected)
        install_scroll_guard(c)
        return c

    @staticmethod
    def _select(combo, value):
        """Show *value*; one that is not among the choices joins them as it is
        written, so that looking at a rule never changes it."""
        if not value:
            return
        i = combo.findData(value)
        if i < 0:
            combo.addItem(str(value), value)
            i = combo.count() - 1
        combo.setCurrentIndex(i)

    def _method_choices(self, current):
        """The project-parsed trigger options, plus the row's existing method if it
        isn't in the list (so an already-saved rule still displays + round-trips).
        Leads with a blank placeholder so an auto-listed form (no rule yet) shows
        '(set a trigger…)' instead of defaulting to a real trigger it never chose;
        such rows aren't saved until a real trigger is picked."""
        out = [("(set a trigger…)", "")] + list(self._methods)
        if current and current not in [c for _, c in out]:
            nice = (current[len("FORM_CHANGE_"):].replace("_", " ").title()
                    if current.startswith("FORM_CHANGE_") else current)
            out.append((f"Undefined: {nice}", current))
        return out

    def _add_row(self, entry=None):
        e = entry if isinstance(entry, dict) else {}
        r = self.table.rowCount()
        self.table.insertRow(r)
        trig = self._combo(self._method_choices(e.get("method")), e.get("method"))
        self.table.setCellWidget(r, 0, trig)
        target = self._combo(self._choices, e.get("target"))
        self.table.setCellWidget(r, 1, target)
        param = QComboBox()
        install_scroll_guard(param)
        self.table.setCellWidget(r, 2, param)
        # Resolve the row from the combo at signal time, NOT a captured index — a
        # later removeRow shifts rows up, so a captured `r` would rebuild/edit the
        # WRONG row's Parameter. _row_of() finds the combo's current row.
        trig.currentIndexChanged.connect(lambda _=0, c=trig: self._on_trigger_changed(c))
        target.currentIndexChanged.connect(self._emit_modified)
        param.currentIndexChanged.connect(self._emit_modified)
        param.editTextChanged.connect(self._emit_modified)
        extra = list(e.get("extra") or [])
        trig.setProperty("extra", extra)
        for i, x in enumerate(self._fields):
            self._add_field(r, 3 + i, x, extra[i] if i < len(extra) else "0")
        self._rebuild_param(r, preselect=e.get("param"))
        if not self._loading:
            self.modified.emit()

    def _add_field(self, row, column, field, value):
        """One of the project's further fields. What is not a choice, or not a
        number, is kept as text."""
        if field.get("options") is not None:
            # "0" and the first choice mean the same: the field does not matter.
            w = self._combo([(label, val) for val, label in field["options"]], value)
            w.currentIndexChanged.connect(self._emit_modified)
        else:
            w = QLineEdit(value)
            w.setMaxLength(max(40, len(value)))
            w.textEdited.connect(self._emit_modified)
        w.setToolTip(field.get("tip", ""))
        self.table.setCellWidget(row, column, w)

    def _field_values(self, row):
        """The further values of a row. Fields that were not written in the
        rule are left out while they say nothing."""
        old = self.table.cellWidget(row, 0).property("extra") or []
        out = []
        for i in range(len(self._fields)):
            w = self.table.cellWidget(row, 3 + i)
            v = w.currentData() if isinstance(w, QComboBox) else w.text().strip()
            out.append(str(v or "0"))
        out += old[len(self._fields):]
        while len(out) > len(old) and out[-1] == "0":
            out.pop()
        return out

    def _row_of(self, widget):
        """Current row of a cell widget — combos move when rows are removed."""
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, 0) is widget:
                return r
        return -1

    def _on_trigger_changed(self, trig):
        row = self._row_of(trig)
        if row >= 0:
            self._rebuild_param(row)
        self._emit_modified()

    def _emit_modified(self, *args):
        if not self._loading:
            self.modified.emit()

    def _rebuild_param(self, row, preselect=None):
        trig = self.table.cellWidget(row, 0)
        param = self.table.cellWidget(row, 2)
        if trig is None or param is None:
            return
        method = trig.currentData()
        opts = self._param_options.get(method or "", [])
        note = self._notes.get(method or "", "")
        trig.setToolTip(note)
        param.setToolTip(note)
        param.blockSignals(True)
        param.clear()
        if opts:
            param.setEditable(False)
            param.setEnabled(True)
            for val, label in opts:
                param.addItem(label, val)
            self._select(param, preselect)
        elif method:
            # A percentage, or a trigger with no guided options (an 'Undefined:'
            # one): the parameter is typed (0 if it takes none).
            param.setEditable(True)
            param.setEnabled(True)
            param.setEditText(str(preselect) if preselect is not None else "")
        else:
            param.setEditable(False)
            param.addItem("—", "0")
            param.setEnabled(False)
        param.blockSignals(False)

    def _remove_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)
            self._emit_modified()

    def entries(self):
        """Collect the edited rows → [{method, target, param}], with ``extra``
        for the project's further fields."""
        out = []
        for r in range(self.table.rowCount()):
            tw, sw = self.table.cellWidget(r, 0), self.table.cellWidget(r, 1)
            param = self.table.cellWidget(r, 2)
            if tw is None or sw is None:
                continue
            method, target = tw.currentData(), sw.currentData()
            if param is not None and param.isEnabled():   # an empty combo is false
                # editable = a free-typed param (Undefined trigger); else a dropdown value
                pval = param.currentText().strip() if param.isEditable() else param.currentData()
            else:
                pval = "0"
            if method and target:
                e = {"method": method, "target": target, "param": pval or "0"}
                extra = self._field_values(r)
                if extra or self._fields:
                    e["extra"] = extra
                out.append(e)
        return out


class FormChangeDialog(QDialog):
    """Thin dialog wrapper around FormChangePanel (used by the tree right-click)."""

    def __init__(self, parent, who_label, species_choices, param_options, entries,
                 methods=None, fields=None, notes=None):
        super().__init__(parent)
        self.setWindowTitle(f"Form Changes — {who_label}")
        self.resize(760, 360)
        v = QVBoxLayout(self)
        self.panel = FormChangePanel(self)
        self.panel.load(who_label, species_choices, param_options, entries, methods,
                        fields, notes)
        v.addWidget(self.panel)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def entries(self):
        return self.panel.entries()
