"""Tabla de campos: edición en masa de los campos de usuario (precio,
proveedor…), como la «Symbol Fields Table» de KiCad.

Fuentes: el proyecto (conectores y cables colocados, de todos los
ensamblajes) o una librería (todas sus piezas). Se edita como una planilla:
se puede pegar un bloque copiado de una hoja de cálculo.
"""

from __future__ import annotations

import csv

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                               QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..model import fields

_KEY = "fields/global"
_EDIT = Qt.UserRole + 1       # True en las celdas de campo editables
_ORIG = Qt.UserRole + 2       # texto original (None = valores distintos)
_ROW = Qt.UserRole + 3        # índice de la fila de datos


def load_global_templates() -> list[str]:
    v = QSettings("WireFlash", "WireFlash").value(_KEY, [])
    if isinstance(v, str):
        v = [v]
    names = [str(x) for x in (v or [])]
    fields.set_global_templates(names)
    return fields.global_templates()


def save_global_templates(names) -> None:
    fields.set_global_templates(names)
    QSettings("WireFlash", "WireFlash").setValue(
        _KEY, fields.global_templates())


def kind_label(kind: str) -> str:
    return {"connector": QCoreApplication.translate("FieldsTable",
                                                    "Connector"),
            "cable": QCoreApplication.translate("FieldsTable", "Cable"),
            "terminal": QCoreApplication.translate("FieldsTable",
                                                   "Terminal"),
            "backshell": QCoreApplication.translate("FieldsTable",
                                                    "Backshell"),
            "enclosure": QCoreApplication.translate("FieldsTable",
                                                    "Enclosure"),
            "fielddevice": QCoreApplication.translate("FieldsTable",
                                                      "Field device"),
            }.get(kind, kind)


class _Row:
    """Una fila: uno o varios componentes (agrupados por número de parte)
    con sus columnas fijas."""

    def __init__(self, kind: str, comps: list, fixed: list[str]) -> None:
        self.kind = kind
        self.comps = comps
        self.fixed = fixed

    @property
    def pn(self) -> str:
        return getattr(self.comps[0], "part_number", "") or ""

    def value(self, name: str):
        """Valor común, o None si los componentes difieren."""
        vals = {fields.value(c, name) for c in self.comps}
        return vals.pop() if len(vals) == 1 else None


