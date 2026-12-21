"""Diálogos del proyecto y la hoja: datos del proyecto, exportar PDF,
plantillas de campos, notas de texto y cajetín del ensamblaje."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFontComboBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)
from ..model import ASSEMBLY_FIELDS
from .formwidgets import ColorButton, wrap_layout


class ProjectInfoDialog(QDialog):
    """Edita nombre, autor, versión y logo del proyecto (para el cajetín)."""

    def __init__(self, project, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Project information"))
        self.resize(440, 220)
        self.project = project
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(project.name)
        form.addRow(self.tr("Project name"), self.name)
        self.author = QLineEdit(project.author)
        form.addRow(self.tr("Author"), self.author)
        self.version = QLineEdit(project.version)
        self.version.setPlaceholderText(self.tr("e.g. 1.0, Rev A"))
        form.addRow(self.tr("Version"), self.version)
        logo_row = QHBoxLayout()
        self.logo = QLineEdit(project.logo)
        self.logo.setPlaceholderText(
            self.tr("path to a logo (PNG/JPG) for the generic title block"))
        lbtn = QPushButton(self.tr("Browse…")); lbtn.clicked.connect(self._pick_logo)
        logo_row.addWidget(self.logo); logo_row.addWidget(lbtn)
        w = QWidget(); w.setLayout(logo_row)
        form.addRow(self.tr("Logo"), w)
        lay.addLayout(form)

        # variables de texto (como en KiCad): ${NOMBRE} en notas y campos
        lay.addWidget(QLabel(self.tr(
            "<b>Text variables</b> — write ${NAME} in notes, title blocks "
            "and field values. Always available: ${PROJECT}, ${ASSEMBLY}, "
            "${AUTHOR}, ${VERSION}, ${DATE}, and ${X1:Field} for a field of "
            "component X1.")))
        lay.itemAt(lay.count() - 1).widget().setWordWrap(True)
        from PySide6.QtWidgets import QHeaderView, QTableWidget, \
            QTableWidgetItem
        self.vars = QTableWidget(0, 2)
        self.vars.setHorizontalHeaderLabels([self.tr("Name"),
                                             self.tr("Value")])
        self.vars.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch)
        self.vars.verticalHeader().setVisible(False)
        self._item = QTableWidgetItem
        for k, v in (getattr(project, "text_vars", None) or {}).items():
            self._add_var(k, v)
        lay.addWidget(self.vars, 1)
        vrow = QHBoxLayout()
        addv = QPushButton(self.tr("Add variable"))
        addv.clicked.connect(lambda: self._add_var("", "", edit=True))
        remv = QPushButton(self.tr("Remove"))
        remv.clicked.connect(self._remove_var)
        vrow.addWidget(addv); vrow.addWidget(remv); vrow.addStretch(1)
        lay.addLayout(vrow)
        self.resize(480, 420)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _pick_logo(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Logo"), "",
            self.tr("Images (*.png *.jpg *.jpeg *.bmp *.svg)"))
        if path:
            self.logo.setText(path)

    def _add_var(self, name: str, value: str, edit: bool = False) -> None:
        r = self.vars.rowCount()
        self.vars.insertRow(r)
        self.vars.setItem(r, 0, self._item(name))
        self.vars.setItem(r, 1, self._item(value))
        if edit:
            self.vars.setCurrentCell(r, 0)
            self.vars.editItem(self.vars.item(r, 0))

    def _remove_var(self) -> None:
        for r in sorted({i.row() for i in self.vars.selectedItems()},
                        reverse=True):
            self.vars.removeRow(r)

    def text_vars(self) -> dict:
        out = {}
        for r in range(self.vars.rowCount()):
            k = (self.vars.item(r, 0).text() if self.vars.item(r, 0)
                 else "").strip().strip("${}").strip()
            v = self.vars.item(r, 1).text() if self.vars.item(r, 1) else ""
            if k:
                out[k] = v
        return out

    def _save(self):
        self.project.text_vars = self.text_vars()
        if self.name.text().strip():
            self.project.name = self.name.text().strip()
        self.project.author = self.author.text().strip()
        self.project.version = self.version.text().strip()
        self.project.logo = self.logo.text().strip()
        self.accept()


class PdfExportDialog(QDialog):
    """Opciones de exportación a PDF: tamaño, orientación y plantilla."""

    def __init__(self, parent=None, page_name: str = "A4",
                 landscape: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Export PDF"))
        self.resize(440, 220)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.size = QComboBox(); self.size.addItems(["A4", "A3", "A2", "A1"])
        # preseleccionar el tamaño/orientación de hoja ya configurados
        if page_name in ("A4", "A3", "A2", "A1"):
            self.size.setCurrentText(page_name)
        form.addRow(self.tr("Page size"), self.size)
        self.orient = QComboBox()
        self.orient.addItem(self.tr("Portrait"), False)
        self.orient.addItem(self.tr("Landscape"), True)
        self.orient.setCurrentIndex(1 if landscape else 0)
        form.addRow(self.tr("Orientation"), self.orient)
        self.template = QComboBox()
        self.template.addItem(self.tr("Generic (frame + title block)"), "generic")
        self.template.addItem(self.tr("SVG template…"), "svg")
        self.template.currentIndexChanged.connect(self._update)
        form.addRow(self.tr("Template"), self.template)
        svg_row = QHBoxLayout()
        self.svg = QLineEdit()
        self.svg.setPlaceholderText(self.tr("path to an .svg template"))
        sbtn = QPushButton(self.tr("Browse…")); sbtn.clicked.connect(self._pick_svg)
        svg_row.addWidget(self.svg); svg_row.addWidget(sbtn)
        self.svg_w = QWidget(); self.svg_w.setLayout(svg_row)
        form.addRow(self.tr("SVG file"), self.svg_w)
        lay.addLayout(form)
        hint = QLabel(self.tr("The SVG template supports {{project}} {{assembly}} "
                              "{{author}} {{version}} {{date}} {{page}} {{pages}}."))
        hint.setWordWrap(True); hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._update()

    def _update(self):
        self.svg_w.setEnabled(self.template.currentData() == "svg")

    def _pick_svg(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("SVG template"), "", self.tr("SVG (*.svg)"))
        if path:
            self.svg.setText(path)

    def result_options(self) -> dict:
        return {
            "page_name": self.size.currentText(),
            "landscape": bool(self.orient.currentData()),
            "svg_path": (self.svg.text().strip()
                         if self.template.currentData() == "svg" else ""),
        }


class FieldTemplatesDialog(QDialog):
    """Campos de usuario de los componentes (estilo KiCad «field name
    templates»): nombres de campo que existen en TODOS los componentes,
    vacíos por defecto. Los **globales** valen para todos los proyectos y
    las librerías; los **del proyecto**, solo para este. El valor se
    rellena en Propiedades o en la tabla de campos, y puede usarse como
    columna del cajetín y de la lista de materiales."""

    def __init__(self, fields: list[str], parent=None,
                 global_fields: list[str] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Component fields"))
        self.resize(480, 400)
        self.renames: dict[str, str] = {}   # nombre_viejo -> nombre_nuevo
        self.global_renames: dict[str, str] = {}
        lay = QVBoxLayout(self)

        info = QLabel(self.tr(
            "Every name on these lists appears as a field (empty by default) "
            "on ALL components, in addition to the fields each component "
            "brings from its library. They are filled in Properties or in "
            "the fields table, and can be used as title block and bill of "
            "materials columns."))
        info.setWordWrap(True); info.setStyleSheet("color:#90a4ae;")
        lay.addWidget(info)

        from PySide6.QtWidgets import QTabWidget
        self.tabs = QTabWidget()
        self.list = self._page(fields, self.tr("This project"))
        self.global_list = self._page(
            global_fields or [], self.tr("All projects"))
        lay.addWidget(self.tabs, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _page(self, names: list[str], title: str) -> QListWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        lst = QListWidget()
        for name in names:
            lst.addItem(QListWidgetItem(name))
        v.addWidget(lst, 1)
        row = QHBoxLayout()
        add = QPushButton(self.tr("Add…"))
        add.clicked.connect(lambda: self._add(lst))
        ren = QPushButton(self.tr("Rename…"))
        ren.clicked.connect(lambda: self._rename(lst))
        rem = QPushButton(self.tr("Remove"))
        rem.clicked.connect(lambda: self._remove(lst))
        row.addWidget(add); row.addWidget(ren); row.addWidget(rem)
        row.addStretch(1)
        v.addLayout(row)
        self.tabs.addTab(w, title)
        return lst

    @staticmethod
    def _names_of(lst: QListWidget) -> list[str]:
        return [lst.item(i).text() for i in range(lst.count())]

    def _names(self) -> list[str]:
        return self._names_of(self.list)

    def _ask_name(self, title: str, current: str = "") -> str:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(
            self, title,
            self.tr("Field name (e.g. Drawing no., Station):"),
            text=current)
        return text.strip() if ok else ""

    def _taken(self) -> set[str]:
        """Nombres usados en cualquiera de las dos listas: un campo del
        proyecto no puede llamarse igual que uno global (y al revés)."""
        return set(self._names_of(self.list)) | set(
            self._names_of(self.global_list))

    def _add(self, lst: QListWidget | None = None) -> None:
        lst = lst if lst is not None else self.list
        name = self._ask_name(self.tr("Add general field"))
        if name and name not in self._taken():
            lst.addItem(QListWidgetItem(name))

    def _rename(self, lst: QListWidget | None = None) -> None:
        lst = lst if lst is not None else self.list
        it = lst.currentItem()
        if it is None:
            return
        old = it.text()
        name = self._ask_name(self.tr("Rename field"), old)
        if not name or name == old or name in self._taken():
            return
        it.setText(name)
        # encadena renombres previos (a->b, b->c => a->c)
        ren = self.global_renames if lst is self.global_list \
            else self.renames
        orig = next((k for k, v in ren.items() if v == old), old)
        ren[orig] = name

    def _remove(self, lst: QListWidget | None = None) -> None:
        lst = lst if lst is not None else self.list
        for it in lst.selectedItems():
            lst.takeItem(lst.row(it))

    def result_fields(self) -> list[str]:
        return self._names()

    def result_global(self) -> list[str]:
        return self._names_of(self.global_list)


class TextNoteDialog(QDialog):
    """Edición de una anotación de texto libre: contenido, tamaño, negrita y
    color opcional (sin color propio usa el de texto de la paleta)."""

    def __init__(self, textnote, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Text"))
        self.resize(420, 300)
        lay = QVBoxLayout(self)

        self.text = QPlainTextEdit(textnote.text)
        self.text.setPlaceholderText(
            self.tr("Annotation text (multiple lines allowed)"))
        lay.addWidget(self.text, 1)
        hint = QLabel(self.tr(
            "Variables: ${PROJECT}, ${ASSEMBLY}, ${DATE}, your own ones "
            "(Project information) and ${X1:Price} for a field of X1."))
        hint.setWordWrap(True); hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)

        form = QFormLayout()
        self.pt = QSpinBox()
        self.pt.setRange(4, 72)
        self.pt.setSuffix(" pt")
        self.pt.setValue(textnote.pt)
        form.addRow(self.tr("Size"), self.pt)
        self.bold = QCheckBox(self.tr("Bold"))
        self.bold.setChecked(textnote.bold)
        form.addRow("", self.bold)

        frow = QHBoxLayout()
        self.custom_font = QCheckBox(self.tr("Custom font"))
        self.custom_font.setChecked(bool(textnote.family))
        self.font_combo = QFontComboBox()
        self.font_combo.setEditable(False)
        if textnote.family:
            self.font_combo.setCurrentFont(QFont(textnote.family))
        self.font_combo.setEnabled(bool(textnote.family))
        self.custom_font.toggled.connect(self.font_combo.setEnabled)
        frow.addWidget(self.custom_font); frow.addWidget(self.font_combo, 1)
        form.addRow(self.tr("Font"), wrap_layout(frow))

        self.orient = QComboBox()
        self.orient.addItem(self.tr("Horizontal"), 0)
        self.orient.addItem(self.tr("Vertical ↓ (90°)"), 90)
        self.orient.addItem(self.tr("Vertical ↑ (270°)"), 270)
        idx = self.orient.findData(textnote.angle)
        self.orient.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow(self.tr("Orientation"), self.orient)

        crow = QHBoxLayout()
        self.custom_color = QCheckBox(self.tr("Custom color"))
        self.custom_color.setChecked(bool(textnote.color))
        self.color_btn = ColorButton(textnote.color or "#000000")
        self.color_btn.setEnabled(bool(textnote.color))
        self.custom_color.toggled.connect(self.color_btn.setEnabled)
        crow.addWidget(self.custom_color); crow.addWidget(self.color_btn)
        crow.addStretch(1)
        form.addRow(self.tr("Color"), wrap_layout(crow))
        lay.addLayout(form)

        hint = QLabel(self.tr("Without a custom color, the text uses the "
                              "palette color (light on screen, dark when "
                              "printing); without a custom font, the "
                              "application's."))
        hint.setWordWrap(True); hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def result_cfg(self) -> dict:
        return {
            "text": self.text.toPlainText(),
            "pt": self.pt.value(),
            "bold": self.bold.isChecked(),
            "family": (self.font_combo.currentFont().family()
                       if self.custom_font.isChecked() else ""),
            "angle": self.orient.currentData(),
            "color": self.color_btn.color() if self.custom_color.isChecked() else "",
        }


class AssemblyBlockDialog(QDialog):
    """Configura el cajetín de ensamblaje: título, columnas a incluir (campos de
    fábrica + parámetros personalizados), el nombre de cada columna (editable,
    estilo KiCad) y un comentario libre."""

    def __init__(self, note, options=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Assembly title block"))
        self.resize(460, 460)
        # opciones = lista de (clave, etiqueta_por_defecto)
        self._options = list(options) if options else list(ASSEMBLY_FIELDS)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit(note.title)
        form.addRow(self.tr("Title"), self.title)
        lay.addLayout(form)

        lay.addWidget(QLabel(self.tr("Columns (check to include · edit the "
                                     "column name):")))
        self._checks: dict[str, QCheckBox] = {}
        self._labels: dict[str, tuple] = {}
        for key, deflabel in self._options:
            # las etiquetas por defecto del modelo se muestran traducidas
            deflabel = QCoreApplication.translate("model", deflabel)
            row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0)
            cb = QCheckBox(key); cb.setChecked(key in note.fields)
            le = QLineEdit(note.labels.get(key, deflabel))
            le.setPlaceholderText(deflabel)
            row.addWidget(cb, 1); row.addWidget(le, 1)
            self._checks[key] = cb
            self._labels[key] = (le, deflabel)
            holder = QWidget(); holder.setLayout(row)
            lay.addWidget(holder)

        lay.addWidget(QLabel(self.tr("Comments:")))
        self.comment = QPlainTextEdit(note.comment)
        self.comment.setPlaceholderText(
            self.tr("Assembly notes, remarks, revision…"))
        lay.addWidget(self.comment)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._on_ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _on_ok(self):
        if not any(cb.isChecked() for cb in self._checks.values()):
            QMessageBox.warning(
                self, self.tr("No columns"),
                self.tr("Select at least one field for the title block."))
            return
        self.accept()

    def result_note(self) -> dict:
        fields = [k for k, _ in self._options if self._checks[k].isChecked()]
        labels: dict = {}
        for k, (le, deflabel) in self._labels.items():
            txt = le.text().strip()
            if txt and txt != deflabel:
                labels[k] = txt
        return {
            "title": self.title.text().strip() or self.tr("Assembly"),
            "fields": fields,
            "labels": labels,
            "comment": self.comment.toPlainText(),
        }
