"""Diálogo de preferencias (estilo KiCad): todas las opciones por categoría,
con vista previa de la paleta."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFontComboBox, QFormLayout,
                               QGraphicsScene, QGroupBox, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QAbstractItemView,
                               QPushButton, QScrollArea, QSlider, QSpinBox,
                               QStackedWidget, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)
from ..i18n import LANGUAGES, SYSTEM
from ..model import Cable, Connector, Pin
from . import items, theme
from .formwidgets import ColorButton, wrap_layout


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
        self.setWindowTitle(self.tr("Preferences"))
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

        self._page_keys: list[str] = []
        self._add_page("general", self.tr("General"), self._page_general())
        self._add_page("appearance", self.tr("Appearance"), self._page_appearance())
        self._add_page("colors", self.tr("Colors"), self._page_colors())
        self._add_page("pdf", self.tr("Printing and export"), self._page_pdf())
        self._add_page("libraries", self.tr("Libraries"), self._page_libraries())
        self._add_page("shortcuts", self.tr("Keyboard shortcuts"),
                       self._page_shortcuts())
        self._cats.currentRowChanged.connect(self._pages.setCurrentIndex)
        self._cats.setCurrentRow(0)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel
                              | QDialogButtonBox.Apply)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        apply_btn = bb.button(QDialogButtonBox.Apply)
        apply_btn.clicked.connect(self._apply)
        lay.addWidget(bb)

    def _apply(self) -> None:
        """Aplica los valores sin cerrar el diálogo."""
        if self._on_apply is not None:
            self._on_apply(self.result_values())

    def _add_page(self, key: str, title: str, page: QWidget) -> None:
        self._page_keys.append(key)
        self._cats.addItem(QListWidgetItem(title))
        self._pages.addWidget(page)

    def show_page(self, key: str) -> None:
        """Abre el diálogo directamente en la categoría indicada (por clave
        estable, independiente del idioma: "general", "pdf", "libraries"…)."""
        if key in self._page_keys:
            self._cats.setCurrentRow(self._page_keys.index(key))

    @staticmethod
    def _hint(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True); lbl.setStyleSheet("color:#90a4ae;")
        return lbl

    # ----- página: General (idioma, fuente y autoguardado) -------------
    def _page_general(self) -> QWidget:
        v = self._v
        page = QWidget(); lay = QVBoxLayout(page)

        lgrp = QGroupBox(self.tr("Language"))
        lf = QFormLayout(lgrp)
        self.lang_combo = QComboBox()
        self.lang_combo.addItem(self.tr("System default"), SYSTEM)
        for code, label in LANGUAGES.items():
            self.lang_combo.addItem(label, code)
        idx = self.lang_combo.findData(v.get("language", SYSTEM))
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        lf.addRow(self.tr("Interface language"), self.lang_combo)
        lay.addWidget(lgrp)
        lay.addWidget(self._hint(
            self.tr("The language change takes effect after restarting the "
                    "application.")))

        grp = QGroupBox(self.tr("Text font"))
        gf = QFormLayout(grp)
        self.font_combo = QFontComboBox()
        self.font_combo.setEditable(False)   # droplist simple, sin campo de texto
        self.font_combo.setCurrentFont(
            QFont(v["font_family"] or v["sys_font_family"]))
        gf.addRow(self.tr("Family"), self.font_combo)
        self.font_pt = QSpinBox()
        self.font_pt.setRange(theme.MIN_UI_PT, theme.MAX_UI_PT)
        self.font_pt.setSuffix(" pt")
        self.font_pt.setValue(v["font_pt"] or v["sys_font_pt"])
        gf.addRow(self.tr("Size"), self.font_pt)
        # estado inicial del selector: si el usuario no lo toca y ya venía en
        # "fuente del sistema", se mantiene así (sin fijar una explícita)
        self._font_was_system = not (v["font_family"] or v["font_pt"])
        self._font_init = (self.font_combo.currentFont().family(),
                           self.font_pt.value())
        rst = QPushButton(self.tr("Use system font"))
        rst.clicked.connect(self._reset_font)
        gf.addRow("", rst)
        lay.addWidget(grp)
        lay.addWidget(self._hint(
            self.tr("The family applies to the whole interface and also to the "
                    "diagram text. The size affects menus, panels and dialogs "
                    "(canvas text is controlled by the graphics scale).")))

        agrp = QGroupBox(self.tr("Autosave / recovery"))
        av = QVBoxLayout(agrp)
        self.autosave_cb = QCheckBox(self.tr("Autosave (crash recovery)"))
        self.autosave_cb.setChecked(v["autosave_enabled"])
        av.addWidget(self.autosave_cb)
        arow = QHBoxLayout()
        self.autosave_spin = QSpinBox()
        self.autosave_spin.setRange(theme.MIN_AUTOSAVE_MIN, theme.MAX_AUTOSAVE_MIN)
        self.autosave_spin.setSuffix(" min")
        self.autosave_spin.setValue(v["autosave_min"])
        arow.addWidget(QLabel(self.tr("Save a copy every")))
        arow.addWidget(self.autosave_spin)
        arow.addStretch(1)
        av.addLayout(arow)
        self.autosave_cb.toggled.connect(self.autosave_spin.setEnabled)
        self.autosave_spin.setEnabled(v["autosave_enabled"])
        av.addWidget(self._hint(
            self.tr("Saves a recovery copy in the background. If the program "
                    "closes after a crash, restoring it is offered on the next "
                    "start.")))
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

        grp = QGroupBox(self.tr("Interface theme"))
        gf = QFormLayout(grp)
        self.theme_combo = QComboBox()
        for name in theme.THEMES:
            self.theme_combo.addItem(theme.theme_label(name), name)
        idx = self.theme_combo.findData(v["theme"])
        if idx >= 0:
            self.theme_combo.setCurrentIndex(idx)
        gf.addRow(self.tr("Theme"), self.theme_combo)
        lay.addWidget(grp)

        sgrp = QGroupBox(self.tr("Canvas"))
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
        sf.addRow(self.tr("Graphics scale"), wrap_layout(row))
        lay.addWidget(sgrp)
        lay.addWidget(self._hint(
            self.tr("The scale affects everything drawn (connectors, wires, "
                    "terminals). The sheet keeps its physical size: with a "
                    "smaller scale more components fit.")))

        rgrp = QGroupBox(self.tr("Reports"))
        rf = QFormLayout(rgrp)
        self.report_spin = QSpinBox()
        self.report_spin.setRange(theme.MIN_REPORT_PT, theme.MAX_REPORT_PT)
        self.report_spin.setSuffix(" pt")
        self.report_spin.setValue(v["report_pt"])
        rf.addRow(self.tr("Table text (BOM/cut list/netlist)"), self.report_spin)
        lay.addWidget(rgrp)
        lay.addStretch(1)
        return page

    # ----- página: Colores (paletas de pantalla e impresión) ----------
    def _page_colors(self) -> QWidget:
        page = QWidget(); lay = QVBoxLayout(page)
        tabs = QTabWidget()
        self.screen_btns: dict[str, ColorButton] = {}
        self.print_btns: dict[str, ColorButton] = {}
        self._pv_screen = _PalettePreview(print_mode=False)
        self._pv_print = _PalettePreview(print_mode=True)
        def_screen, def_print = theme.default_palettes()
        tabs.addTab(self._palette_tab(
            self._v["palette_screen"], def_screen, self.screen_btns,
            self._pv_screen), self.tr("Display"))
        tabs.addTab(self._palette_tab(
            self._v["palette_print"], def_print, self.print_btns,
            self._pv_print), self.tr("Printing (PDF)"))
        lay.addWidget(tabs, 1)
        lay.addWidget(self._hint(
            self.tr("Per-role colors of the diagram components. “Display” is "
                    "used on the canvas; “Printing” when exporting/previewing "
                    "the PDF. The sample on the right updates live; “Apply” "
                    "shows it on the project without closing. Each connector's "
                    "color comes from its component; wire colors, from their "
                    "color code.")))
        self._refresh_previews()
        return page

    def _palette_tab(self, current: dict, defaults: dict, btns: dict,
                     preview: _PalettePreview) -> QWidget:
        tab = QWidget(); split = QHBoxLayout(tab)
        left = QVBoxLayout()
        inner = QWidget(); form = QFormLayout(inner)
        for key in defaults:
            btn = ColorButton(current.get(key, defaults[key]),
                               on_change=self._refresh_previews)
            btns[key] = btn
            form.addRow(theme.palette_label(key), btn)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        left.addWidget(scroll, 1)
        row = QHBoxLayout()
        rst = QPushButton(self.tr("Reset to defaults"))
        rst.clicked.connect(
            lambda: [b.set_color(defaults[k]) for k, b in btns.items()])
        row.addWidget(rst); row.addStretch(1)
        left.addLayout(row)
        split.addLayout(left, 1)
        pv = QVBoxLayout()
        pv.addWidget(QLabel(self.tr("Preview:")))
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

        sgrp = QGroupBox(self.tr("Sheets to include (PDF, SVG and previews)"))
        sv = QVBoxLayout(sgrp)
        self.include_bom_cb = QCheckBox(
            self.tr("Purchasing BOM (initial bill of materials sheet)"))
        self.include_bom_cb.setChecked(v.get("pdf_include_bom", True))
        sv.addWidget(self.include_bom_cb)
        self.include_cut_cb = QCheckBox(self.tr("Cut list (wires and lengths)"))
        self.include_cut_cb.setChecked(v.get("pdf_include_cut", False))
        sv.addWidget(self.include_cut_cb)
        self.include_build_cb = QCheckBox(
            self.tr("Build sheets (one per cable, from Build mode)"))
        self.include_build_cb.setChecked(v.get("pdf_include_build", False))
        sv.addWidget(self.include_build_cb)
        self.include_crimp_cb = QCheckBox(
            self.tr("Crimping sheets (one per jumper, from Crimping view)"))
        self.include_crimp_cb.setChecked(v.get("pdf_include_crimp", False))
        sv.addWidget(self.include_crimp_cb)
        sv.addWidget(self._hint(
            self.tr("The diagram is always included. Each assembly exports its "
                    "sheets in this order: BOM · cut list · diagram · build "
                    "sheets · crimping sheets.")))
        lay.addWidget(sgrp)

        grp = QGroupBox(self.tr("Exported PDF text"))
        gf = QFormLayout(grp)
        self.pdf_bom_spin = QSpinBox()
        self.pdf_bom_spin.setRange(theme.MIN_PDF_BOM_PT, theme.MAX_PDF_BOM_PT)
        self.pdf_bom_spin.setSuffix(" pt")
        self.pdf_bom_spin.setValue(v["pdf_bom_pt"])
        gf.addRow(self.tr("Tables (BOM)"), self.pdf_bom_spin)
        self.pdf_title_spin = QSpinBox()
        self.pdf_title_spin.setRange(theme.MIN_PDF_PCT, theme.MAX_PDF_PCT)
        self.pdf_title_spin.setSuffix(" %")
        self.pdf_title_spin.setSingleStep(10)
        self.pdf_title_spin.setValue(v["pdf_title_pct"])
        gf.addRow(self.tr("Title block"), self.pdf_title_spin)
        self.pdf_diagram_spin = QSpinBox()
        self.pdf_diagram_spin.setRange(theme.MIN_PDF_PCT, theme.MAX_PDF_PCT)
        self.pdf_diagram_spin.setSuffix(" %")
        self.pdf_diagram_spin.setSingleStep(10)
        self.pdf_diagram_spin.setValue(v["pdf_diagram_pct"])
        gf.addRow(self.tr("Diagram (connectors)"), self.pdf_diagram_spin)
        lay.addWidget(grp)
        lay.addWidget(self._hint(
            self.tr("Affects the PDF and its preview. The diagram prints "
                    "exactly as laid out on the design sheet (same positions "
                    "and sizes); the % acts as a zoom. Printing colors are "
                    "changed in the “Colors” category.")))
        lay.addStretch(1)
        return page

    # ----- página: Atajos de teclado ------------------------------------
    def _page_shortcuts(self) -> QWidget:
        page = QWidget(); lay = QVBoxLayout(page)
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels([self.tr("Action"), self.tr("Shortcut")])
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
            self.tr("Reference of the available quick commands (not editable "
                    "for now). Single-key ones act on the canvas.")))
        return page

    # ----- página: Librerías (rutas externas) --------------------------
    def _page_libraries(self) -> QWidget:
        v = self._v
        page = QWidget(); lay = QVBoxLayout(page)
        lay.addWidget(self._hint(
            self.tr("Libraries in the standard folder are loaded "
                    "automatically:\n{0}\nHere you can add extra EXTERNAL "
                    "folders (each folder is one library). They are remembered "
                    "between sessions.").format(v.get("libraries_root", ""))))
        self.paths_list = QListWidget()
        for p in v["library_paths"]:
            self.paths_list.addItem(QListWidgetItem(p))
        lay.addWidget(self.paths_list, 1)
        row = QHBoxLayout()
        add = QPushButton(self.tr("Add folder…"))
        add.clicked.connect(self._add_path)
        rem = QPushButton(self.tr("Remove selected"))
        rem.clicked.connect(self._remove_path)
        row.addWidget(add); row.addWidget(rem); row.addStretch(1)
        lay.addLayout(row)
        return page

    def _add_path(self) -> None:
        d = QFileDialog.getExistingDirectory(self, self.tr("Library folder"))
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
            "language": self.lang_combo.currentData(),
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
            "pdf_include_build": self.include_build_cb.isChecked(),
            "pdf_include_crimp": self.include_crimp_cb.isChecked(),
            "palette_screen": {k: b.color() for k, b in self.screen_btns.items()},
            "palette_print": {k: b.color() for k, b in self.print_btns.items()},
            "library_paths": [self.paths_list.item(i).text()
                              for i in range(self.paths_list.count())],
        }