class FieldsTableDialog(QDialog):
    """``applied`` se emite tras escribir cambios en el proyecto (para
    refrescar vistas, reportes y deshacer)."""

    applied = Signal()

    def __init__(self, project, libraries, read_only_libs=(),
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Fields table"))
        self.resize(1100, 620)
        self.project = project
        self.libraries = list(libraries)
        self.read_only = set(read_only_libs)
        self._rows: list[_Row] = []
        self._names: list[str] = []
        self._fixed_n = 0
        self._dirty = False
        self._loading = False
        self._shown = None            # librería de las filas (None = proyecto)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(self.tr("Show:")))
        self.source = QComboBox()
        self.source.addItem(self.tr("Project (placed components)"), None)
        for lib in self.libraries:
            label = self.tr("Library: {0}").format(lib.name)
            if lib.name in self.read_only:
                label += " " + self.tr("(factory, read only)")
            self.source.addItem(label, lib)
        top.addWidget(self.source, 1)
        self.group = QCheckBox(self.tr("Group by part number"))
        self.group.setChecked(True)
        top.addWidget(self.group)
        lay.addLayout(top)

        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#90a4ae;")
        lay.addWidget(self.note)

        self.table = QTableWidget()
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked
                                   | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Interactive)
        self.table.setSortingEnabled(False)
        self.table.installEventFilter(self)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.add_btn = QPushButton(self.tr("Add field…"))
        self.add_btn.clicked.connect(self._add_field)
        self.reset_btn = QPushButton(self.tr("Reset from library"))
        self.reset_btn.setToolTip(self.tr(
            "Puts back the library value in the selected cells."))
        self.reset_btn.clicked.connect(self._reset_selected)
        csv_btn = QPushButton(self.tr("Export CSV…"))
        csv_btn.clicked.connect(self._export_csv)
        for b in (self.add_btn, self.reset_btn, csv_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok
                                        | QDialogButtonBox.Apply
                                        | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._ok)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(
            self.apply)
        lay.addWidget(self.buttons)

        self.source.currentIndexChanged.connect(self._on_source)
        self.group.toggled.connect(self._on_group)
        self._prev_source = 0
        self._reload()

    # ----- fuente -----------------------------------------------------
    def _lib(self):
        """La fuente de las filas que se ven (no la del selector, que ya
        puede haber cambiado mientras se pregunta qué hacer con lo editado)."""
        return self._shown

    def _editable(self) -> bool:
        lib = self._lib()
        return lib is None or lib.name not in self.read_only

    def _on_source(self, _i) -> None:
        if not self._settle():
            self.source.blockSignals(True)
            self.source.setCurrentIndex(self._prev_source)
            self.source.blockSignals(False)
            return
        self._prev_source = self.source.currentIndex()
        self._reload()

    def _on_group(self, on: bool) -> None:
        if not self._settle():
            self.group.blockSignals(True)
            self.group.setChecked(not on)
            self.group.blockSignals(False)
            return
        self._reload()

    def reject(self) -> None:
        if self._settle():
            super().reject()

    def _settle(self) -> bool:
        """Con cambios sin aplicar pregunta qué hacer; False = cancelar."""
        if not self._dirty:
            return True
        ans = QMessageBox.question(
            self, self.windowTitle(),
            self.tr("Apply the changes made in this table?"),
            QMessageBox.Apply | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Apply)
        if ans == QMessageBox.Cancel:
            return False
        if ans == QMessageBox.Apply:
            self.apply()
        self._dirty = False
        return True

    def _collect(self) -> list[_Row]:
        lib = self._lib()
        rows: list[_Row] = []
        if lib is None:
            group = self.group.isChecked()
            seen: dict[tuple, _Row] = {}
            for h in self.project.assemblies:
                for kind, comps in (("connector", h.connectors),
                                    ("cable", h.cables)):
                    for c in sorted(comps, key=lambda x: x.ref):
                        pn = c.part_number or ""
                        if group and pn:
                            r = seen.get((kind, pn))
                            if r is not None:
                                r.comps.append(c)
                                r.fixed[1] += f", {c.ref}"
                                continue
                        r = _Row(kind, [c], [h.name or "", c.ref,
                                             kind_label(kind), pn,
                                             c.description or ""])
                        rows.append(r)
                        if group and pn:
                            seen[(kind, pn)] = r
        else:
            for kind, p in fields.library_parts(lib):
                rows.append(_Row(kind, [p], [kind_label(kind),
                                             p.part_number or "",
                                             p.description or ""]))
        return rows

    def _headers(self) -> list[str]:
        if self._lib() is None:
            return [self.tr("Assembly"), self.tr("Reference"),
                    self.tr("Type"), self.tr("Part number"),
                    self.tr("Description")]
        return [self.tr("Type"), self.tr("Part number"),
                self.tr("Description")]

    def _reload(self) -> None:
        self._shown = self.source.currentData()
        self._rows = self._collect()
        comps = [c for r in self._rows for c in r.comps]
        # plantillas + los agregados aquí + los que ya tengan las piezas
        self._names = fields.field_names(
            comps, fields.templates(self.project) + self._names)
        self._fill()
        lib = self._lib()
        self.group.setEnabled(lib is None)
        self.reset_btn.setEnabled(lib is None)
        self.add_btn.setEnabled(self._editable())
        if lib is None:
            self.note.setText(self.tr(
                "Values of this project. A cell in orange differs from the "
                "library value (shown in its tooltip). Paste a block copied "
                "from a spreadsheet with Ctrl+V."))
        elif not self._editable():
            self.note.setText(self.tr(
                "Factory libraries are read only. Copy the part into a "
                "library of yours to give it its own values, or set them "
                "per project."))
        else:
            self.note.setText(self.tr(
                "Values of the parts of this library: they are the default "
                "of every new placement. Saved in the library when applied."))

    def _fill(self) -> None:
        self._loading = True
        heads = self._headers()
        self._fixed_n = len(heads)
        t = self.table
        t.clear()
        t.setColumnCount(len(heads) + len(self._names))
        t.setHorizontalHeaderLabels(heads + self._names)
        t.setRowCount(len(self._rows))
        grey = QBrush(QColor("#90a4ae"))
        editable = self._editable()
        for i, r in enumerate(self._rows):
            for j, txt in enumerate(r.fixed):
                it = QTableWidgetItem(txt)
                it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                it.setForeground(grey)
                it.setData(_ROW, i)
                t.setItem(i, j, it)
            for k, name in enumerate(self._names):
                v = r.value(name)
                it = QTableWidgetItem("" if v is None else v)
                it.setData(_ROW, i)
                it.setData(_ORIG, v)
                it.setData(_EDIT, editable)
                if not editable:
                    it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                if v is None:
                    it.setText(self.tr("<various>"))
                    f = QFont(it.font()); f.setItalic(True); it.setFont(f)
                    it.setForeground(grey)
                t.setItem(i, self._fixed_n + k, it)
                self._mark_library(it, r, name)
        t.resizeColumnsToContents()
        for c in range(t.columnCount()):
            t.setColumnWidth(c, min(max(t.columnWidth(c), 70), 320))
        self._loading = False

    def _mark_library(self, it, r: _Row, name: str) -> None:
        """En el proyecto, marca las celdas que difieren de la librería."""
        if self._lib() is not None or it.data(_ORIG) is None:
            return
        lib = fields.library_part(r.kind, r.pn)
        if lib is None:
            return
        lv = fields.value(lib, name)
        if (it.text() or "") != lv:
            it.setForeground(QBrush(QColor("#ef6c00")))
            it.setToolTip(self.tr("Library: {0}").format(lv or "—"))
        else:
            it.setForeground(QBrush())
            it.setToolTip("")

    # ----- edición ----------------------------------------------------
    def _on_item_changed(self, it) -> None:
        if self._loading or not it.data(_EDIT):
            return
        self._dirty = True
        if it.data(_ORIG) is None and it.font().italic():
            self._loading = True
            f = QFont(it.font()); f.setItalic(False); it.setFont(f)
            it.setForeground(QBrush())
            self._loading = False
        col = it.column() - self._fixed_n
        if 0 <= col < len(self._names):
            self._loading = True
            self._mark_library(it, self._rows[it.data(_ROW)],
                               self._names[col])
            self._loading = False

    def _set_cell(self, row: int, col: int, text: str) -> None:
        it = self.table.item(row, col)
        if it is None or not it.data(_EDIT) or text == self.tr("<various>"):
            return
        it.setText(text)

    def eventFilter(self, obj, ev):
        if obj is self.table and ev.type() == QEvent.KeyPress \
                and self.table.state() != QAbstractItemView.EditingState:
            if ev.matches(QKeySequence.Paste):
                self._paste()
                return True
            if ev.matches(QKeySequence.Copy):
                self._copy()
                return True
            if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                for it in self.table.selectedItems():
                    if it.data(_EDIT):
                        it.setText("")
                return True
        return super().eventFilter(obj, ev)

    def _paste(self) -> None:
        text = QApplication.clipboard().text()
        if not text:
            return
        block = [line.split("\t") for line in text.rstrip("\n").split("\n")]
        sel = self.table.selectedRanges()
        cur = self.table.currentItem()
        r0 = cur.row() if cur else 0
        c0 = cur.column() if cur else self._fixed_n
        # un solo valor con varias celdas elegidas: se copia en todas
        if len(block) == 1 and len(block[0]) == 1 and sel:
            for rg in sel:
                for r in range(rg.topRow(), rg.bottomRow() + 1):
                    for c in range(rg.leftColumn(), rg.rightColumn() + 1):
                        self._set_cell(r, c, block[0][0].strip())
            return
        for dr, line in enumerate(block):
            for dc, val in enumerate(line):
                r, c = r0 + dr, c0 + dc
                if r < self.table.rowCount() and c < self.table.columnCount():
                    self._set_cell(r, c, val.strip())

    def _copy(self) -> None:
        sel = self.table.selectedRanges()
        if not sel:
            return
        rg = sel[0]
        lines = []
        for r in range(rg.topRow(), rg.bottomRow() + 1):
            cells = []
            for c in range(rg.leftColumn(), rg.rightColumn() + 1):
                it = self.table.item(r, c)
                cells.append(self._cell_text(it))
            lines.append("\t".join(cells))
        QApplication.clipboard().setText("\n".join(lines))

    def _various(self, it) -> bool:
        """Celda agrupada con valores distintos y sin tocar."""
        return it is not None and it.data(_ORIG) is None \
            and it.font().italic()

    def _cell_text(self, it) -> str:
        return "" if it is None or self._various(it) else it.text()

    def _add_field(self) -> None:
        name, ok = QInputDialog.getText(
            self, self.tr("Add field"),
            self.tr("Field name (e.g. Price, Supplier):"))
        name = name.strip() if ok else ""
        if not name or name in self._names:
            return
        self._names.append(name)
        col = self.table.columnCount()
        self._loading = True
        self.table.insertColumn(col)
        self.table.setHorizontalHeaderItem(col, QTableWidgetItem(name))
        for i in range(len(self._rows)):
            it = QTableWidgetItem("")
            it.setData(_ROW, i)
            it.setData(_ORIG, "")
            it.setData(_EDIT, True)
            self.table.setItem(i, col, it)
        self._loading = False
        self.table.setCurrentCell(0, col)

    def _reset_selected(self) -> None:
        for it in self.table.selectedItems():
            col = it.column() - self._fixed_n
            if col < 0 or not it.data(_EDIT):
                continue
            r = self._rows[it.data(_ROW)]
            lib = fields.library_part(r.kind, r.pn)
            if lib is not None:
                it.setText(fields.value(lib, self._names[col]))

    # ----- aplicar ----------------------------------------------------
    def changes(self) -> list[tuple[_Row, str, str]]:
        out = []
        for i, r in enumerate(self._rows):
            for k, name in enumerate(self._names):
                it = self.table.item(i, self._fixed_n + k)
                if it is None or not it.data(_EDIT):
                    continue
                orig = it.data(_ORIG)
                if self._various(it):
                    continue          # «varios» sin tocar
                # una celda «varios» editada cambia aunque quede vacía
                if orig is None or it.text() != orig:
                    out.append((r, name, it.text()))
        return out

    def apply(self) -> int:
        lib = self._lib()
        touched = set()
        n = 0
        for r, name, val in self.changes():
            for c in r.comps:
                if fields.set_value(c, name, val):
                    n += 1
                    touched.add(id(c))
        if lib is not None and touched:
            for _kind, p in fields.library_parts(lib):
                if id(p) in touched:
                    lib.save_component(p)
        self._dirty = False
        if n:
            if lib is None:
                self.applied.emit()
            self._fill()
        return n

    def _ok(self) -> None:
        self.apply()
        self.accept()

    # ----- exportar ---------------------------------------------------
    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Export CSV"), "campos.csv", "CSV (*.csv)")
        if not path:
            return
        t = self.table
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow([t.horizontalHeaderItem(c).text()
                        for c in range(t.columnCount())])
            for r in range(t.rowCount()):
                w.writerow([self._cell_text(t.item(r, c))
                            for c in range(t.columnCount())])
