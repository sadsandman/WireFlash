"""Barra de configuraciones y tabla de configuraciones (variantes de una
plancha o de un ensamblaje), compartidas por Instalación y Diagrama."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QToolButton, QVBoxLayout, QWidget,
)

from ..model import configs as C


class ConfigBar(QWidget):
    """Selector de la configuración activa con sus acciones.

    ``get_obj()`` da la plancha o el ensamblaje; ``selected_ids()`` los ids
    seleccionados en el lienzo; ``resolve(item, pn)`` los campos de la pieza
    que reemplaza a otra (o ValueError)."""

    changed = Signal()            # se cambió de configuración o se editó
    status = Signal(str)

    def __init__(self, get_obj, selected_ids, resolve=None, parent=None):
        super().__init__(parent)
        self._get_obj = get_obj
        self._selected_ids = selected_ids
        self.resolve = resolve
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(3)
        lay.addWidget(QLabel(self.tr("Configuration:")))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(150)
        self.combo.setToolTip(self.tr(
            "Active configuration (variant). Each one can suppress parts, "
            "replace part numbers, change cable lengths or the enclosure, "
            "and has its own part number"))
        self.combo.currentIndexChanged.connect(self._on_pick)
        lay.addWidget(self.combo)
        self.b_new = self._btn("+", self.tr(
            "New configuration (copy of the active one)"), self.new_config)
        self.b_ren = self._btn("✎", self.tr("Rename the configuration"),
                               self.rename_config)
        self.b_del = self._btn("−", self.tr("Delete the configuration"),
                               self.delete_config)
        self.b_sup = self._btn(self.tr("Suppress"), self.tr(
            "Suppress the selection in this configuration (it disappears "
            "from the drawing, the BOM and the PDF of this variant only)"),
            self.suppress_selection)
        self.b_all = self._btn(self.tr("Unsuppress all"), self.tr(
            "Bring back everything suppressed in this configuration"),
            self.unsuppress_all)
        self.b_tab = self._btn(self.tr("Table…"), self.tr(
            "Configuration table: one row per variant, one column per part "
            "(like a CAD design table); exports and imports CSV"),
            self.open_table)
        self.refresh()

    def _btn(self, text, tip, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setToolButtonStyle(Qt.ToolButtonTextOnly)
        b.clicked.connect(slot)
        self.layout().addWidget(b)
        return b

    # ----------------------------------------------------------------
    def obj(self):
        return self._get_obj()

    def default_name(self) -> str:
        return self.tr("Default")

    def refresh(self) -> None:
        o = self.obj()
        self.combo.blockSignals(True)
        self.combo.clear()
        has = o is not None and C.has_configs(o)
        if has:
            for c in o.configs:
                txt = f"{c.name}  ·  {c.part_number}" if c.part_number \
                    else c.name
                self.combo.addItem(txt, c.name)
            self.combo.setCurrentIndex(max(0, self.combo.findData(
                o.active_config)))
        else:
            self.combo.addItem(self.tr("(single — no variants)"), "")
        self.combo.setEnabled(has)
        self.combo.blockSignals(False)
        for b in (self.b_new, self.b_tab, self.b_sup):
            b.setEnabled(o is not None)
        for b in (self.b_ren, self.b_del, self.b_all):
            b.setEnabled(has)
        held = sum(len(v) for v in getattr(o, "_held", {}).values()) \
            if o is not None else 0
        self.b_all.setText(self.tr("Unsuppress all ({0})").format(held)
                           if held else self.tr("Unsuppress all"))

    def _emit(self) -> None:
        self.refresh()
        self.changed.emit()

    def _on_pick(self, _i: int) -> None:
        o = self.obj()
        name = self.combo.currentData()
        if o is None or not name or name == o.active_config:
            return
        C.apply(o, name)
        self.status.emit(self.tr("Configuration {0} active").format(name))
        self._emit()

    # ----------------------------------------------------------------
    def new_config(self) -> None:
        o = self.obj()
        if o is None:
            return
        n = len(o.configs) + (1 if o.configs else 2)
        name, ok = QInputDialog.getText(
            self, self.tr("New configuration"),
            self.tr("Name of the new configuration (it starts as a copy of "
                    "the active one):"),
            text=f"-{n - 1:02d}")
        if not ok or not name.strip():
            return
        c = C.add_config(o, name, self.default_name())
        self.status.emit(self.tr("Configuration {0} created").format(c.name))
        self._emit()

    def rename_config(self) -> None:
        o = self.obj()
        if o is None or not o.configs:
            return
        old = o.active_config
        name, ok = QInputDialog.getText(self, self.tr("Rename configuration"),
                                        self.tr("New name:"), text=old)
        if ok and not C.rename_config(o, old, name):
            QMessageBox.warning(self, self.tr("Rename configuration"),
                                self.tr("The name is empty or already used."))
        self._emit()

    def delete_config(self) -> None:
        o = self.obj()
        if o is None or not o.configs:
            return
        name = o.active_config
        last = len(o.configs) == 1
        msg = (self.tr("Delete configuration '{0}'? It is the only one: the "
                       "drawing goes back to a single variant with "
                       "everything in it.") if last else
               self.tr("Delete configuration '{0}'?")).format(name)
        if QMessageBox.question(self, self.tr("Delete configuration"),
                                msg) != QMessageBox.Yes:
            return
        C.remove_config(o, name)
        self._emit()

    def suppress_selection(self) -> None:
        o = self.obj()
        if o is None:
            return
        ids = [i for i in self._selected_ids() if i]
        if not ids:
            self.status.emit(self.tr("Select what to suppress first"))
            return
        if not o.configs:
            C.add_config(o, self.tr("Variant 1"), self.default_name())
            self.status.emit(self.tr(
                "Created configurations '{0}' (everything) and '{1}' "
                "(without the selection)").format(o.configs[0].name,
                                                  o.active_config))
        C.set_suppressed(o, ids, True)
        self._emit()

    def unsuppress_all(self) -> None:
        o = self.obj()
        cfg = C.active(o) if o is not None else None
        if cfg is None:
            return
        C.set_suppressed(o, list(cfg.suppressed), False)
        self._emit()

    def open_table(self) -> None:
        o = self.obj()
        if o is None:
            return
        dlg = ConfigTableDialog(o, self.resolve, self.default_name(), self)
        dlg.exec()
        self._emit()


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
                    shown = (C._fmt(C.base_value(o, col.item, col.field))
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
