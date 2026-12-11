"""Tabla de configuraciones (variantes de una plancha o de un ensamblaje),
compartida por Instalación y Diagrama."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..model import configs as C


# ===================================================================
#  tabla de configuraciones
# ===================================================================
class ConfigTableDialog(QDialog):
    def __init__(self, obj, resolve, default_name: str, parent=None):
        super().__init__(parent)
        self.obj = obj
        self.resolve = resolve
        self.default_name = default_name
        self.setWindowTitle(self.tr("Configuration table"))
        self.resize(900, 420)
        lay = QVBoxLayout(self)
        help_ = QLabel(self.tr(
            "One row per configuration. Untick a part to suppress it in that "
            "configuration; write another part number to replace it (it "
            "must be in the libraries), or another length for a cable. "
            "Empty = same as the common drawing."))
        help_.setWordWrap(True)
        lay.addWidget(help_)
        self.table = QTableWidget()
        self.table.itemChanged.connect(self._on_item)
        lay.addWidget(self.table, 1)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        for text, slot in ((self.tr("+ Configuration"), self._add),
                           (self.tr("Delete row"), self._del),
                           (self.tr("Activate row"), self._activate),
                           (self.tr("Export CSV…"), self._export),
                           (self.tr("Import CSV…"), self._import)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton(self.tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()

    def _titles(self, cols) -> list[str]:
        fixed = {"name": self.tr("Configuration"),
                 "part_number": self.tr("Part number"),
                 "description": self.tr("Description"),
                 "enclosure": self.tr("Enclosure")}
        return [fixed.get(c.key, c.title) for c in cols]

    def fill(self) -> None:
        o = self.obj
        if not o.configs:
            o.configs.append(C.Config(self.default_name))
            C.apply(o, self.default_name)
        self.cols = C.table_columns(o)
        t = self.table
        t.blockSignals(True)
        t.clear()
        t.setColumnCount(len(self.cols))
        t.setRowCount(len(o.configs))
        t.setHorizontalHeaderLabels(self._titles(self.cols))
        bold = QFont()
        bold.setBold(True)
        for r, cfg in enumerate(o.configs):
            for ci, col in enumerate(self.cols):
                txt = C.cell(o, cfg, col)
                if col.key == "enclosure":
                    t.setCellWidget(r, ci, self._encl_combo(cfg.name, txt))
                    continue
                if col.item is not None:
                    sup = txt == C.SUPPRESSED_CELL
                    shown = (C.fmt_value(C.base_value(o, col.item, col.field))
                             if sup else txt)
                    it = QTableWidgetItem(shown)
                    it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                    it.setCheckState(Qt.Unchecked if sup else Qt.Checked)
                    if sup:
                        it.setForeground(Qt.gray)
                    elif C.overridden(o, col.key, col.field, cfg.name):
                        it.setFont(bold)
                else:
                    it = QTableWidgetItem(txt)
                    if cfg.name == o.active_config and col.key == "name":
                        it.setFont(bold)
                        it.setText("▶ " + txt)
                it.setData(Qt.UserRole, (cfg.name, ci))
                t.setItem(r, ci, it)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        t.blockSignals(False)

    def _encl_combo(self, cfg_name: str, current: str) -> QComboBox:
        from ..model.install import panel_presets
        cb = QComboBox()
        for key, lbl, *_ in panel_presets():
            cb.addItem(lbl, key)
        i = cb.findData(current)
        if i < 0 and current:
            cb.addItem(current, current)
            i = cb.count() - 1
        cb.setCurrentIndex(max(0, i))
        col = next(c for c in self.cols if c.key == "enclosure")

        def pick(_i):
            self._write(cfg_name, col, cb.currentData() or "")
        cb.currentIndexChanged.connect(pick)
        return cb

    def _on_item(self, it: QTableWidgetItem) -> None:
        cfg_name, ci = it.data(Qt.UserRole) or (None, None)
        if cfg_name is None:
            return
        col = self.cols[ci]
        text = it.text().removeprefix("▶ ")
        if col.item is not None and it.checkState() == Qt.Unchecked:
            text = C.SUPPRESSED_CELL
        self._write(cfg_name, col, text)

    def _write(self, cfg_name, col, text) -> None:
        err = C.set_cell(self.obj, cfg_name, col, text, self.resolve)
        self.msg.setText(err)
        self.msg.setStyleSheet("color:#e57373;" if err else "")
        self.fill()

    def _row_config(self) -> str | None:
        r = self.table.currentRow()
        if 0 <= r < len(self.obj.configs):
            return self.obj.configs[r].name
        return None

    def _add(self) -> None:
        n = len(self.obj.configs)
        C.add_config(self.obj, f"-{n:02d}", self.default_name)
        self.fill()

    def _del(self) -> None:
        name = self._row_config()
        if name is not None:
            C.remove_config(self.obj, name)
            self.fill()

    def _activate(self) -> None:
        name = self._row_config()
        if name is not None:
            C.apply(self.obj, name)
            self.fill()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Export configuration table"),
            "configuraciones.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(C.to_csv(self.obj))
        self.msg.setStyleSheet("")
        self.msg.setText(self.tr("Exported: {0}").format(path))

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Import configuration table"), "",
            "CSV (*.csv)")
        if not path:
            return
        with open(path, encoding="utf-8-sig") as f:
            warn = C.from_csv(self.obj, f.read(), self.resolve,
                              self.default_name)
        self.fill()
        self.msg.setStyleSheet("color:#e57373;" if warn else "")
        self.msg.setText("\n".join(warn[:8]) if warn
                         else self.tr("Imported: {0}").format(path))
