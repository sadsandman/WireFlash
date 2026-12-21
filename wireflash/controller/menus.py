"""Menús y barras de la ventana principal: la fila de modos y archivo, la barra
de cada modo y los menús Archivo, Edición, Colocar, Ensamblaje,
Inspeccionar, Librería, Ver, Preferencias y Ayuda.

Solo se usa mezclada en MainWindow, cuyo estado usa. Los textos se
traducen en el contexto "MainWindow"."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QSize, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QComboBox, QDockWidget, QLabel, QMenu, QToolBar,
                               QToolButton)
from ..crashlog import log
from ..model import fields, reports
from ..view import canvaskeys
from ..view import icons
from ..view import theme
from ..model import AWG_SIZES
from ..model.harness import WIRE_COLOR_CODES
from .modes import Mode


class MenusMixin:
    # ----- toolbar / menu --------------------------------------------
    def _build_toolbar(self) -> None:
        tb = QToolBar(QCoreApplication.translate("MainWindow", "Actions"))
        tb.setObjectName("main_toolbar")
        tb.setIconSize(QSize(20, 20))
        tb.setMovable(False)
        tb.setFloatable(False)
        # con su nombre al lado: así se sabe en qué modo se está
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        # modos Diagrama / Armado (excluyentes, como esquema/PCB en KiCad)
        self._mode_group = QActionGroup(self)
        self._mode_group.setExclusive(True)
        self.act_mode_diagram = QAction(icons.diagram_icon(),
                                        QCoreApplication.translate("MainWindow", "Diagram"), self)
        self.act_mode_diagram.setCheckable(True)
        self.act_mode_diagram.setShortcut("F6")
        self.act_mode_diagram.setToolTip(
            QCoreApplication.translate("MainWindow", "Diagram mode: full layout of the assembly (F6)"))
        self.act_mode_diagram.triggered.connect(lambda: self.set_mode(Mode.DIAGRAM))
        self.act_mode_build = QAction(icons.build_icon(),
                                      QCoreApplication.translate("MainWindow", "Build"), self)
        self.act_mode_build.setCheckable(True)
        self.act_mode_build.setShortcut("F7")
        self.act_mode_build.setToolTip(
            QCoreApplication.translate("MainWindow", "Build mode: one fabrication sheet per cable (F7)"))
        self.act_mode_build.triggered.connect(lambda: self.set_mode(Mode.BUILD))
        self.act_mode_crimp = QAction(icons.crimp_icon(),
                                      QCoreApplication.translate("MainWindow", "Crimping"), self)
        self.act_mode_crimp.setCheckable(True)
        self.act_mode_crimp.setShortcut("F8")
        self.act_mode_crimp.setToolTip(
            QCoreApplication.translate("MainWindow", "Crimping view: one sheet per jumper, with connector and "
                    "terminal images (F8)"))
        self.act_mode_crimp.triggered.connect(lambda: self.set_mode(Mode.CRIMP))
        self.act_mode_install = QAction(icons.install_icon(),
                                        QCoreApplication.translate("MainWindow", "Installation"), self)
        self.act_mode_install.setCheckable(True)
        self.act_mode_install.setShortcut("F5")
        self.act_mode_install.setToolTip(
            QCoreApplication.translate("MainWindow", "Installation mode: devices on the mounting plate of "
                    "an enclosure, wiring by steps (F5)"))
        self.act_mode_install.triggered.connect(lambda: self.set_mode(Mode.INSTALL))
        self.act_mode_system = QAction(icons.system_icon(),
                                       QCoreApplication.translate("MainWindow", "System"), self)
        self.act_mode_system.setCheckable(True)
        self.act_mode_system.setChecked(True)
        self.act_mode_system.setShortcut("F4")
        self.act_mode_system.setToolTip(
            QCoreApplication.translate("MainWindow", "System mode: enclosures, field devices and the cables "
                    "between them; start here and go down to each panel and "
                    "each cable (F4)"))
        self.act_mode_system.triggered.connect(lambda: self.set_mode(Mode.SYSTEM))
        # de arriba hacia abajo: esquema del sistema → plancha de cada caja
        # → ensamblaje de cada cable (diagrama, armado, crimpado)
        for a in (self.act_mode_system, self.act_mode_install,
                  self.act_mode_diagram, self.act_mode_build,
                  self.act_mode_crimp):
            self._mode_group.addAction(a)
            tb.addAction(a)
            # el modo activo resaltado como una pestaña
            w = tb.widgetForAction(a)
            if w is not None:
                w.setObjectName("mode_button")
        # archivo al extremo derecho, lejos de los modos
        tb.addWidget(theme.toolbar_spacer())
        # acciones principales con icono (estilo KiCad). Se irán agregando más
        # iconos conforme avance el proyecto.
        self._tb_action(tb, icons.new_icon(), QCoreApplication.translate("MainWindow", "New"), self.new_file,
                        QCoreApplication.translate("MainWindow", "New project"))
        self._tb_action(tb, icons.open_icon(), QCoreApplication.translate("MainWindow", "Open"), self.open_file,
                        QCoreApplication.translate("MainWindow", "Open project / harness"))
        self._tb_action(tb, icons.save_icon(), QCoreApplication.translate("MainWindow", "Save"), self.save_file,
                        QCoreApplication.translate("MainWindow", "Save project (Ctrl+S)"))
        # PDF y SVG en un solo botón con menú
        exp = QMenu(self)
        a = exp.addAction(icons.pdf_icon(), QCoreApplication.translate("MainWindow", "PDF…"),
                          lambda: self.export_view("pdf"))
        a.setToolTip(QCoreApplication.translate("MainWindow", "Export what this mode shows to PDF"))
        a = exp.addAction(icons.svg_icon(), QCoreApplication.translate("MainWindow", "SVG (vector)…"),
                          lambda: self.export_view("svg"))
        a.setToolTip(QCoreApplication.translate("MainWindow", "Export what this mode shows to SVG (vector)"))
        self._export_menu = exp
        btn = QToolButton()
        btn.setText(QCoreApplication.translate("MainWindow", "Export") + " ▾")
        btn.setStyleSheet("QToolButton::menu-indicator { image: none; "
                          "width: 0px; }")
        btn.setIcon(icons.pdf_icon())
        btn.setToolTip(QCoreApplication.translate("MainWindow", "Export what this mode shows (PDF or SVG)"))
        btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        btn.setPopupMode(QToolButton.InstantPopup)
        btn.setMenu(exp)
        self._export_btn = btn
        tb.addWidget(btn)
        # modos y archivo se ven siempre; lo que sigue es del diagrama y se
        # oculta en Sistema e Instalación (traen su propia barra)
        self.addToolBar(tb)
        self._main_tb = tb
        # segunda fila: la barra del modo activo, a todo el ancho
        self.addToolBarBreak()
        tb = QToolBar(QCoreApplication.translate("MainWindow", "Diagram"))
        tb.setObjectName("diagram_toolbar")
        theme.style_mode_toolbar(tb)
        self._tb_action(tb, icons.preview_icon(), QCoreApplication.translate("MainWindow", "Preview"),
                        self.toggle_preview,
                        QCoreApplication.translate("MainWindow", "PDF preview in side panel (Ctrl+P)"))
        tb.addSeparator()
        self._tb_action(tb, icons.text_icon(), QCoreApplication.translate("MainWindow", "Text"),
                        self.add_text_note,
                        QCoreApplication.translate("MainWindow", "Add free text (annotation on the sheet)"))
        tb.addSeparator()
        self._tb_action(tb, icons.sync_icon(), QCoreApplication.translate("MainWindow", "Update"),
                        self.update_from_libraries,
                        QCoreApplication.translate("MainWindow", "Update components from the libraries "
                                "(pins, images, catalog)"))
        tb.addSeparator()
        self._tb_action(tb, icons.flip_h_icon(), QCoreApplication.translate("MainWindow", "Flip H"),
                        self.flip_selected_h,
                        QCoreApplication.translate("MainWindow", "Flip selection left↔right (X key)"))
        self._tb_action(tb, icons.flip_v_icon(), QCoreApplication.translate("MainWindow", "Flip V"),
                        self.flip_selected_v,
                        QCoreApplication.translate("MainWindow", "Flip selection top↔bottom (Y key)"))
        self._tb_action(tb, icons.fit_icon(), QCoreApplication.translate("MainWindow", "Fit sheet"),
                        self.fit_page,
                        QCoreApplication.translate("MainWindow", "Fit the sheet in the view (Space)"))
        tb.addSeparator()
        tb.addWidget(QLabel(QCoreApplication.translate("MainWindow", " Loose wire — AWG: ")))
        self.gauge_combo = QComboBox(); self.gauge_combo.addItems(AWG_SIZES)
        self.gauge_combo.setCurrentText(self.scene.default_gauge)
        self.gauge_combo.currentTextChanged.connect(
            lambda v: setattr(self.scene, "default_gauge", v))
        tb.addWidget(self.gauge_combo)
        tb.addWidget(QLabel(QCoreApplication.translate("MainWindow", "  Color: ")))
        self.color_combo = QComboBox(); self.color_combo.addItems(WIRE_COLOR_CODES)
        self.color_combo.setCurrentText(self.scene.default_color)
        self.color_combo.currentTextChanged.connect(
            lambda v: setattr(self.scene, "default_color", v))
        tb.addWidget(self.color_combo)
        self.addToolBar(tb)
        self._diagram_tb = tb
        # Sistema e Instalación traen la suya: se sube a la misma fila
        self._mode_toolbars = {Mode.DIAGRAM: tb}
        for mode, w in ((Mode.SYSTEM, self.system_widget),
                        (Mode.INSTALL, self.install_widget)):
            self.addToolBar(w.toolbar)
            self._mode_toolbars[mode] = w.toolbar
        for t in [self._main_tb, *self._mode_toolbars.values()]:
            # no se ofrecen para ocultar con el clic derecho
            t.toggleViewAction().setVisible(False)
        self._show_mode_toolbar(self._mode())

    def _show_mode_toolbar(self, mode) -> None:
        for m, t in getattr(self, "_mode_toolbars", {}).items():
            t.setVisible(m == mode)

    def _tb_action(self, tb, icon, text, slot, tip):
        a = QAction(icon, text, self)
        a.setToolTip(tip)
        a.triggered.connect(slot)
        tb.addAction(a)
        return a

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&File"))
        self._act(m, QCoreApplication.translate("MainWindow", "New project"), QKeySequence.New, self.new_file)
        self._act(m, QCoreApplication.translate("MainWindow", "Open project / harness…"), QKeySequence.Open,
                  self.open_file)
        self._act(m, QCoreApplication.translate("MainWindow", "Save project"), QKeySequence.Save, self.save_file)
        self._act(m, QCoreApplication.translate("MainWindow", "Save project as…"), QKeySequence.SaveAs,
                  self.save_file_as)
        m.addSeparator()
        self._act(m, QCoreApplication.translate("MainWindow", "Project information and text variables…"),
                  None, self.edit_project_info)
        # configuración de hoja (documento/impresión)
        hoja = m.addMenu(QCoreApplication.translate("MainWindow", "Sheet setup"))
        self._frame_act = QAction(QCoreApplication.translate("MainWindow", "Show frame and title block"), self,
                                  checkable=True)
        self._frame_act.setChecked(self.show_frame)
        self._frame_act.triggered.connect(self._toggle_frame)
        hoja.addAction(self._frame_act); self.addAction(self._frame_act)
        hoja.addSeparator()
        smenu = hoja.addMenu(QCoreApplication.translate("MainWindow", "Size"))
        self._page_size_group = QActionGroup(self)
        self._page_size_group.setExclusive(True)
        for nm in ("A4", "A3", "A2", "A1"):
            a = QAction(nm, self, checkable=True)
            a.setChecked(nm == self.page_name)
            a.triggered.connect(lambda _=False, n=nm: self._set_page_size(n))
            self._page_size_group.addAction(a); smenu.addAction(a)
        omenu = hoja.addMenu(QCoreApplication.translate("MainWindow", "Orientation"))
        self._page_orient_group = QActionGroup(self)
        self._page_orient_group.setExclusive(True)
        for label, land in ((QCoreApplication.translate("MainWindow", "Portrait"), False),
                            (QCoreApplication.translate("MainWindow", "Landscape"), True)):
            a = QAction(label, self, checkable=True)
            a.setChecked(land == self.landscape)
            a.triggered.connect(lambda _=False, l=land: self._set_page_orient(l))
            self._page_orient_group.addAction(a); omenu.addAction(a)
        m.addSeparator()
        # exportar agrupado: PDF + SVG + CSV (las hojas incluidas se eligen
        # en Preferencias ▸ Impresión y exportación)
        ex = m.addMenu(QCoreApplication.translate("MainWindow", "Export"))
        pdf = ex.addMenu(QCoreApplication.translate("MainWindow", "PDF"))
        self._act(pdf, QCoreApplication.translate("MainWindow", "PDF preview (panel)…"), QKeySequence.Print,
                  self.toggle_preview)
        self._act(pdf, QCoreApplication.translate("MainWindow", "Print preview (dialog)…"), None,
                  self.preview_assembly_pdf)
        pdf.addSeparator()
        a = self._act(pdf, QCoreApplication.translate("MainWindow", "What this mode shows…"),
                      QKeySequence("Ctrl+Shift+P"),
                      lambda: self.export_view("pdf"))
        a.setWhatsThis(QCoreApplication.translate("MainWindow", "Export what this mode shows to PDF"))
        self._export_by_mode(pdf, "pdf")
        self._act(pdf, QCoreApplication.translate("MainWindow", "Current assembly…"), None,
                  self.export_assembly_pdf)
        self._act(pdf, QCoreApplication.translate("MainWindow", "Whole project…"), None, self.export_project_pdf)
        svg = ex.addMenu(QCoreApplication.translate("MainWindow", "SVG (vector)"))
        a = self._act(svg, QCoreApplication.translate("MainWindow", "What this mode shows…"),
                      QKeySequence("Ctrl+Shift+E"),
                      lambda: self.export_view("svg"))
        a.setWhatsThis(QCoreApplication.translate("MainWindow", "Export what this mode shows to SVG (vector)"))
        self._export_by_mode(svg, "svg")
        self._act(svg, QCoreApplication.translate("MainWindow", "Current assembly…"), None,
                  self.export_assembly_svg)
        self._act(svg, QCoreApplication.translate("MainWindow", "Whole project…"), None, self.export_project_svg)
        inst = ex.addMenu(QCoreApplication.translate("MainWindow", "Installation manual"))
        self._act(inst, QCoreApplication.translate("MainWindow", "Print preview…"), None,
                  self.preview_install_manual)
        self._act(inst, QCoreApplication.translate("MainWindow", "PDF…"), None, self.export_install_pdf)
        self._act(inst, QCoreApplication.translate("MainWindow", "SVG (vector)…"), None, self.export_install_svg)
        csv = ex.addMenu(QCoreApplication.translate("MainWindow", "CSV"))
        self._act(csv, QCoreApplication.translate("MainWindow", "Purchasing BOM (totals)…"), None,
                  lambda: self._export(lambda h: reports.purchase_bom_to_csv(
                      h, fields.templates(self.project)), "bom_compras"))
        self._act(csv, QCoreApplication.translate("MainWindow", "Assembly BOM (what goes with what)…"), None,
                  lambda: self._export(lambda h: reports.bom_to_csv(
                      h, fields.templates(self.project)), "bom_armado"))
        self._act(csv, QCoreApplication.translate("MainWindow", "Cut list…"), None,
                  lambda: self._export(reports.cut_list_to_csv, "cutlist"))
        self._act(csv, QCoreApplication.translate("MainWindow", "Netlist…"), None,
                  lambda: self._export(reports.netlist_to_csv, "netlist"))
        ex.addSeparator()
        self._act(ex, QCoreApplication.translate("MainWindow", "Print settings…"), None,
                  lambda: self.open_settings(page="pdf"))

        e = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Edit"))
        self._act(e, QCoreApplication.translate("MainWindow", "Undo"), QKeySequence.Undo, self.undo)
        a_redo = self._act(e, QCoreApplication.translate("MainWindow", "Redo"), QKeySequence.Redo, self.redo)
        a_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        e.addSeparator()
        # atajos acotados al lienzo para no pisar el copiar/pegar de los
        # campos de texto del panel de propiedades
        for text, seq, slot in (
                (QCoreApplication.translate("MainWindow", "Cut"), QKeySequence.Cut, self.cut_selection),
                (QCoreApplication.translate("MainWindow", "Copy"), QKeySequence.Copy, self.copy_selection),
                (QCoreApplication.translate("MainWindow", "Paste"), QKeySequence.Paste, self.paste_clipboard)):
            a = QAction(text, self)
            a.setShortcut(seq)
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.triggered.connect(slot)
            e.addAction(a)
            # cada lienzo (diagrama, sistema, instalación) los recibe
            for v in (self.view, self.system_widget.view,
                      self.install_widget.view):
                v.addAction(a)
        self._act(e, QCoreApplication.translate("MainWindow", "Duplicate selection (Ctrl+D)"), None,
                  self.duplicate_selection)
        self._act(e, QCoreApplication.translate("MainWindow", "Delete selection"), QKeySequence.Delete,
                  self.delete_selection)
        self._act(e, QCoreApplication.translate("MainWindow", "Select all (Ctrl+A)"), None,
                  self.canvas_select_all)
        # comandos de los lienzos (las teclas las atiende cada lienzo)
        e.addSeparator()
        self._act(e, QCoreApplication.translate("MainWindow", "Move (M)"), None, self.canvas_move)
        self._act(e, QCoreApplication.translate("MainWindow", "Rotate (R)"), None, self.canvas_rotate)
        self._diagram_edit_actions = [
            self._act(e, QCoreApplication.translate("MainWindow", "Flip horizontal (X)"), None,
                      self.flip_selected_h),
            self._act(e, QCoreApplication.translate("MainWindow", "Flip vertical (Y)"), None,
                      self.flip_selected_v)]
        e.addSeparator()
        alinear = e.addMenu(QCoreApplication.translate("MainWindow", "Align"))
        self._fill_align_menu(alinear, register_shortcut=True)
        e.addSeparator()
        self._act(e, QCoreApplication.translate("MainWindow", "Cancel connection (Esc)"), None,
                  lambda: self.scene.cancel_pending())

        # menú Colocar (estilo KiCad): lo que se agrega a la hoja
        col = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Place"))
        self._place_menu = col
        n0 = len(col.actions())
        self._act(col, QCoreApplication.translate("MainWindow", "Assembly title block…"), QKeySequence("Ctrl+B"),
                  self.add_assembly_note)
        self._act(col, QCoreApplication.translate("MainWindow", "Free text…"), QKeySequence("Ctrl+T"),
                  self.add_text_note)
        self._act(col, QCoreApplication.translate("MainWindow", "Splice (wire junction)"),
                  QKeySequence("Ctrl+J"), self.add_splice_node)

        # lo que Colocar trae en el Diagrama; en Sistema e Instalación se
        # cambia por las herramientas de ese modo (ver _fill_place_menu)
        self._diagram_place_actions = col.actions()[n0:]
        col.aboutToShow.connect(self._fill_place_menu)
        en = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Assembly"))
        self._assembly_menu = en
        self._act(en, QCoreApplication.translate("MainWindow", "New assembly"), QKeySequence("Ctrl+Shift+N"),
                  self.add_assembly)
        self._act(en, QCoreApplication.translate("MainWindow", "Rename assembly…"), None,
                  lambda: self.rename_assembly(self._active))
        self._act(en, QCoreApplication.translate("MainWindow", "Duplicate assembly"), None,
                  lambda: self.duplicate_assembly(self._active))
        self._act(en, QCoreApplication.translate("MainWindow", "Revisions…"), None, self.edit_revisions)
        en.addSeparator()
        self._act(en, QCoreApplication.translate("MainWindow", "Save current assembly…"), None,
                  self.save_current_assembly)
        self._act(en, QCoreApplication.translate("MainWindow", "Add from assembly library…"), None,
                  self.add_assembly_from_library)
        self._act(en, QCoreApplication.translate("MainWindow", "Save assembly to library…"), None,
                  lambda: self.save_assembly_to_library(self._active))
        en.addSeparator()
        self._act(en, QCoreApplication.translate("MainWindow", "Remove assembly from project"), None,
                  lambda: self.remove_assembly(self._active))

        insp = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Inspect"))
        self._act(insp, QCoreApplication.translate("MainWindow", "Design Rules Checker (DRC)…"),
                  QKeySequence("Ctrl+Shift+D"), self.open_drc)
        # Herramientas (como en KiCad): campos y sincronización con librerías
        tools = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Tools"))
        self._act(tools, QCoreApplication.translate("MainWindow", "Fields table…"), None,
                  self.open_fields_table)
        self._act(tools, QCoreApplication.translate("MainWindow", "Component fields…"), None,
                  self.edit_field_templates)
        tools.addSeparator()
        self._act(tools, QCoreApplication.translate("MainWindow", "Update components from libraries…"),
                  QKeySequence("Ctrl+F5"), self.update_from_libraries)
        self._act(tools, QCoreApplication.translate("MainWindow", "Package images into the project (portable)…"),
                  None, self.package_project_images)
        lib = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Library"))
        self._act(lib, QCoreApplication.translate("MainWindow", "Library manager…"), None,
                  lambda: self.open_settings(page="libraries"))
        lib.addSeparator()
        self._act(lib, QCoreApplication.translate("MainWindow", "New library…"), None, self.new_library)
        self._act(lib, QCoreApplication.translate("MainWindow", "Import library (folder)…"), None,
                  self.import_library)
        self._act(lib, QCoreApplication.translate("MainWindow", "Add library with nickname (table)…"), None,
                  self.add_library_with_nickname)
        self._act(lib, QCoreApplication.translate("MainWindow", "Save library table to the project…"), None,
                  self.save_library_table_to_project)
        lib.addSeparator()
        self._act(lib, QCoreApplication.translate("MainWindow", "New component…"), None,
                  self.open_component_editor)
        self._act(lib, QCoreApplication.translate("MainWindow", "New enclosure (SVG from Inkscape)…"), None,
                  self.open_enclosure_editor)
        self._act(lib, QCoreApplication.translate("MainWindow", "New field device (from an image)…"), None,
                  lambda: self.open_device_editor())
        lib.addSeparator()
        self._act(lib, QCoreApplication.translate("MainWindow", "Open libraries folder…"), None,
                  self.reveal_libraries_root)

        v = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&View"))
        v.addAction(self.act_mode_system)
        v.addAction(self.act_mode_install)
        v.addAction(self.act_mode_diagram)
        v.addAction(self.act_mode_build)
        v.addAction(self.act_mode_crimp)
        v.addSeparator()
        self._fit_page_action = self._act(
            v, QCoreApplication.translate("MainWindow", "Fit sheet in view (Space)"), None, self.fit_page)
        self._act(v, QCoreApplication.translate("MainWindow", "Fit view (Home)"), None,
                  lambda: self._canvas_call(canvaskeys.fit))
        self._act(v, QCoreApplication.translate("MainWindow", "Zoom in (F1)"), None,
                  lambda: self._canvas_call(canvaskeys.zoom, 1.25))
        self._act(v, QCoreApplication.translate("MainWindow", "Zoom out (F2)"), None,
                  lambda: self._canvas_call(canvaskeys.zoom, 1 / 1.25))
        v.addSeparator()
        panels = v.addMenu(QCoreApplication.translate("MainWindow", "Panels"))
        for d in (getattr(self, "_lib_dock", None),
                  getattr(self, "_tree_dock", None),
                  getattr(self, "_props_dock", None),
                  getattr(self, "_reports_dock", None),
                  getattr(self, "_preview_dock", None)):
            if d is not None:
                panels.addAction(d.toggleViewAction())
        for d in self.findChildren(QDockWidget):
            if d.toggleViewAction() not in panels.actions():
                panels.addAction(d.toggleViewAction())

        # menú de preferencias (estilo KiCad): todas las opciones en un solo
        # diálogo con categorías; el tema y demás ajustes viven ahí
        pr = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Preferences"))
        self._act(pr, QCoreApplication.translate("MainWindow", "Preferences…"), QKeySequence("Ctrl+,"),
                  lambda: self.open_settings())
        hp = self.menuBar().addMenu(QCoreApplication.translate("MainWindow", "&Help"))
        self._act(hp, QCoreApplication.translate("MainWindow", "Command palette…"), QKeySequence("Ctrl+Shift+A"),
                  self.open_command_palette)
        self._act(hp, QCoreApplication.translate("MainWindow", "Keyboard shortcuts…"), QKeySequence("Ctrl+F1"),
                  self.open_shortcuts)
        hp.addSeparator()
        self._act(hp, QCoreApplication.translate("MainWindow", "Open log folder"), None, self.open_log_folder)

    def _act(self, menu, text, shortcut, slot):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(shortcut)
        # se anota antes de ejecutarla: si se cae, queda cuál fue
        a.triggered.connect(lambda *_: log.info("Acción: %s", a.text()))
        a.triggered.connect(slot)
        menu.addAction(a); self.addAction(a)
        return a

    # ----- alinear / menú contextual del lienzo -----------------------
    def _fill_align_menu(self, menu, register_shortcut: bool = False) -> None:
        """Opciones de alineado (compartidas por Edición y el clic derecho).
        El atajo real solo se registra UNA vez (menú Edición); las copias del
        menú contextual lo muestran como texto para no duplicarlo."""
        if register_shortcut:
            self._act(menu, QCoreApplication.translate("MainWindow", "By connected pins (straight wires)"),
                      QKeySequence("Ctrl+L"), self.align_connected_nodes)
        else:
            menu.addAction(QCoreApplication.translate("MainWindow", "By connected pins (straight wires)")
                           + "\tCtrl+L")\
                .triggered.connect(self.align_connected_nodes)
        menu.addSeparator()
        for label, mode in ((QCoreApplication.translate("MainWindow", "Top edges"), "top"),
                            (QCoreApplication.translate("MainWindow", "Bottom edges"), "bottom"),
                            (QCoreApplication.translate("MainWindow", "Left edges"), "left"),
                            (QCoreApplication.translate("MainWindow", "Right edges"), "right"),
                            (QCoreApplication.translate("MainWindow", "Horizontal centers"), "vcenter"),
                            (QCoreApplication.translate("MainWindow", "Vertical centers"), "hcenter")):
            menu.addAction(label).triggered.connect(
                lambda _=False, m=mode: self.align_edge_nodes(m))
        menu.addSeparator()
        menu.addAction(QCoreApplication.translate("MainWindow", "Distribute horizontally")).triggered.connect(
            lambda: self.align_edge_nodes("hdist"))
        menu.addAction(QCoreApplication.translate("MainWindow", "Distribute vertically")).triggered.connect(
            lambda: self.align_edge_nodes("vdist"))

    def _fill_place_menu(self) -> None:
        """Colocar muestra las herramientas del modo en que se está."""
        menu = self._place_menu
        menu.clear()
        w = self._mode_widget()
        if w is not None:
            for a in w.tool_actions():
                if a is None:
                    menu.addSeparator()
                else:
                    menu.addAction(a)
        else:
            for a in self._diagram_place_actions:
                menu.addAction(a)
        menu.addSeparator()
        menu.addAction(self._lib_dock.toggleViewAction())
