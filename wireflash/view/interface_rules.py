"""Reglas de interfaces: qué interfaces se consideran equivalentes al buscar
pareja de un conector."""

from __future__ import annotations

import os
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QHBoxLayout, QLabel, QHeaderView, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)


class InterfaceRulesDialog(QDialog):
    """Tabla de interfaces de una librería: las excepciones a «misma
    interfaz y género opuesto» (interfaces equivalentes, o una hembra que
    recibe el macho de otra interfaz)."""

    COLS = 4

    def __init__(self, libraries, library=None, parent=None) -> None:
        super().__init__(parent)
        from ..model.compat import RULE_ACCEPTS, RULE_SAME
        self.setWindowTitle(self.tr("Interface table"))
        self.resize(760, 460)
        self.libraries = list(libraries)
        self._types = ((self.tr("is equivalent to"), RULE_SAME),
                       (self.tr("female accepts the male of"), RULE_ACCEPTS))
        self.known = sorted({c.interface for lib in self.libraries
                             for c in getattr(lib, "connectors", [])
                             if c.interface}, key=str.lower)
        v = QVBoxLayout(self)
        help_ = QLabel(self.tr(
            "Connectors with the same interface and opposite gender always "
            "plug together. Here go only the exceptions: two interfaces "
            "that are equivalent (e.g. two makers' series that intermate), "
            "or a female that also accepts the male of another interface "
            "(e.g. a 5-pole female that takes a 4-pole male)."))
        help_.setWordWrap(True)
        v.addWidget(help_)
        top = QHBoxLayout()
        top.addWidget(QLabel(self.tr("Library")))
        self.lib_combo = QComboBox()
        for lib in self.libraries:
            self.lib_combo.addItem(lib.name, lib)
        if library is not None:
            i = self.lib_combo.findData(library)
            if i >= 0:
                self.lib_combo.setCurrentIndex(i)
        top.addWidget(self.lib_combo, 1)
        v.addLayout(top)
        self.table = QTableWidget(0, self.COLS)
        self.table.setHorizontalHeaderLabels(
            [self.tr("Interface"), self.tr("Relation"), self.tr("Interface"),
             self.tr("Note")])
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        v.addWidget(self.table, 1)
        self.ro = QLabel()
        self.ro.setWordWrap(True)
        v.addWidget(self.ro)
        row = QHBoxLayout()
        self.add_btn = QPushButton(self.tr("Add rule"))
        self.add_btn.clicked.connect(lambda: self._add_row())
        self.del_btn = QPushButton(self.tr("Remove"))
        self.del_btn.clicked.connect(self._remove_row)
        row.addWidget(self.add_btn)
        row.addWidget(self.del_btn)
        row.addStretch(1)
        v.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_btn = bb.button(QDialogButtonBox.Save)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.lib_combo.currentIndexChanged.connect(self._load)
        self._load()

    def library(self):
        return self.lib_combo.currentData()

    def _writable(self, lib) -> bool:
        d = getattr(lib, "directory", "")
        target = os.path.join(d, "interfaces.json")
        if os.path.exists(target):
            return os.access(target, os.W_OK)
        return bool(d) and os.path.isdir(d) and os.access(d, os.W_OK)

    def _iface_combo(self, text: str) -> QComboBox:
        cb = QComboBox()
        cb.setEditable(True)
        cb.addItem("")
        cb.addItems(self.known)
        cb.setEditText(text)
        return cb

    def _add_row(self, rule=None) -> None:
        from ..model.compat import RULE_SAME
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setCellWidget(r, 0, self._iface_combo(
            rule.a if rule else ""))
        t = QComboBox()
        for label, val in self._types:
            t.addItem(label, val)
        t.setCurrentIndex(max(0, t.findData(rule.type if rule
                                            else RULE_SAME)))
        self.table.setCellWidget(r, 1, t)
        self.table.setCellWidget(r, 2, self._iface_combo(
            rule.b if rule else ""))
        self.table.setItem(r, 3, QTableWidgetItem(rule.note if rule else ""))

    def _remove_row(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def _load(self, *_) -> None:
        lib = self.library()
        self.table.setRowCount(0)
        for rule in getattr(lib, "interface_rules", []) or []:
            self._add_row(rule)
        for col, w in ((0, 170), (1, 220), (2, 170)):
            self.table.setColumnWidth(col, w)
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.Stretch)
        ok = self._writable(lib)
        for w in (self.table, self.add_btn, self.del_btn, self.save_btn):
            w.setEnabled(ok)
        others = [f"{r.a} → {r.b} ({lib2.name})" for lib2 in self.libraries
                  if lib2 is not lib
                  for r in getattr(lib2, "interface_rules", []) or []]
        text = "" if ok else self.tr(
            "This library is read-only: choose one of your libraries to add "
            "rules.") + " "
        if others:
            text += self.tr("Rules of the other libraries (also applied): "
                            "{0}").format("; ".join(others))
        self.ro.setText(text)

    def rules(self) -> list:
        from ..model.compat import InterfaceRule
        out = []
        for r in range(self.table.rowCount()):
            a = self.table.cellWidget(r, 0).currentText().strip()
            b = self.table.cellWidget(r, 2).currentText().strip()
            t = self.table.cellWidget(r, 1).currentData()
            it = self.table.item(r, 3)
            if a and b:
                out.append(InterfaceRule(a, b, t,
                                         it.text().strip() if it else ""))
        return out

    def _save(self) -> None:
        from ..model.compat import save_rules
        lib = self.library()
        rules = self.rules()
        try:
            save_rules(lib.directory, rules)
        except OSError as e:
            QMessageBox.warning(self, self.tr("Interface table"), str(e))
            return
        lib.interface_rules = rules
        self.accept()
