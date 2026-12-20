"""Ficha de un backshell o capuchón de la librería."""

from __future__ import annotations

import re

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QLabel,
                               QLineEdit, QPlainTextEdit)

from ..model.library import (BackshellPart, ComponentLibrary,
                             connectors_for_backshell)


class BackshellDialog(QDialog):
    def __init__(self, libraries, parent=None, component=None, library=None,
                 new: bool = False) -> None:
        super().__init__(parent)
        self.original = None if new else component
        c = component or BackshellPart("")
        self._base = c
        self.setWindowTitle(self.tr("Backshell"))
        f = QFormLayout(self)
        self.lib_combo = QComboBox()
        for lib in libraries:
            self.lib_combo.addItem(lib.name, lib)
        own = next((lb for lb in libraries
                    if lb.name not in ComponentLibrary.builtin_names()), None)
        i = self.lib_combo.findData(library or own)
        self.lib_combo.setCurrentIndex(max(0, i))
        self.lib_combo.setEnabled(new)
        f.addRow(self.tr("Library"), self.lib_combo)
        self.pn = QLineEdit(c.part_number)
        f.addRow(self.tr("Part number"), self.pn)
        self.maker = QLineEdit(c.manufacturer)
        f.addRow(self.tr("Manufacturer"), self.maker)
        self.desc = QLineEdit(c.description)
        f.addRow(self.tr("Description"), self.desc)
        self.cat = QLineEdit(c.category)
        f.addRow(self.tr("Category"), self.cat)
        self.angle = QComboBox()
        self.angle.addItem(self.tr("Straight (180°)"), 180)
        self.angle.addItem(self.tr("Right angle (90°)"), 90)
        self.angle.setCurrentIndex(1 if c.angle == 90 else 0)
        f.addRow(self.tr("Cable exit"), self.angle)
        self.relief = QCheckBox(self.tr("Strain relief for jacketed cable"))
        self.relief.setChecked(c.strain_relief)
        f.addRow("", self.relief)
        self.tubing = QLineEdit(" ".join(f"{x:g}" for x in c.tubing_mm))
        self.tubing.setPlaceholderText("6 7.5 8.5 10")
        f.addRow(self.tr("Tubing sizes (mm)"), self.tubing)
        # en qué conectores calza lo dice cada conector (pestaña Contactos)
        users = [pn for pn in connectors_for_backshell(c.part_number,
                                                       libraries)
                 if pn not in c.over] if c.part_number else []
        self.fits = QLabel(", ".join(users) or self.tr("none yet"))
        self.fits.setWordWrap(True)
        self.fits.setToolTip(self.tr(
            "It is chosen in each connector: edit the connector, Contacts "
            "tab, Backshells."))
        f.addRow(self.tr("Connectors it fits"), self.fits)
        self.over = QPlainTextEdit("\n".join(c.over))
        self.over.setPlaceholderText(self.tr("One part number per line"))
        self.over.setToolTip(self.tr(
            "Only for adapters: the backshells they are mounted on"))
        f.addRow(self.tr("Backshells it mounts on"), self.over)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        self._ok = bb.button(QDialogButtonBox.Save)
        self.pn.textChanged.connect(self._check)
        self._check()
        f.addRow(bb)

    def _check(self, *_) -> None:
        self._ok.setEnabled(bool(self.pn.text().strip()))

    def result_part(self) -> BackshellPart:
        d = self._base.to_dict()
        d.update(
            part_number=self.pn.text().strip(),
            manufacturer=self.maker.text().strip(),
            description=self.desc.text().strip(),
            category=self.cat.text().strip() or "Backshells",
            angle=self.angle.currentData(),
            strain_relief=self.relief.isChecked(),
            tubing_mm=[float(x.replace(",", ".")) for x in re.findall(
                r"\d+(?:[.,]\d+)?", self.tubing.text())],
            over=[x.strip() for x in self.over.toPlainText().splitlines()
                  if x.strip()])
        if self.original is None:
            d["sku"] = ""
        return BackshellPart.from_dict(d)

    def _save(self) -> None:
        lib, part = self.lib_combo.currentData(), self.result_part()
        if self.original is not None:
            lib.update_component(self.original, part)
        else:
            lib.add_backshell(part)
        self.accept()
