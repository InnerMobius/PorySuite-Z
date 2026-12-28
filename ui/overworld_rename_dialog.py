"""The overworld rename dialog: pick a new name, choose one overworld or its
whole set, and read exactly what Save will change."""
from __future__ import annotations

from typing import List

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from core.overworld_rename import (
    GFX, Plan, Rename, build_plan, clean_name, set_choices)


def describe(plan: Plan) -> str:
    """The plan in plain words, longest lists last."""
    def block(title: str, rows: List[str]) -> List[str]:
        return [f'{title} ({len(rows)})', *(f'    {r}' for r in rows), ''] \
            if rows else []
    code = sorted(p for p in plan.edits if not p.startswith('data/maps/'))
    scripts = sorted(p for p in plan.edits if p.startswith('data/maps/')
                     and p.endswith('/scripts.inc'))
    return '\n'.join(
        block('Overworlds renamed', [
            f'{n[len(GFX):]}  →  {plan.names[n][len(GFX):]}'
            for n in plan.overworlds if n in plan.names])
        + block('Maps updated', plan.maps)
        + block('Map scripts updated', scripts)
        + block('Left alone', plan.kept)
        + block('Picture and palette files renamed', [
            f"{a}  →  {b.rsplit('/', 1)[1]}" for a, b in plan.files])
        + block('Other files updated', code)
        + block('Game names changed', [
            f'{a}  →  {b}' for a, b in sorted(plan.names.items())])).strip()


class OverworldRenameDialog(QDialog):
    def __init__(self, root: str, gfx_const: str, all_consts: List[str],
                 staged: List[Rename], change_templates: bool, parent=None):
        super().__init__(parent)
        self._root = root
        self._const = gfx_const
        full = gfx_const[len(GFX):]
        # Reopened on a sprite that already has a rename waiting: edit that
        # one. The others stay as they are.
        self._mine = next((
            r for r in staged if full == r.old
            or (r.whole_set and full.startswith(r.old + '_'))), None)
        self._others = [r for r in staged if r is not self._mine]
        self._cancelled = False
        self.setWindowTitle('Rename Overworld')
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.scope = QComboBox()
        self.scope.wheelEvent = lambda e: e.ignore()
        self.scope.addItem(f'Only {full}', (full, False))
        for stem, members in set_choices(gfx_const, all_consts):
            self.scope.addItem(
                f'The whole {stem} set ({len(members)} overworlds)',
                (stem, True))
        form.addRow('Rename:', self.scope)
        self.name = QLineEdit()
        self.name.setMaxLength(40)
        form.addRow('New name:', self.name)
        lay.addLayout(form)
        self.hint = QLabel(
            'Creatures, trainers and dialogue with the same name are not '
            'touched. If Porymap is open, reload the project there after '
            'saving: it still has the old name.')
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.templates = QCheckBox()
        self.templates.setChecked(change_templates)
        self.templates.hide()
        lay.addWidget(self.templates)
        self.problem = QLabel('')
        self.problem.setWordWrap(True)
        self.problem.setStyleSheet('color: #ff8a80;')
        lay.addWidget(self.problem)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        lay.addWidget(self.preview, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText('Rename on Save')
        if self._mine is not None:
            undo = QPushButton('Cancel this rename')
            undo.clicked.connect(self._drop)
            buttons.addButton(undo, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        # Reading the whole project takes a second or two: wait for a pause
        # in the typing.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._check)
        if self._mine is not None:
            i = next((i for i in range(self.scope.count())
                      if tuple(self.scope.itemData(i))
                      == (self._mine.old, self._mine.whole_set)), 0)
            self.scope.setCurrentIndex(i)
            self.name.setText(self._mine.new)
        else:
            self.name.setText(full)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self.name.textChanged.connect(self._changed)
        self.name.selectAll()
        self._changed()

    def _scope_changed(self) -> None:
        self.name.setText(self.scope.currentData()[0])
        self.name.selectAll()
        self._changed()

    def _rename(self) -> Rename:
        old, whole = self.scope.currentData()
        return Rename(old, clean_name(self.name.text()), whole)

    def _changed(self) -> None:
        self.ok.setEnabled(False)
        self.problem.setText('')
        r = self._rename()
        if r.new == r.old:
            self._timer.stop()
            self.templates.hide()
            self.preview.setPlainText('Type a new name to see what changes.')
            return
        self.preview.setPlainText('Checking the project…')
        self._timer.start()

    def _check(self) -> None:
        self._timer.stop()
        try:
            plan = build_plan(self._root, [*self._others, self._rename()])
        except OSError as e:
            self.problem.setText(f'The project could not be read: {e}')
            return
        self.problem.setText('\n'.join(plan.problems))
        self.preview.setPlainText(describe(plan))
        self.templates.setText(
            f'Also update My Templates ({plan.template_places} place(s) use '
            'the old name)')
        self.templates.setVisible(bool(plan.template_places))
        self.ok.setEnabled(not plan.problems)

    def _accept(self) -> None:
        if self._timer.isActive():
            self._check()
        if self.ok.isEnabled():
            self.accept()

    def _drop(self) -> None:
        self._cancelled = True
        self.accept()

    def renames(self) -> List[Rename]:
        return list(self._others) if self._cancelled else [
            *self._others, self._rename()]

    def change_templates(self) -> bool:
        return self.templates.isChecked() and not self.templates.isHidden()
