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
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _pick_logo(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Logo"), "",
            self.tr("Images (*.png *.jpg *.jpeg *.bmp *.svg)"))
        if path:
            self.logo.setText(path)

    def _save(self):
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
    """Campos generales del proyecto (estilo KiCad «field name templates»):
    nombres de campo que existen en TODOS los componentes colocados, vacíos
    por defecto. El valor se rellena por instancia en el panel Propiedades y
    puede usarse como columna del cajetín."""

    def __init__(self, fields: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("General component fields"))
        self.resize(460, 360)
        self.renames: dict[str, str] = {}   # nombre_viejo -> nombre_nuevo
        lay = QVBoxLayout(self)

        info = QLabel(self.tr(
            "Every name on this list appears as a field (empty by default) on "
            "ALL connectors and cables of the project, in addition to the "
            "fields each component brings from its library. They are filled "
            "per instance in Properties and can be used as title block "
            "columns."))
        info.setWordWrap(True); info.setStyleSheet("color:#90a4ae;")
        lay.addWidget(info)

        self.list = QListWidget()
        for name in fields:
            self.list.addItem(QListWidgetItem(name))
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        add = QPushButton(self.tr("Add…")); add.clicked.connect(self._add)
        ren = QPushButton(self.tr("Rename…")); ren.clicked.connect(self._rename)
        rem = QPushButton(self.tr("Remove")); rem.clicked.connect(self._remove)
        row.addWidget(add); row.addWidget(ren); row.addWidget(rem)
        row.addStretch(1)
        lay.addLayout(row)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _names(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def _ask_name(self, title: str, current: str = "") -> str:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(
            self, title,
            self.tr("Field name (e.g. Drawing no., Station):"),
            text=current)
        return text.strip() if ok else ""

    def _add(self) -> None:
        name = self._ask_name(self.tr("Add general field"))
        if name and name not in self._names():
            self.list.addItem(QListWidgetItem(name))

    def _rename(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        old = it.text()
        name = self._ask_name(self.tr("Rename field"), old)
        if not name or name == old or name in self._names():
            return
        it.setText(name)
        # encadena renombres previos (a->b, b->c => a->c)
        orig = next((k for k, v in self.renames.items() if v == old), old)
        self.renames[orig] = name

    def _remove(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def result_fields(self) -> list[str]:
        return self._names()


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
