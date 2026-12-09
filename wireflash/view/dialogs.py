"""Editor de componentes (conector o cable) para las librerias de archivos."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QGraphicsScene,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QAbstractItemView,
    QHeaderView,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from ..model import ASSEMBLY_FIELDS, Cable, Connector, Pin
from . import items, theme

# Campos fijos descriptivos que viven en la tabla de campos del editor:
# (atributo del modelo, etiqueta por defecto). El nombre es renombrable.
_FIELD_DEFS = [("sku", "SKU"), ("manufacturer", "Fabricante"),
               ("description", "Descripción")]

from ..model.library import CablePart, ComponentLibrary, Part, TerminalPart


class ProjectInfoDialog(QDialog):
    """Edita nombre, autor, versión y logo del proyecto (para el cajetín)."""

    def __init__(self, project, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Datos del proyecto")
        self.resize(440, 220)
        self.project = project
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(project.name)
        form.addRow("Nombre del proyecto", self.name)
        self.author = QLineEdit(project.author)
        form.addRow("Autor", self.author)
        self.version = QLineEdit(project.version)
        self.version.setPlaceholderText("p.ej. 1.0, Rev A")
        form.addRow("Versión", self.version)
        logo_row = QHBoxLayout()
        self.logo = QLineEdit(project.logo)
        self.logo.setPlaceholderText("ruta a logo (PNG/JPG) para el cajetín genérico")
        lbtn = QPushButton("Examinar…"); lbtn.clicked.connect(self._pick_logo)
        logo_row.addWidget(self.logo); logo_row.addWidget(lbtn)
        w = QWidget(); w.setLayout(logo_row)
        form.addRow("Logo", w)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _pick_logo(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Logo", "", "Imágenes (*.png *.jpg *.jpeg *.bmp *.svg)")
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
        self.setWindowTitle("Exportar PDF")
        self.resize(440, 220)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.size = QComboBox(); self.size.addItems(["A4", "A3", "A2", "A1"])
        # preseleccionar el tamaño/orientación de hoja ya configurados
        if page_name in ("A4", "A3", "A2", "A1"):
            self.size.setCurrentText(page_name)
        form.addRow("Tamaño de hoja", self.size)
        self.orient = QComboBox()
        self.orient.addItem("Vertical", False)
        self.orient.addItem("Horizontal", True)
        self.orient.setCurrentIndex(1 if landscape else 0)
        form.addRow("Orientación", self.orient)
        self.template = QComboBox()
        self.template.addItem("Genérica (marco + cajetín)", "generic")
        self.template.addItem("Plantilla SVG…", "svg")
        self.template.currentIndexChanged.connect(self._update)
        form.addRow("Plantilla", self.template)
        svg_row = QHBoxLayout()
        self.svg = QLineEdit(); self.svg.setPlaceholderText("ruta a plantilla .svg")
        sbtn = QPushButton("Examinar…"); sbtn.clicked.connect(self._pick_svg)
        svg_row.addWidget(self.svg); svg_row.addWidget(sbtn)
        self.svg_w = QWidget(); self.svg_w.setLayout(svg_row)
        form.addRow("Archivo SVG", self.svg_w)
        lay.addLayout(form)
        hint = QLabel("La plantilla SVG admite {{project}} {{assembly}} {{author}} "
                      "{{version}} {{date}} {{page}} {{pages}}.")
        hint.setWordWrap(True); hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._update()

    def _update(self):
        self.svg_w.setEnabled(self.template.currentData() == "svg")

    def _pick_svg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Plantilla SVG", "", "SVG (*.svg)")
        if path:
            self.svg.setText(path)

    def result_options(self) -> dict:
        return {
            "page_name": self.size.currentText(),
            "landscape": bool(self.orient.currentData()),
            "svg_path": (self.svg.text().strip()
                         if self.template.currentData() == "svg" else ""),
        }


class _ColorButton(QPushButton):
    """Botón-muestrario: enseña el color actual y abre el selector al pulsar.
    ``on_change`` se invoca en cada cambio (para refrescar la previsualización)."""

    def __init__(self, color: str, on_change=None, parent=None) -> None:
        super().__init__(parent)
        self._on_change = None
        self.setFixedSize(64, 22)
        self.set_color(color)
        self._on_change = on_change
        self.clicked.connect(self._pick)

    def set_color(self, color: str) -> None:
        self._color = QColor(color).name()
        self.setStyleSheet(f"background:{self._color}; "
                           "border:1px solid #808a93; border-radius:3px;")
        self.setToolTip(self._color)
        if self._on_change is not None:
            self._on_change()

    def color(self) -> str:
        return self._color

    def _pick(self) -> None:
        # OJO: el padre debe ser la VENTANA, no este botón: el botón lleva un
        # stylesheet con su color de fondo y el QColorDialog lo heredaría
        # (salía todo el diálogo pintado de ese color).
        c = QColorDialog.getColor(QColor(self._color), self.window(),
                                  "Elegir color")
        if c.isValid():
            self.set_color(c.name())


class _PalettePreview(QWidget):
    """Previsualización en vivo de la paleta en edición: pinta componentes de
    muestra (conector y cable) tal como se verían en el lienzo o en el PDF
    impreso, sin tocar la paleta activa de la app (la aplica solo durante el
    pintado y la restaura)."""

    def __init__(self, print_mode: bool, parent=None) -> None:
        super().__init__(parent)
        self._print = print_mode
        self._screen: dict = {}
        self._print_pal: dict = {}
        self.setMinimumSize(320, 260)
        self._scene = self._sample_scene()

    @staticmethod
    def _sample_scene() -> QGraphicsScene:
        from .items import CableItem, ConnectorItem
        sc = QGraphicsScene()
        conn = Connector(
            ref="X1", sku="MX-4P", part_number="CN-1001", terminal="TM-3001",
            pins=[Pin("1", "VCC"), Pin("2", "GND"),
                  Pin("3", "DATA", terminal="TM-3002"), Pin("4", terminal="-")])
        cab = Cable(ref="W1", part_number="CB-2001", length_mm=250,
                    conductor_colors=["RD", "BK", "WH"], x=230.0, y=6.0)
        # sin vista interactiva no hace falta quitar flags: solo se renderiza
        sc.addItem(ConnectorItem(conn))
        sc.addItem(CableItem(cab))
        return sc

    def set_palettes(self, screen: dict, print_: dict) -> None:
        self._screen, self._print_pal = screen, print_
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # fondo: hoja de papel en impresión; lienzo oscuro en pantalla
        p.fillRect(self.rect(), QColor("#fbfbf7" if self._print else "#0f1419"))
        old_screen, old_print = items.palette()
        old_mode = items.PRINT_MODE
        items.set_palette(self._screen, self._print_pal)
        items.set_print_mode(self._print)
        try:
            src = self._scene.itemsBoundingRect().adjusted(-8, -8, 8, 8)
            self._scene.render(p, QRectF(self.rect()).adjusted(6, 6, -6, -6),
                               src, Qt.KeepAspectRatio)
        finally:
            items.set_print_mode(old_mode)
            items.set_palette(old_screen, old_print)
        p.end()


class PreferencesDialog(QDialog):
    """Preferencias de la aplicación (estilo KiCad/FreeCAD): categorías a la
    izquierda y la página de opciones a la derecha. Reúne TODAS las opciones
    persistentes, agrupadas según para qué se usan. ``values`` entra con los
    valores actuales y ``result_values()`` devuelve los elegidos; ``on_apply``
    (opcional) se llama con esos valores al pulsar «Aplicar»."""

    def __init__(self, values: dict, on_apply=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferencias")
        self.resize(860, 580)
        self._v = values
        self._on_apply = on_apply

        lay = QVBoxLayout(self)
        split = QHBoxLayout()
        self._cats = QListWidget()
        self._cats.setFixedWidth(170)
        self._pages = QStackedWidget()
        split.addWidget(self._cats)
        split.addWidget(self._pages, 1)
        lay.addLayout(split, 1)

        self._add_page("General", self._page_general())
        self._add_page("Apariencia", self._page_appearance())
        self._add_page("Colores", self._page_colors())
        self._add_page("Impresión y exportación", self._page_pdf())
        self._add_page("Librerías", self._page_libraries())
        self._add_page("Atajos de teclado", self._page_shortcuts())
        self._cats.currentRowChanged.connect(self._pages.setCurrentIndex)
        self._cats.setCurrentRow(0)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel
                              | QDialogButtonBox.Apply)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Ok).setText("Aceptar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        apply_btn = bb.button(QDialogButtonBox.Apply)
        apply_btn.setText("Aplicar")
        apply_btn.clicked.connect(self._apply)
        lay.addWidget(bb)

    def _apply(self) -> None:
        """Aplica los valores sin cerrar el diálogo."""
        if self._on_apply is not None:
            self._on_apply(self.result_values())

    def _add_page(self, title: str, page: QWidget) -> None:
        self._cats.addItem(QListWidgetItem(title))
        self._pages.addWidget(page)

    def show_page(self, title: str) -> None:
        """Abre el diálogo directamente en la categoría indicada."""
        for i in range(self._cats.count()):
            if self._cats.item(i).text() == title:
                self._cats.setCurrentRow(i)
                return

    @staticmethod
    def _hint(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True); lbl.setStyleSheet("color:#90a4ae;")
        return lbl

    # ----- página: General (fuente y autoguardado) --------------------
    def _page_general(self) -> QWidget:
        v = self._v
        page = QWidget(); lay = QVBoxLayout(page)

        grp = QGroupBox("Fuente del texto")
        gf = QFormLayout(grp)
        self.font_combo = QFontComboBox()
        self.font_combo.setEditable(False)   # droplist simple, sin campo de texto
        self.font_combo.setCurrentFont(
            QFont(v["font_family"] or v["sys_font_family"]))
        gf.addRow("Familia", self.font_combo)
        self.font_pt = QSpinBox()
        self.font_pt.setRange(theme.MIN_UI_PT, theme.MAX_UI_PT)
        self.font_pt.setSuffix(" pt")
        self.font_pt.setValue(v["font_pt"] or v["sys_font_pt"])
        gf.addRow("Tamaño", self.font_pt)
        # estado inicial del selector: si el usuario no lo toca y ya venía en
        # "fuente del sistema", se mantiene así (sin fijar una explícita)
        self._font_was_system = not (v["font_family"] or v["font_pt"])
        self._font_init = (self.font_combo.currentFont().family(),
                           self.font_pt.value())
        rst = QPushButton("Usar fuente del sistema")
        rst.clicked.connect(self._reset_font)
        gf.addRow("", rst)
        lay.addWidget(grp)
        lay.addWidget(self._hint(
            "La familia se aplica a toda la interfaz y también al texto del "
            "diagrama. El tamaño afecta a menús, paneles y diálogos (el texto "
            "del lienzo se controla con la escala de gráficos)."))

        agrp = QGroupBox("Autoguardado / recuperación")
        av = QVBoxLayout(agrp)
        self.autosave_cb = QCheckBox("Autoguardado (recuperación ante cuelgues)")
        self.autosave_cb.setChecked(v["autosave_enabled"])
        av.addWidget(self.autosave_cb)
        arow = QHBoxLayout()
        self.autosave_spin = QSpinBox()
        self.autosave_spin.setRange(theme.MIN_AUTOSAVE_MIN, theme.MAX_AUTOSAVE_MIN)
        self.autosave_spin.setSuffix(" min")
        self.autosave_spin.setValue(v["autosave_min"])
        arow.addWidget(QLabel("Guardar copia cada"))
        arow.addWidget(self.autosave_spin)
        arow.addStretch(1)
        av.addLayout(arow)
        self.autosave_cb.toggled.connect(self.autosave_spin.setEnabled)
        self.autosave_spin.setEnabled(v["autosave_enabled"])
        av.addWidget(self._hint(
            "Guarda una copia de recuperación en segundo plano. Si el programa "
            "se cierra por un cuelgue, al reabrir se ofrece restaurar."))
        lay.addWidget(agrp)
        lay.addStretch(1)
        return page

    def _reset_font(self) -> None:
        self.font_combo.setCurrentFont(QFont(self._v["sys_font_family"]))
        self.font_pt.setValue(self._v["sys_font_pt"])

    # ----- página: Apariencia (tema y escala) --------------------------
    def _page_appearance(self) -> QWidget:
        v = self._v
        page = QWidget(); lay = QVBoxLayout(page)

        grp = QGroupBox("Tema de la interfaz")
        gf = QFormLayout(grp)
        self.theme_combo = QComboBox()
        for name, spec in theme.THEMES.items():
            self.theme_combo.addItem(spec["label"], name)
        idx = self.theme_combo.findData(v["theme"])
        if idx >= 0:
            self.theme_combo.setCurrentIndex(idx)
        gf.addRow("Tema", self.theme_combo)
        lay.addWidget(grp)

        sgrp = QGroupBox("Lienzo")
        sf = QFormLayout(sgrp)
        row = QHBoxLayout()
        self.scale_slider = QSlider(Qt.Horizontal)
        self.scale_slider.setRange(int(theme.MIN_SCALE * 100),
                                   int(theme.MAX_SCALE * 100))
        self.scale_slider.setValue(v["scale_pct"])
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(int(theme.MIN_SCALE * 100),
                                 int(theme.MAX_SCALE * 100))
        self.scale_spin.setSuffix(" %")
        self.scale_spin.setSingleStep(5)
        self.scale_spin.setValue(v["scale_pct"])
        self.scale_slider.valueChanged.connect(self.scale_spin.setValue)
        self.scale_spin.valueChanged.connect(self.scale_slider.setValue)
        row.addWidget(self.scale_slider, 1)
        row.addWidget(self.scale_spin)
        sf.addRow("Escala de gráficos", _wrap(row))
        lay.addWidget(sgrp)
        lay.addWidget(self._hint(
            "La escala afecta a todo lo dibujado (conectores, cables, "
            "terminales). La hoja mantiene su tamaño físico: con una escala "
            "menor caben más componentes."))

        rgrp = QGroupBox("Reportes")
        rf = QFormLayout(rgrp)
        self.report_spin = QSpinBox()
        self.report_spin.setRange(theme.MIN_REPORT_PT, theme.MAX_REPORT_PT)
        self.report_spin.setSuffix(" pt")
        self.report_spin.setValue(v["report_pt"])
        rf.addRow("Texto de las tablas (BOM/corte/netlist)", self.report_spin)
        lay.addWidget(rgrp)
        lay.addStretch(1)
        return page

    # ----- página: Colores (paletas de pantalla e impresión) ----------
    def _page_colors(self) -> QWidget:
        page = QWidget(); lay = QVBoxLayout(page)
        tabs = QTabWidget()
        self.screen_btns: dict[str, _ColorButton] = {}
        self.print_btns: dict[str, _ColorButton] = {}
        self._pv_screen = _PalettePreview(print_mode=False)
        self._pv_print = _PalettePreview(print_mode=True)
        def_screen, def_print = theme.default_palettes()
        tabs.addTab(self._palette_tab(
            self._v["palette_screen"], def_screen, self.screen_btns,
            self._pv_screen), "Visualización")
        tabs.addTab(self._palette_tab(
            self._v["palette_print"], def_print, self.print_btns,
            self._pv_print), "Impresión (PDF)")
        lay.addWidget(tabs, 1)
        lay.addWidget(self._hint(
            "Colores por rol de los componentes del diagrama. «Visualización» "
            "se usa en el lienzo; «Impresión» al exportar/previsualizar el PDF. "
            "La muestra de la derecha se actualiza en vivo; con «Aplicar» se "
            "ve en el proyecto sin cerrar. El color de cada conector viene de "
            "su componente; el de los hilos, de su código de color."))
        self._refresh_previews()
        return page

    def _palette_tab(self, current: dict, defaults: dict, btns: dict,
                     preview: _PalettePreview) -> QWidget:
        tab = QWidget(); split = QHBoxLayout(tab)
        left = QVBoxLayout()
        inner = QWidget(); form = QFormLayout(inner)
        for key in defaults:
            btn = _ColorButton(current.get(key, defaults[key]),
                               on_change=self._refresh_previews)
            btns[key] = btn
            form.addRow(theme.PALETTE_LABELS[key], btn)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        left.addWidget(scroll, 1)
        row = QHBoxLayout()
        rst = QPushButton("Restablecer predeterminados")
        rst.clicked.connect(
            lambda: [b.set_color(defaults[k]) for k, b in btns.items()])
        row.addWidget(rst); row.addStretch(1)
        left.addLayout(row)
        split.addLayout(left, 1)
        pv = QVBoxLayout()
        pv.addWidget(QLabel("Muestra:"))
        pv.addWidget(preview, 1)
        split.addLayout(pv, 1)
        return tab

    def _refresh_previews(self) -> None:
        if not hasattr(self, "_pv_print"):
            return   # aún construyendo la página
        scr = {k: b.color() for k, b in self.screen_btns.items()}
        prn = {k: b.color() for k, b in self.print_btns.items()}
        self._pv_screen.set_palettes(scr, prn)
        self._pv_print.set_palettes(scr, prn)

    # ----- página: Impresión y exportación -----------------------------
    def _page_pdf(self) -> QWidget:
        v = self._v
        page = QWidget(); lay = QVBoxLayout(page)

        sgrp = QGroupBox("Hojas a incluir (PDF, SVG y vistas previas)")
        sv = QVBoxLayout(sgrp)
        self.include_bom_cb = QCheckBox(
            "BOM de compras (hoja inicial de lista de materiales)")
        self.include_bom_cb.setChecked(v.get("pdf_include_bom", True))
        sv.addWidget(self.include_bom_cb)
        self.include_cut_cb = QCheckBox("Tabla de corte (hilos y longitudes)")
        self.include_cut_cb.setChecked(v.get("pdf_include_cut", False))
        sv.addWidget(self.include_cut_cb)
        sv.addWidget(self._hint(
            "El diagrama se incluye siempre. Cada ensamblaje exporta sus "
            "hojas en este orden: BOM · tabla de corte · diagrama."))
        lay.addWidget(sgrp)

        grp = QGroupBox("Texto del PDF exportado")
        gf = QFormLayout(grp)
        self.pdf_bom_spin = QSpinBox()
        self.pdf_bom_spin.setRange(theme.MIN_PDF_BOM_PT, theme.MAX_PDF_BOM_PT)
        self.pdf_bom_spin.setSuffix(" pt")
        self.pdf_bom_spin.setValue(v["pdf_bom_pt"])
        gf.addRow("Tablas (BOM)", self.pdf_bom_spin)
        self.pdf_title_spin = QSpinBox()
        self.pdf_title_spin.setRange(theme.MIN_PDF_PCT, theme.MAX_PDF_PCT)
        self.pdf_title_spin.setSuffix(" %")
        self.pdf_title_spin.setSingleStep(10)
        self.pdf_title_spin.setValue(v["pdf_title_pct"])
        gf.addRow("Cajetín", self.pdf_title_spin)
        self.pdf_diagram_spin = QSpinBox()
        self.pdf_diagram_spin.setRange(theme.MIN_PDF_PCT, theme.MAX_PDF_PCT)
        self.pdf_diagram_spin.setSuffix(" %")
        self.pdf_diagram_spin.setSingleStep(10)
        self.pdf_diagram_spin.setValue(v["pdf_diagram_pct"])
        gf.addRow("Diagrama (conectores)", self.pdf_diagram_spin)
        lay.addWidget(grp)
        lay.addWidget(self._hint(
            "Afecta al PDF y a su vista previa. El diagrama se imprime tal "
            "cual la hoja del diseño (mismas posiciones y tamaños); el % "
            "actúa como zoom. Los colores de impresión se cambian en la "
            "categoría «Colores»."))
        lay.addStretch(1)
        return page

    # ----- página: Atajos de teclado ------------------------------------
    def _page_shortcuts(self) -> QWidget:
        page = QWidget(); lay = QVBoxLayout(page)
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Acción", "Atajo"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for name, seq in self._v.get("shortcuts", []):
            r = table.rowCount()
            table.insertRow(r)
            table.setItem(r, 0, QTableWidgetItem(name))
            table.setItem(r, 1, QTableWidgetItem(seq))
        table.resizeColumnsToContents()
        table.setSortingEnabled(True)
        table.sortItems(0)
        lay.addWidget(table, 1)
        lay.addWidget(self._hint(
            "Referencia de los comandos rápidos disponibles (por ahora no "
            "son editables). Los de una sola tecla actúan sobre el lienzo."))
        return page

    # ----- página: Librerías (rutas externas) --------------------------
    def _page_libraries(self) -> QWidget:
        v = self._v
        page = QWidget(); lay = QVBoxLayout(page)
        lay.addWidget(self._hint(
            "Las librerías de la carpeta estándar se cargan solas:\n"
            f"{v.get('libraries_root', '')}\n"
            "Aquí puedes añadir carpetas EXTERNAS adicionales (cada carpeta "
            "es una librería). Se recuerdan entre sesiones."))
        self.paths_list = QListWidget()
        for p in v["library_paths"]:
            self.paths_list.addItem(QListWidgetItem(p))
        lay.addWidget(self.paths_list, 1)
        row = QHBoxLayout()
        add = QPushButton("Añadir carpeta…"); add.clicked.connect(self._add_path)
        rem = QPushButton("Quitar seleccionada"); rem.clicked.connect(self._remove_path)
        row.addWidget(add); row.addWidget(rem); row.addStretch(1)
        lay.addLayout(row)
        return page

    def _add_path(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Carpeta de librería")
        if not d:
            return
        existing = {self.paths_list.item(i).text()
                    for i in range(self.paths_list.count())}
        if d not in existing:
            self.paths_list.addItem(QListWidgetItem(d))

    def _remove_path(self) -> None:
        for it in self.paths_list.selectedItems():
            self.paths_list.takeItem(self.paths_list.row(it))

    # ----- resultado ----------------------------------------------------
    def result_values(self) -> dict:
        family = self.font_combo.currentFont().family()
        pt = self.font_pt.value()
        # si coincide con la fuente del sistema (o venía en "sistema" y no se
        # tocó el selector), no se guarda una explícita
        if ((family == self._v["sys_font_family"]
                and pt == self._v["sys_font_pt"])
                or (self._font_was_system
                    and (family, pt) == self._font_init)):
            family, pt = "", 0
        return {
            "theme": self.theme_combo.currentData(),
            "font_family": family,
            "font_pt": pt,
            "scale_pct": self.scale_spin.value(),
            "report_pt": self.report_spin.value(),
            "autosave_enabled": self.autosave_cb.isChecked(),
            "autosave_min": self.autosave_spin.value(),
            "pdf_bom_pt": self.pdf_bom_spin.value(),
            "pdf_title_pct": self.pdf_title_spin.value(),
            "pdf_diagram_pct": self.pdf_diagram_spin.value(),
            "pdf_include_bom": self.include_bom_cb.isChecked(),
            "pdf_include_cut": self.include_cut_cb.isChecked(),
            "palette_screen": {k: b.color() for k, b in self.screen_btns.items()},
            "palette_print": {k: b.color() for k, b in self.print_btns.items()},
            "library_paths": [self.paths_list.item(i).text()
                              for i in range(self.paths_list.count())],
        }


class FieldTemplatesDialog(QDialog):
    """Campos generales del proyecto (estilo KiCad «field name templates»):
    nombres de campo que existen en TODOS los componentes colocados, vacíos
    por defecto. El valor se rellena por instancia en el panel Propiedades y
    puede usarse como columna del cajetín."""

    def __init__(self, fields: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Campos generales de componentes")
        self.resize(460, 360)
        self.renames: dict[str, str] = {}   # nombre_viejo -> nombre_nuevo
        lay = QVBoxLayout(self)

        info = QLabel(
            "Cada nombre de esta lista aparece como un campo (vacío por "
            "defecto) en TODOS los conectores y cables del proyecto, además "
            "de los campos que traiga cada componente de su librería. Se "
            "rellenan por instancia en Propiedades y sirven como columnas "
            "del cajetín.")
        info.setWordWrap(True); info.setStyleSheet("color:#90a4ae;")
        lay.addWidget(info)

        self.list = QListWidget()
        for name in fields:
            self.list.addItem(QListWidgetItem(name))
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        add = QPushButton("Añadir…"); add.clicked.connect(self._add)
        ren = QPushButton("Renombrar…"); ren.clicked.connect(self._rename)
        rem = QPushButton("Quitar"); rem.clicked.connect(self._remove)
        row.addWidget(add); row.addWidget(ren); row.addWidget(rem)
        row.addStretch(1)
        lay.addLayout(row)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Ok).setText("Aceptar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        lay.addWidget(bb)

    def _names(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def _ask_name(self, title: str, current: str = "") -> str:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(
            self, title, "Nombre del campo (p.ej. Nº de plano, Estación):",
            text=current)
        return text.strip() if ok else ""

    def _add(self) -> None:
        name = self._ask_name("Añadir campo general")
        if name and name not in self._names():
            self.list.addItem(QListWidgetItem(name))

    def _rename(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        old = it.text()
        name = self._ask_name("Renombrar campo", old)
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
        self.setWindowTitle("Texto")
        self.resize(420, 300)
        lay = QVBoxLayout(self)

        self.text = QPlainTextEdit(textnote.text)
        self.text.setPlaceholderText("Texto de la anotación (admite varias líneas)")
        lay.addWidget(self.text, 1)

        form = QFormLayout()
        self.pt = QSpinBox()
        self.pt.setRange(4, 72)
        self.pt.setSuffix(" pt")
        self.pt.setValue(textnote.pt)
        form.addRow("Tamaño", self.pt)
        self.bold = QCheckBox("Negrita")
        self.bold.setChecked(textnote.bold)
        form.addRow("", self.bold)

        frow = QHBoxLayout()
        self.custom_font = QCheckBox("Fuente propia")
        self.custom_font.setChecked(bool(textnote.family))
        self.font_combo = QFontComboBox()
        self.font_combo.setEditable(False)
        if textnote.family:
            self.font_combo.setCurrentFont(QFont(textnote.family))
        self.font_combo.setEnabled(bool(textnote.family))
        self.custom_font.toggled.connect(self.font_combo.setEnabled)
        frow.addWidget(self.custom_font); frow.addWidget(self.font_combo, 1)
        form.addRow("Fuente", _wrap(frow))

        self.orient = QComboBox()
        self.orient.addItem("Horizontal", 0)
        self.orient.addItem("Vertical ↓ (90°)", 90)
        self.orient.addItem("Vertical ↑ (270°)", 270)
        idx = self.orient.findData(textnote.angle)
        self.orient.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("Orientación", self.orient)

        crow = QHBoxLayout()
        self.custom_color = QCheckBox("Color propio")
        self.custom_color.setChecked(bool(textnote.color))
        self.color_btn = _ColorButton(textnote.color or "#000000")
        self.color_btn.setEnabled(bool(textnote.color))
        self.custom_color.toggled.connect(self.color_btn.setEnabled)
        crow.addWidget(self.custom_color); crow.addWidget(self.color_btn)
        crow.addStretch(1)
        form.addRow("Color", _wrap(crow))
        lay.addLayout(form)

        hint = QLabel("Sin color propio, el texto usa el color de la paleta "
                      "(claro en pantalla, oscuro al imprimir); sin fuente "
                      "propia, la de la aplicación.")
        hint.setWordWrap(True); hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Ok).setText("Aceptar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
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


def _wrap(layout):
    w = QWidget()
    w.setLayout(layout)
    return w


class TerminalPickerDialog(QDialog):
    """Buscador para elegir terminales de la librería (multi-selección)."""

    def __init__(self, choices: list[tuple[str, str]],
                 preselected: set[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Seleccionar terminales compatibles")
        self.resize(440, 480)
        lay = QVBoxLayout(self)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por PN o descripción…")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)

        self.list = QListWidget()
        for pn, label in choices:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, pn)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if pn in preselected else Qt.Unchecked)
            self.list.addItem(it)
        lay.addWidget(self.list)

        hint = QLabel("Marca los terminales válidos para este conector.")
        hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(needle) and needle not in it.text().lower())

    def selected(self) -> list[str]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out


class ComponentEditorDialog(QDialog):
    """Crea/edita un conector o un cable y lo guarda en su propio JSON."""

    def __init__(self, libraries: list[ComponentLibrary], parent=None,
                 component=None, edit_library: ComponentLibrary | None = None) -> None:
        super().__init__(parent)
        self.editing = component is not None and edit_library is not None
        self.setWindowTitle("Editar componente" if self.editing
                            else "Nuevo componente")
        self.libraries = libraries
        self.original = component
        self.edit_library = edit_library
        self.resize(460, 440)
        self.saved_library: ComponentLibrary | None = None
        self.saved_component = None

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.type_combo = QComboBox()
        self.type_combo.addItem("Conector", "connector")
        self.type_combo.addItem("Cable", "cable")
        self.type_combo.addItem("Terminal", "terminal")
        if component is not None:
            self.type_combo.setCurrentIndex(
                {"connector": 0, "cable": 1, "terminal": 2}[component.kind])
            self.type_combo.setEnabled(False)
        self.type_combo.currentIndexChanged.connect(self._update_visibility)
        form.addRow("Tipo", self.type_combo)

        self.lib_combo = QComboBox()
        for lib in libraries:
            self.lib_combo.addItem(lib.name, lib)
        if self.editing:
            idx = self.lib_combo.findData(edit_library)
            if idx >= 0:
                self.lib_combo.setCurrentIndex(idx)
            self.lib_combo.setEnabled(False)
        form.addRow("Guardar en", self.lib_combo)

        self.pn = QLineEdit(getattr(component, "part_number", "") if component else "")
        form.addRow("Part number*", self.pn)
        self.cat = QLineEdit(getattr(component, "category", "") if component else "General")
        self.cat.setPlaceholderText('Usa "/" para subcategorías: Molex/MicroFit')
        form.addRow("Categoría", self.cat)

        img_row = QHBoxLayout()
        self.image = QLineEdit(getattr(component, "image", "") if component else "")
        self.image.setPlaceholderText("ruta a PNG/JPG (opcional)")
        ibtn = QPushButton("Examinar…"); ibtn.clicked.connect(self._pick_image)
        img_row.addWidget(self.image); img_row.addWidget(ibtn)
        form.addRow("Imagen", _wrap(img_row))

        # --- campos de conector ---
        color_row = QHBoxLayout()
        self.color = QLineEdit(getattr(component, "color", "#37474f")
                               if isinstance(component, Part) else "#37474f")
        cbtn = QPushButton("Color…"); cbtn.clicked.connect(self._pick_color)
        color_row.addWidget(self.color); color_row.addWidget(cbtn)
        self.color_row_w = _wrap(color_row)
        form.addRow("Color", self.color_row_w)
        self.pins = QLineEdit(
            " ".join(component.pins) if isinstance(component, Part) else "")
        self.pins.setPlaceholderText('Ej: "1 2 3 4"  o un número como "8"')
        self.pins_label = QLabel("Pines")
        form.addRow(self.pins_label, self.pins)
        # Terminales: SOLO se asocian desde la librería de terminales (no se
        # escribe texto libre). Lista de compatibles + un terminal por defecto
        # elegido entre esos compatibles.
        compat = getattr(component, "compatible_terminals", []) if isinstance(component, Part) else []
        self._compat: list[str] = list(compat)
        cur_term = getattr(component, "terminal", "") if isinstance(component, Part) else ""
        # un terminal por defecto preexistente se considera compatible
        if cur_term and cur_term not in self._compat:
            self._compat.append(cur_term)
        self._initial_term = cur_term
        self._term_desc = self._collect_terminal_descs()
        compat_box = QVBoxLayout(); compat_box.setContentsMargins(0, 0, 0, 0)
        self.compat_view = QListWidget()
        self.compat_view.setMaximumHeight(96)
        compat_box.addWidget(self.compat_view)
        cbtn_row = QHBoxLayout()
        add_btn = QPushButton("Agregar de la librería…")
        add_btn.clicked.connect(self._pick_terminals)
        del_btn = QPushButton("Quitar")
        del_btn.clicked.connect(self._remove_terminal)
        cbtn_row.addWidget(add_btn); cbtn_row.addWidget(del_btn); cbtn_row.addStretch(1)
        compat_box.addLayout(cbtn_row)
        self.compat_terms_w = _wrap(compat_box)
        self.compat_terms_label = QLabel("Terminales compatibles")
        form.addRow(self.compat_terms_label, self.compat_terms_w)
        # terminal por defecto del conector: combo restringido a los compatibles
        self.def_term = QComboBox()
        self.def_term.setToolTip("Terminal por defecto de todos los pines. Solo se "
                                 "puede elegir entre los terminales compatibles\n"
                                 "(agrégalos arriba desde la librería de terminales).")
        self.def_term_label = QLabel("Terminal por defecto")
        form.addRow(self.def_term_label, self.def_term)
        self._refresh_compat_view()
        self._refresh_default_term()

        # --- campos de cable ---
        self.ctype = QLineEdit(getattr(component, "cable_type", "")
                               if isinstance(component, CablePart) else "")
        self.ctype.setPlaceholderText("Ej: 4H 22AWG · 2+2AWG 120OHMS  (vacío = auto)")
        self.ctype_label = QLabel("Tipo")
        form.addRow(self.ctype_label, self.ctype)
        self.gauge = QLineEdit(getattr(component, "gauge", "22")
                               if isinstance(component, CablePart) else "22")
        self.gauge_label = QLabel("Calibre AWG")
        form.addRow(self.gauge_label, self.gauge)
        self.conductors = QLineEdit(
            " ".join(component.conductor_colors)
            if isinstance(component, CablePart) else "")
        self.conductors.setPlaceholderText("Códigos de color: RD BK WH GN …")
        self.cond_label = QLabel("Conductores")
        form.addRow(self.cond_label, self.conductors)

        # --- campos de terminal ---
        self.orient = QComboBox()
        self.orient.addItem("Horizontal (⟷)", "h")
        self.orient.addItem("Vertical (↕)", "v")
        if isinstance(component, TerminalPart):
            self.orient.setCurrentIndex(0 if component.orientation == "h" else 1)
        self.orient_label = QLabel("Orientación")
        form.addRow(self.orient_label, self.orient)

        # --- tabla de campos (estilo KiCad): nombre + valor editables ---
        # Filas fijas (SKU/Fabricante/Descripción): se puede renombrar su nombre
        # (se recuerda en field_labels) y editar su valor. Botón «+ Fila» agrega
        # parámetros personalizados. PN* y Categoría siguen como campos aparte
        # (son estructurales: identidad y agrupación del árbol).
        fbox = QVBoxLayout(); fbox.setContentsMargins(0, 0, 0, 0)
        self.fields_table = QTableWidget(0, 2)
        self.fields_table.setHorizontalHeaderLabels(["Campo", "Valor"])
        self.fields_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.fields_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.fields_table.verticalHeader().setVisible(False)
        self.fields_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.fields_table.setFixedHeight(160)
        fbox.addWidget(self.fields_table)
        frow = QHBoxLayout()
        addf = QPushButton("+ Fila"); addf.clicked.connect(lambda: self._add_field_row())
        delf = QPushButton("Quitar fila"); delf.clicked.connect(self._remove_field_row)
        frow.addWidget(addf); frow.addWidget(delf); frow.addStretch(1)
        fbox.addLayout(frow)
        self.fields_w = _wrap(fbox)
        form.addRow(QLabel("Campos\n(nombre / valor)"), self.fields_w)
        flabels = getattr(component, "field_labels", {}) if component else {}
        for key, deflabel in _FIELD_DEFS:
            name = flabels.get(key, deflabel)
            value = getattr(component, key, "") if component else ""
            self._add_field_row(name, value, key=key)
        for k, v in (getattr(component, "params", {}) or {}).items():
            self._add_field_row(k, str(v), key="")

        lay.addLayout(form)
        hint = QLabel("Colores válidos: BK RD BU GN YE WH OR VT GY BN PK")
        hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._on_save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._update_visibility()

    def _update_visibility(self):
        kind = self.type_combo.currentData()
        is_conn = kind == "connector"
        is_cable = kind == "cable"
        is_term = kind == "terminal"
        self.color_row_w.setVisible(is_conn)
        self.pins.setVisible(is_conn); self.pins_label.setVisible(is_conn)
        self.compat_terms_w.setVisible(is_conn); self.compat_terms_label.setVisible(is_conn)
        self.def_term.setVisible(is_conn); self.def_term_label.setVisible(is_conn)
        self.ctype.setVisible(is_cable); self.ctype_label.setVisible(is_cable)
        self.gauge.setVisible(is_cable); self.gauge_label.setVisible(is_cable)
        self.conductors.setVisible(is_cable)
        self.cond_label.setVisible(is_cable)
        self.orient.setVisible(is_term); self.orient_label.setVisible(is_term)
        # la tabla de campos (SKU/Fabricante/Descripción + personalizados) aplica
        # a todos los tipos, así que siempre visible.
        # al crear un terminal nuevo, sugiere su categoría propia
        if is_term and not self.editing and self.cat.text().strip() in ("", "General"):
            self.cat.setText("Terminales")
        elif is_cable and not self.editing and self.cat.text().strip() in ("", "Terminales"):
            self.cat.setText("Cables")
        elif is_conn and not self.editing and self.cat.text().strip() in ("", "Terminales", "Cables"):
            self.cat.setText("General")

    def _pick_color(self):
        col = QColorDialog.getColor()
        if col.isValid():
            self.color.setText(col.name())

    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar imagen", "",
            "Imágenes (*.png *.jpg *.jpeg *.bmp *.svg)")
        if path:
            self.image.setText(path)

    # ----- terminales compatibles ------------------------------------
    def _collect_terminal_descs(self) -> dict[str, str]:
        """Mapa PN -> descripción de los terminales en las librerías."""
        desc: dict[str, str] = {}
        for lib in self.libraries:
            for t in getattr(lib, "terminals", []):
                if t.part_number and t.part_number not in desc:
                    desc[t.part_number] = t.description
        return desc

    def _terminal_label(self, pn: str) -> str:
        d = self._term_desc.get(pn)
        if d is None:
            return f"{pn}  (fuera de librería)"
        return f"{pn} — {d}" if d else pn

    def _terminal_choices(self) -> list[tuple[str, str]]:
        return [(pn, self._terminal_label(pn))
                for pn in sorted(self._term_desc)]

    def _refresh_compat_view(self):
        self.compat_view.clear()
        for pn in self._compat:
            it = QListWidgetItem(self._terminal_label(pn))
            it.setData(Qt.UserRole, pn)
            self.compat_view.addItem(it)

    def _refresh_default_term(self):
        """Rellena el combo del terminal por defecto con los compatibles,
        conservando la selección actual si sigue siendo válida."""
        prev = (self.def_term.currentData() if self.def_term.count()
                else self._initial_term)
        self.def_term.blockSignals(True)
        self.def_term.clear()
        self.def_term.addItem("(ninguno)", "")
        for pn in self._compat:
            self.def_term.addItem(self._terminal_label(pn), pn)
        idx = self.def_term.findData(prev or "")
        self.def_term.setCurrentIndex(idx if idx >= 0 else 0)
        self.def_term.blockSignals(False)

    def _pick_terminals(self):
        choices = self._terminal_choices()
        # incluye PNs ya elegidos aunque no estén en la librería (legacy)
        known = {pn for pn, _ in choices}
        for pn in self._compat:
            if pn not in known:
                choices.append((pn, self._terminal_label(pn)))
        if not choices:
            QMessageBox.information(
                self, "Sin terminales",
                "No hay terminales en las librerías cargadas.\n"
                "Crea componentes de tipo «Terminal» y vuelve a intentarlo.")
            return
        dlg = TerminalPickerDialog(choices, set(self._compat), self)
        if dlg.exec():
            self._compat = dlg.selected()
            self._refresh_compat_view()
            self._refresh_default_term()

    def _remove_terminal(self):
        for it in self.compat_view.selectedItems():
            pn = it.data(Qt.UserRole)
            if pn in self._compat:
                self._compat.remove(pn)
        self._refresh_compat_view()
        self._refresh_default_term()

    def _parse_list(self, text: str) -> list[str]:
        raw = text.replace(",", " ").split()
        if len(raw) == 1 and raw[0].isdigit():
            return [str(i) for i in range(1, int(raw[0]) + 1)]
        return raw

    def _add_field_row(self, name: str = "", value: str = "", key: str = "") -> None:
        """Agrega una fila a la tabla de campos. ``key`` no vacío = campo fijo
        (sku/manufacturer/description), cuyo nombre es renombrable; vacío =
        parámetro personalizado (su nombre ES la clave)."""
        r = self.fields_table.rowCount()
        self.fields_table.insertRow(r)
        n_item = QTableWidgetItem(name)
        n_item.setData(Qt.UserRole, key)
        if key:
            f = n_item.font(); f.setBold(True); n_item.setFont(f)
        self.fields_table.setItem(r, 0, n_item)
        self.fields_table.setItem(r, 1, QTableWidgetItem(value))

    def _remove_field_row(self) -> None:
        rows = sorted({i.row() for i in self.fields_table.selectedItems()},
                      reverse=True)
        for r in rows:
            self.fields_table.removeRow(r)

    def _collect_fields(self):
        """Devuelve (builtin, params, field_labels) leyendo la tabla de campos."""
        builtin = {"sku": "", "manufacturer": "", "description": ""}
        params: dict = {}
        field_labels: dict = {}
        defmap = dict(_FIELD_DEFS)
        for r in range(self.fields_table.rowCount()):
            n_item = self.fields_table.item(r, 0)
            v_item = self.fields_table.item(r, 1)
            key = (n_item.data(Qt.UserRole) if n_item else "") or ""
            name = (n_item.text().strip() if n_item else "")
            val = (v_item.text().strip() if v_item else "")
            if key:                       # campo fijo: nombre renombrable
                builtin[key] = val
                if name and name != defmap.get(key):
                    field_labels[key] = name
            elif name:                    # parámetro personalizado
                params[name] = val
        return builtin, params, field_labels

    def _on_save(self):
        pn = self.pn.text().strip()
        if not pn:
            QMessageBox.warning(self, "Falta dato", "El part number es obligatorio.")
            return
        lib: ComponentLibrary = self.lib_combo.currentData()
        if lib is None:
            QMessageBox.warning(self, "Falta librería", "Selecciona una librería.")
            return
        # copia la imagen DENTRO de la librería (relativa, sin referencias externas)
        image = lib.import_image(self.image.text().strip())
        builtin, params, field_labels = self._collect_fields()
        common = dict(part_number=pn, sku=builtin["sku"],
                      manufacturer=builtin["manufacturer"],
                      description=builtin["description"],
                      category=self.cat.text().strip() or "General",
                      image=image)
        kind = self.type_combo.currentData()
        if kind == "connector":
            pins = self._parse_list(self.pins.text())
            if not pins:
                QMessageBox.warning(self, "Falta dato", "Indica al menos un pin.")
                return
            compat = list(self._compat)
            def_term = (self.def_term.currentData() or "").strip()
            comp = Part(color=self.color.text().strip() or "#37474f",
                        terminal=def_term,
                        terminal_desc=self._term_desc.get(def_term, ""),
                        compatible_terminals=compat,
                        pins=pins, params=params, field_labels=field_labels,
                        **common)
        elif kind == "terminal":
            common["category"] = self.cat.text().strip() or "Terminales"
            comp = TerminalPart(orientation=self.orient.currentData(),
                                params=params, field_labels=field_labels, **common)
        else:
            cond = self._parse_list(self.conductors.text())
            if not cond:
                QMessageBox.warning(self, "Falta dato", "Indica los conductores.")
                return
            comp = CablePart(cable_type=self.ctype.text().strip(),
                             gauge=self.gauge.text().strip() or "22",
                             conductor_colors=cond, params=params,
                             field_labels=field_labels, **common)
        if self.editing:
            lib.update_component(self.original, comp)
        elif comp.kind == "connector":
            lib.add_connector(comp)
        elif comp.kind == "terminal":
            lib.add_terminal(comp)
        else:
            lib.add_cable(comp)
        self.saved_library = lib
        self.saved_component = comp
        self.accept()


class AssemblyBlockDialog(QDialog):
    """Configura el cajetín de ensamblaje: título, columnas a incluir (campos de
    fábrica + parámetros personalizados), el nombre de cada columna (editable,
    estilo KiCad) y un comentario libre."""

    def __init__(self, note, options=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cajetín de ensamblaje")
        self.resize(460, 460)
        # opciones = lista de (clave, etiqueta_por_defecto)
        self._options = list(options) if options else list(ASSEMBLY_FIELDS)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit(note.title)
        form.addRow("Título", self.title)
        lay.addLayout(form)

        lay.addWidget(QLabel("Columnas (marca para incluir · edita el nombre "
                             "de la columna):"))
        self._checks: dict[str, QCheckBox] = {}
        self._labels: dict[str, tuple] = {}
        for key, deflabel in self._options:
            row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0)
            cb = QCheckBox(key); cb.setChecked(key in note.fields)
            le = QLineEdit(note.labels.get(key, deflabel))
            le.setPlaceholderText(deflabel)
            row.addWidget(cb, 1); row.addWidget(le, 1)
            self._checks[key] = cb
            self._labels[key] = (le, deflabel)
            holder = QWidget(); holder.setLayout(row)
            lay.addWidget(holder)

        lay.addWidget(QLabel("Comentarios:"))
        self.comment = QPlainTextEdit(note.comment)
        self.comment.setPlaceholderText("Notas de armado, observaciones, revisión…")
        lay.addWidget(self.comment)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._on_ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _on_ok(self):
        if not any(cb.isChecked() for cb in self._checks.values()):
            QMessageBox.warning(self, "Sin columnas",
                                "Selecciona al menos un campo para el cajetín.")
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
            "title": self.title.text().strip() or "Ensamblaje",
            "fields": fields,
            "labels": labels,
            "comment": self.comment.toPlainText(),
        }
