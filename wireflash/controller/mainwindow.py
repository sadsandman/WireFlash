"""Ventana principal de WireFlash."""

from __future__ import annotations

import os

from PySide6.QtCore import (QCoreApplication, Qt, QTimer, QT_TRANSLATE_NOOP,
                            QUrl)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QIcon,
                           QKeySequence)
from PySide6.QtWidgets import (QApplication, QDockWidget, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import i18n
from ..crashlog import log, log_dir
from ..model import fields, reports, textvars
from ..view import fields_table, items
from ..view import theme
from ..view.buildsheet import BuildModeWidget
from ..view.crimpsheet import CrimpModeWidget
from ..view.installmode import InstallModeWidget
from ..view.systemmode import SystemModeWidget
from ..view.preferences import PreferencesDialog
from ..view.project_dialogs import AssemblyBlockDialog, TextNoteDialog
from ..model.library import (backshells_for, BUILTIN_PANEL_DEVICES,
                             ComponentLibrary, app_icon_path,
                             ensure_assemblies_root, ensure_libraries_root,
                             mates_of)
from ..view.items import CableItem, ConnectorItem, NoteItem, TextItem
from ..model import Harness, Note, Project, PROJECT_EXT, TextNote
from ..model.configs import display_name
from ..model.history import SnapshotHistory
from .assembly_actions import AssemblyActionsMixin
from .diagram_props import DiagramPropsMixin
from .document_actions import DocumentActionsMixin
from .drc_actions import DrcActionsMixin
from .export_actions import ExportActionsMixin
from .library_actions import LibraryActionsMixin
from .canvas_commands import CanvasCommandsMixin
from .clipboard_actions import ClipboardActionsMixin
from .menus import MenusMixin
from .mode_links import ModeLinksMixin
from .modes import Mode, ModeWidget
from ..view.parttree import PartTree
from .reports_dock import ReportsDockMixin
from ..model.revisions import title_fields as revision_fields
from ..view.scene import HarnessScene
from ..view.canvas import HarnessView




class MainWindow(MenusMixin, CanvasCommandsMixin, ClipboardActionsMixin,
                 ModeLinksMixin, DocumentActionsMixin, AssemblyActionsMixin,
                 LibraryActionsMixin, ExportActionsMixin, DrcActionsMixin,
                 DiagramPropsMixin, ReportsDockMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(self.tr("WireFlash — local harness editor"))
        self.resize(1500, 920)
        _icon = app_icon_path()
        if _icon:
            icon = QIcon(_icon)
            self.setWindowIcon(icon)
            app = QApplication.instance()
            if app is not None:
                app.setWindowIcon(icon)

        ensure_libraries_root()
        ensure_assemblies_root()
        self.library_paths: list[str] = theme.saved_library_paths()
        self._report_pt: int = theme.saved_report_pt()
        self.libraries: list[ComponentLibrary] = []
        self._load_all_libraries()
        self.project = Project(self.tr("Untitled project"))
        self.project.add_assembly(Harness(self.tr("Assembly 1")))
        self._active = 0
        self.harness = self.project.assemblies[0]
        self.current_path: str | None = None
        self._clipboard: dict | None = None   # copiar/pegar de nodos

        # historial deshacer/rehacer (snapshots del ensamblaje activo)
        self._history = SnapshotHistory(self.harness.to_dict())
        self._restoring = False
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self._commit_snapshot)

        # cambios sin guardar (para autoguardado / recuperación ante cuelgues)
        self._dirty = False
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._autosave_tick)

        # estado del marco de hoja (plantilla en el lienzo)
        self.page_name = "A4"
        self.landscape = False
        self.show_frame = True

        # escala de gráficos (configurable, persistida)
        self._graphics_scale = theme.saved_scale()
        items.set_graphics_scale(self._graphics_scale)
        items.set_part_lookup(
            lambda pn: self.find_component(f"connector|{pn}"))
        fields_table.load_global_templates()
        fields.set_part_lookup(self._library_part)
        # variables de texto del ensamblaje que se dibuja (en un PDF de
        # varios ensamblajes, cada hoja el suyo); None = el activo
        textvars.set_context(lambda h=None: (textvars.project_vars(
            self.project, h or self.harness,
            self._frame_fields(h or self.harness)), h or self.harness))
        items.set_shell_lookup(lambda pn: next(
            (b for lib in self.libraries for b in [lib.find_backshell(pn)]
             if b), None) if pn else None)

        # fuente general (vacío/0 = la del sistema) y paleta de colores del
        # diagrama, ambas configurables desde Preferencias
        app = QApplication.instance()
        self._sys_font = ((app.font().family(), app.font().pointSize())
                          if app else ("", 10))
        fam, pt = theme.saved_ui_font()
        if fam or pt:
            self._apply_ui_font(fam, pt)
        items.set_palette(*theme.saved_palettes())

        self._make_scene()
        self._apply_page_to_scene()
        self.view = HarnessView(self.scene)
        # tres modos sobre el mismo proyecto (como esquema/PCB en KiCad):
        # 0 = Diagrama (lienzo), 1 = Armado (hojas de fabricación por cable),
        # 2 = Crimpado (hoja por puenteo, con imágenes de terminales)
        self.build_widget = BuildModeWidget()
        self.crimp_widget = CrimpModeWidget()
        # 3 = Instalación: plancha de un gabinete con equipos y pasos de cableado
        self.install_widget = InstallModeWidget()
        self.install_widget.find_component = self.find_component
        self.install_widget.find_part = (
            lambda lib, pn: self._find_part_for("connector", lib, pn))
        self.install_widget.list_terminals = self._all_terminals
        self.install_widget.refresh_terminals()
        self.install_widget.changed.connect(self._mark_dirty)
        self.install_widget.system_changed.connect(
            lambda: self.system_widget.scene.rebuild())
        self.install_widget.sync_requested.connect(self._sync_from_system)
        self.install_widget.pick_connector = self._pick_connector
        self.install_widget.pick_device_connector = (
            lambda title, current, mate:
            self.system_widget.ask_connector(current, title, mate))
        self.install_widget.find_mates = lambda pn: \
            self.system_widget.find_mates(pn)
        self.install_widget.changed.connect(self._drc_live_refresh)
        self.install_widget.status.connect(
            lambda m: self.statusBar().showMessage(m, 6000))
        self.install_widget.edit_part_requested.connect(
            self._edit_part_from_install)
        self.install_widget.drc_requested.connect(self.open_drc)
        self.install_widget.set_project(self.project)
        self._drc_dialog = None
        self._drc_marks: list = []
        self._center = QStackedWidget()
        self._center.addWidget(self.view)
        self._center.addWidget(self.build_widget)
        self._center.addWidget(self.crimp_widget)
        self._center.addWidget(self.install_widget)
        # 4 = Sistema: cajas, equipos de campo y cables entre ellos (de aquí
        # se baja a cada plancha y a cada ensamblaje)
        self.system_widget = SystemModeWidget()
        self.system_widget.list_cables = lambda: [
            c for lib in self.libraries for c in lib.cables]
        # conectores de arnés: todo menos los equipos de la plancha
        self.system_widget.list_connectors = lambda: [
            c for lib in self.libraries for c in lib.connectors
            if lib.name != BUILTIN_PANEL_DEVICES]
        self.system_widget.libraries = lambda: self.libraries
        self.system_widget.find_part = (
            lambda pn: self._find_part_for("connector", "", pn))
        self.system_widget.find_mates = (
            lambda pn: mates_of(pn, self.libraries))
        self.system_widget.find_component = self.find_component
        self.system_widget.changed.connect(self._mark_dirty)
        self.system_widget.changed.connect(self._drc_live_refresh)
        self.system_widget.status.connect(
            lambda m: self.statusBar().showMessage(m, 6000))
        self.system_widget.open_panel_requested.connect(
            self._open_system_panel)
        self.system_widget.open_assembly_requested.connect(
            self._open_system_assembly)
        self.system_widget.drc_requested.connect(self.open_drc)
        self.system_widget.generate_requested.connect(
            lambda: self._sync_from_system(verbose=True))
        self.system_widget.set_project(self.project)
        self._center.addWidget(self.system_widget)
        self.setCentralWidget(self._center)

        self._build_project_dock()
        self._build_library_dock()
        self._build_props_dock()
        self._build_reports_dock()
        self._build_preview_dock()
        self._arrange_docks()
        self._build_toolbar()
        self._build_menu()
        self._setup_canvas_keys()
        self.statusBar().showMessage(
            self.tr("Drag connectors and cables onto the canvas · click one "
                    "port and then another to connect · Del deletes · "
                    "wheel=zoom"))
        self.refresh_reports()
        self.set_theme(theme.saved_theme())
        self._enter_start_mode()

        # autoguardado + oferta de recuperación de una sesión anterior
        self._configure_autosave()
        QTimer.singleShot(0, self._maybe_offer_recovery)

    def _make_scene(self):
        self.scene = HarnessScene(self.harness)
        self.scene.changed_model.connect(self.refresh_reports)
        self.scene.selection_info.connect(self.show_properties)
        self.scene.changed_model.connect(self._schedule_snapshot)
        self.scene.dirtied.connect(self._schedule_snapshot)
        self.scene.changed_model.connect(self._mark_dirty)
        self.scene.dirtied.connect(self._mark_dirty)
        if hasattr(self, "config_tree"):
            self.scene.changed_model.connect(self.config_tree.refresh)

    # ----- deshacer / rehacer ----------------------------------------
    def _library_part(self, kind: str, pn: str):
        """Pieza de librería por tipo y número de parte (para los campos de
        usuario en los reportes)."""
        attr = dict(fields.KINDS).get(kind)
        if not attr or not pn:
            return None
        return next((p for lib in self.libraries
                     for p in getattr(lib, attr, []) or []
                     if p.part_number == pn), None)

    def _schedule_snapshot(self) -> None:
        if not self._restoring:
            self._snap_timer.start(350)

    def _commit_snapshot(self) -> None:
        if not self._restoring:
            self._history.commit(self.harness.to_dict())

    def _reset_history(self) -> None:
        self._snap_timer.stop()
        self._history.reset(self.harness.to_dict())

    def _restore_state(self, state: dict) -> None:
        self._restoring = True
        try:
            restored = Harness.from_dict(state)
            restored.filename = self.harness.filename
            self.project.assemblies[self._active] = restored
            self.harness = restored
            self._reload_scene()
        finally:
            self._restoring = False
        self.refresh_reports()

    def _mode(self) -> Mode:
        return Mode(self._center.currentIndex())

    def _mode_widget(self) -> ModeWidget | None:
        """El widget del modo actual si tiene documento propio (Instalación
        o Sistema); None en Diagrama, Armado y Crimpado."""
        mode = self._mode()
        if mode is Mode.INSTALL:
            return self.install_widget
        if mode is Mode.SYSTEM:
            return self.system_widget
        return None

    def _in_system_mode(self) -> bool:
        return self._mode() is Mode.SYSTEM

    def undo(self) -> None:
        w = self._mode_widget()
        if w is not None:
            if not w.undo():
                self.statusBar().showMessage(self.tr("Nothing to undo"), 2000)
            return
        self._snap_timer.stop()
        state = self._history.undo(self.harness.to_dict())
        if state is None:
            self.statusBar().showMessage(self.tr("Nothing to undo"), 2000)
            return
        self._restore_state(state)
        self.statusBar().showMessage(self.tr("Undone"), 1500)

    def redo(self) -> None:
        w = self._mode_widget()
        if w is not None:
            if not w.redo():
                self.statusBar().showMessage(self.tr("Nothing to redo"), 2000)
            return
        self._snap_timer.stop()
        state = self._history.redo(self.harness.to_dict())
        if state is None:
            self.statusBar().showMessage(self.tr("Nothing to redo"), 2000)
            return
        self._restore_state(state)
        self.statusBar().showMessage(self.tr("Redone"), 1500)

    # ----- docks ------------------------------------------------------
    def _build_project_dock(self) -> None:
        self.assembly_list = QListWidget()
        self.assembly_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.assembly_list.customContextMenuRequested.connect(
            self._assembly_context_menu)
        self.assembly_list.currentRowChanged.connect(self._on_assembly_row)
        self._switching = False

        btns = QHBoxLayout(); btns.setContentsMargins(0, 0, 0, 0); btns.setSpacing(4)
        b_new = QPushButton(self.tr("＋ New"))
        b_new.setToolTip(self.tr("Add an empty assembly to the project"))
        b_new.clicked.connect(self.add_assembly)
        b_lib = QPushButton(self.tr("From library…"))
        b_lib.setToolTip(self.tr("Insert a ready-made assembly from the library"))
        b_lib.clicked.connect(self.add_assembly_from_library)
        btns.addWidget(b_new); btns.addWidget(b_lib)

        name_row = QHBoxLayout(); name_row.setContentsMargins(0, 0, 0, 0)
        self.project_label = QLabel()
        self.project_label.setStyleSheet("font-weight:bold; font-size:13px;")
        self.project_label.setWordWrap(True)
        edit_btn = QPushButton("✎")
        edit_btn.setToolTip(
            self.tr("Project information (name, author, version, logo)"))
        edit_btn.setFixedWidth(28)
        edit_btn.clicked.connect(self.edit_project_info)
        name_row.addWidget(self.project_label, 1)
        name_row.addWidget(edit_btn)

        wrap = QWidget(); v = QVBoxLayout(wrap)
        v.setContentsMargins(4, 4, 4, 4); v.setSpacing(4)
        v.addWidget(QLabel(self.tr("Project:")))
        v.addLayout(name_row)
        v.addWidget(QLabel(self.tr("Project assemblies:")))
        v.addWidget(self.assembly_list)
        v.addLayout(btns)

        # pestañas como en un CAD: proyecto / configuraciones del ensamblaje
        from ..view.configtree import ConfigTree
        self.config_tree = ConfigTree(
            lambda: self.harness, self._diagram_selected_ids,
            self._resolve_connector)
        self.config_tree.changed.connect(self._on_config_changed)
        self.config_tree.status.connect(
            lambda m: self.statusBar().showMessage(m, 6000))
        self.config_tree.select_requested.connect(self._select_in_diagram)
        if getattr(self, "scene", None) is not None:
            self.scene.changed_model.connect(self.config_tree.refresh)
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        tabs.addTab(wrap, self.tr("Project"))
        tabs.addTab(self.config_tree, self.tr("Configurations"))
        self._project_tabs = tabs

        dock = QDockWidget(self.tr("Project"), self)
        dock.setObjectName("project_dock")
        dock.setWidget(tabs)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self._project_dock = dock
        self._refresh_assembly_list()
        self._update_project_label()

    def _build_library_dock(self) -> None:
        self.part_tree = PartTree(self.libraries)
        self.part_tree.itemDoubleClicked.connect(self._add_center)

        search = QLineEdit()
        search.setClearButtonEnabled(True)
        search.setPlaceholderText(self.tr("🔎 Search by type or part number…"))
        search.textChanged.connect(self.part_tree.apply_filter)
        search.setToolTip(QCoreApplication.translate("FieldsTable",
            "Words, or conditions on fields: Price<10, Supplier=ACME, "
            "Price? (has a value), !Price (empty)."))

        wrap = QWidget(); v = QVBoxLayout(wrap)
        v.setContentsMargins(4, 4, 4, 4); v.setSpacing(4)
        v.addWidget(search); v.addWidget(self.part_tree)

        dock = QDockWidget(self.tr("Component tree"), self)
        dock.setObjectName("components_tree")
        dock.setWidget(wrap)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        dock.hide()
        self._tree_dock = dock

        # selector visual: tipo / librería / categoría y miniaturas
        from ..view.librarypanel import LibraryPanel
        self.library_panel = LibraryPanel(self.libraries)
        self.library_panel.place_requested.connect(self._place_from_library)
        self.library_panel.edit_requested.connect(self.edit_library_component)
        self.library_panel.duplicate_requested.connect(
            self.duplicate_library_component)
        self.library_panel.delete_requested.connect(
            self.delete_library_component)
        self.library_panel.new_requested.connect(self._new_library_part)
        ldock = QDockWidget(self.tr("Library"), self)
        ldock.setObjectName("library_panel")
        ldock.setWidget(self.library_panel)
        ldock.setMinimumWidth(260)
        self.addDockWidget(Qt.RightDockWidgetArea, ldock)
        self._lib_dock = ldock

    def open_log_folder(self) -> None:
        """Carpeta con el registro y los informes de cierres inesperados."""
        path = log_dir()
        os.makedirs(path, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.statusBar().showMessage(
            self.tr("Log folder: {0}").format(path), 10000)

    def notify_crash(self) -> None:
        """Aviso de que la sesión anterior se cerró sola y dejó informe."""
        self._crash_note = QLabel(self.tr(
            "WireFlash closed unexpectedly last time. The report is in "
            "Help → Open log folder."))
        self.statusBar().addPermanentWidget(self._crash_note)
        QTimer.singleShot(30000, self._crash_note.hide)

    def set_theme(self, name: str) -> None:
        """Aplica el tema (claro/oscuro) a la app y al lienzo, y lo recuerda."""
        if name not in theme.THEMES:
            name = theme.DEFAULT
        spec = theme.THEMES[name]
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(spec["qss"])
        self.scene.set_theme(spec["canvas_bg"], spec["grid"])
        # alrededor del gabinete: gris neutro que contraste con la caja
        # (clara) en temas claros y oscuros
        bg = QColor(spec["canvas_bg"])
        around = bg.darker(125) if bg.lightness() > 128 else QColor("#3c4046")
        if hasattr(self, "install_widget"):
            self.install_widget.view.setBackgroundBrush(around)
        theme.save_theme(name)

    # ----- marco de hoja (plantilla en el lienzo) --------------------
    def _frame_fields(self, h=None) -> dict:
        from datetime import date
        h = h or self.harness
        return {
            "project": self.project.name,
            "assembly": display_name(h),
            "author": self.project.author,
            "version": self.project.version,
            "logo": self.project.logo,
            "date": date.today().isoformat(),
            **revision_fields(h),
        }

    def _apply_page_to_scene(self) -> None:
        self.scene.frame_fields = self._frame_fields()
        self.scene.set_page(self.page_name, self.landscape, self.show_frame)

    def _toggle_frame(self, checked: bool) -> None:
        self.show_frame = bool(checked)
        self.scene.set_page(show=self.show_frame)

    def _set_page_size(self, name: str) -> None:
        self.page_name = name
        self.scene.set_page(page_name=name)
        self.view.request_fit()

    def _set_page_orient(self, landscape: bool) -> None:
        self.landscape = landscape
        self.scene.set_page(landscape=landscape)
        self.view.request_fit()

    # ----- preferencias (diálogo con categorías) ----------------------
    def _apply_ui_font(self, family: str, pt: int) -> None:
        """Aplica la fuente general de la app (vacío/0 = la del sistema).
        El texto del lienzo hereda la familia (QFont() usa la de la app)."""
        app = QApplication.instance()
        if app is None:
            return
        f = QFont(family or self._sys_font[0])
        f.setPointSize(pt or self._sys_font[1])
        app.setFont(f)

    def _shortcut_list(self) -> list[tuple[str, str]]:
        """Comandos rápidos para la página de atajos de Preferencias: las
        acciones de menú con atajo + las teclas fijas del lienzo."""
        rows: list[tuple[str, str]] = []
        seen: set[str] = set()
        for a in self.findChildren(QAction):
            if not a.text() or a.shortcut().isEmpty():
                continue
            # whatsThis permite dar un nombre inequívoco a acciones cuyo
            # texto de menú se repite (p.ej. "Ensamblaje actual" en PDF y SVG)
            name = (a.whatsThis() or a.text()).replace("&", "")
            name = name.rstrip("…").strip()
            if name in seen:
                continue
            seen.add(name)
            rows.append((name,
                         a.shortcut().toString(QKeySequence.NativeText)))
        # teclas manejadas directamente por el lienzo (canvas.keyPressEvent)
        rows += [
            (self.tr("Fit sheet in view"), self.tr("Space")),
            (self.tr("Flip selection horizontally"), "X"),
            (self.tr("Flip selection vertically"), "Y"),
            (self.tr("Edit selected element"), "E"),
            (self.tr("Delete selection (canvas)"), self.tr("Del / Backspace")),
            (self.tr("Cancel pending connection"), "Esc"),
            (self.tr("Canvas zoom"), self.tr("Mouse wheel")),
        ]
        return rows

    def open_settings(self, page: str | None = None) -> None:
        fam, pt = theme.saved_ui_font()
        scr, prn = theme.saved_palettes()
        dlg = PreferencesDialog({
            "theme": theme.saved_theme(),
            "language": i18n.saved_language(),
            "font_family": fam,
            "font_pt": pt,
            "sys_font_family": self._sys_font[0],
            "sys_font_pt": self._sys_font[1],
            "scale_pct": int(round(self._graphics_scale * 100)),
            "report_pt": self._report_pt,
            "autosave_enabled": theme.saved_autosave_enabled(),
            "autosave_min": theme.saved_autosave_minutes(),
            "pdf_bom_pt": theme.saved_pdf_bom_pt(),
            "pdf_title_pct": theme.saved_pdf_title_pct(),
            "pdf_diagram_pct": theme.saved_pdf_diagram_pct(),
            "pdf_include_bom": theme.saved_pdf_include_bom(),
            "pdf_include_cut": theme.saved_pdf_include_cut(),
            "pdf_include_build": theme.saved_pdf_include_build(),
            "pdf_include_crimp": theme.saved_pdf_include_crimp(),
            "palette_screen": scr,
            "palette_print": prn,
            "library_paths": list(self.library_paths),
            "libraries_root": ensure_libraries_root(),
            "shortcuts": self._shortcut_list(),
        }, on_apply=self._apply_preferences, parent=self)
        if page:
            dlg.show_page(page)
        if dlg.exec():
            self._apply_preferences(dlg.result_values())

    def _apply_preferences(self, r: dict) -> None:
        """Aplica y persiste los valores del diálogo de preferencias (se usa
        tanto al aceptar como con el botón «Aplicar», sin cerrar)."""
        # idioma (se aplica al reiniciar)
        if r.get("language") and r["language"] != i18n.saved_language():
            i18n.save_language(r["language"])
            self.statusBar().showMessage(
                self.tr("The language will change after restarting the "
                        "application"), 6000)
        # apariencia y fuente
        self.set_theme(r["theme"])
        theme.save_ui_font(r["font_family"], r["font_pt"])
        self._apply_ui_font(r["font_family"], r["font_pt"])
        if r["report_pt"] != self._report_pt:
            self.report_pt_spin.setValue(r["report_pt"])  # dispara _set_report_pt
        # paleta de colores del diagrama (pantalla / impresión)
        theme.save_palettes(r["palette_screen"], r["palette_print"])
        items.set_palette(r["palette_screen"], r["palette_print"])
        # escala (reconstruye la escena, con lo que también toma la paleta)
        self.set_graphics_scale(r["scale_pct"] / 100.0)
        # autoguardado
        theme.save_autosave_enabled(r["autosave_enabled"])
        theme.save_autosave_minutes(r["autosave_min"])
        self._configure_autosave()
        # impresión / exportación
        theme.save_pdf_bom_pt(r["pdf_bom_pt"])
        theme.save_pdf_title_pct(r["pdf_title_pct"])
        theme.save_pdf_diagram_pct(r["pdf_diagram_pct"])
        theme.save_pdf_include_bom(r["pdf_include_bom"])
        theme.save_pdf_include_cut(r["pdf_include_cut"])
        theme.save_pdf_include_build(r["pdf_include_build"])
        theme.save_pdf_include_crimp(r["pdf_include_crimp"])
        # librerías externas
        if r["library_paths"] != self.library_paths:
            self.library_paths = r["library_paths"]
            theme.save_library_paths(self.library_paths)
            self._load_all_libraries()
            self.statusBar().showMessage(
                self.tr("Libraries reloaded ({0} in total)")
                .format(len(self.libraries)), 5000)
        self.refresh_preview()   # refleja tamaños y colores en la previa

    def set_graphics_scale(self, scale: float) -> None:
        self._graphics_scale = scale
        items.set_graphics_scale(scale)
        theme.save_scale(scale)
        self.scene.rebuild()
        self.scene.update()

    # ----- alta de componentes ---------------------------------------
    def find_component(self, spec: str):
        kind, _, pn = spec.partition("|")
        for lib in self.libraries:
            if kind == "connector":
                comp = lib.find_connector(pn)
            elif kind == "cable":
                comp = lib.find_cable(pn)
            elif kind == "enclosure":
                comp = lib.find_enclosure(pn)
            elif kind == "fielddevice":
                comp = lib.find_device(pn)
            elif kind == "backshell":
                comp = lib.find_backshell(pn)
            else:
                comp = lib.find_terminal(pn)
            if comp:
                return comp
        return None

    def _add_center(self, item, _col=0):
        spec = item.data(0, Qt.UserRole)
        if spec:
            center = self.view.mapToScene(self.view.viewport().rect().center())
            self.drop_component(spec, center)

    def drop_component(self, spec: str, pos) -> None:
        comp = self.find_component(spec)
        if comp is not None and comp.kind in ("enclosure", "fielddevice"):
            self.statusBar().showMessage(
                self.tr("Enclosures and field devices go in the System view"),
                4000)
            return
        if comp is not None and comp.kind == "backshell":
            self._drop_backshell(comp, pos)
            return
        if comp:
            self.scene.add_component(comp, pos)

    def _drop_backshell(self, shell, pos) -> None:
        """Un backshell se suelta sobre el conector que lo lleva."""
        conn = None
        for it in self.scene.items(pos):
            while it is not None and not hasattr(it, "connector"):
                it = it.parentItem()
            if it is not None:
                conn = it.connector
                break
        if conn is None:
            msg = self.tr("Drop the backshell on the connector that takes it")
        elif shell.is_adapter and conn.backshell in shell.over:
            self._apply_adapter(conn, shell.part_number)
            msg = self.tr("{0}: adapter {1} on {2}").format(
                conn.ref, shell.part_number, conn.backshell)
        elif shell.is_adapter:
            msg = self.tr("{0} is an adapter: first give {1} one of these "
                          "backshells: {2}").format(
                shell.part_number, conn.ref, ", ".join(shell.over))
        elif shell.part_number not in [b.part_number for b in backshells_for(
                conn.part_number, self.libraries)]:
            msg = self.tr("{0} does not fit {1}").format(
                shell.part_number, conn.part_number)
        else:
            self._apply_backshell(conn, shell.part_number)
            msg = self.tr("{0}: backshell {1}").format(
                conn.ref, shell.part_number)
        self.statusBar().showMessage(msg, 6000)

    # ----- cajetin de ensamblaje --------------------------------------
    def add_assembly_note(self, pos=None) -> None:
        note = Note()
        opts = reports.assembly_field_options(
            self.harness, fields.templates(self.project))
        dlg = AssemblyBlockDialog(note, opts, self)
        if not dlg.exec():
            return
        self._apply_note_cfg(note, dlg.result_note())
        # pos viene del menú contextual ("Colocar aquí"); False = señal de menú
        if pos is None or isinstance(pos, bool):
            pos = self.view.mapToScene(self.view.viewport().rect().center())
        self.scene.add_note(note, pos)
        self.statusBar().showMessage(
            self.tr("Title block added · drag it into place · double-click "
                    "to edit"), 5000)

    def edit_note(self, note) -> None:
        opts = reports.assembly_field_options(
            self.harness, fields.templates(self.project))
        dlg = AssemblyBlockDialog(note, opts, self)
        if not dlg.exec():
            return
        self._apply_note_cfg(note, dlg.result_note())
        it = self.scene.note_item(note.id)
        if it:
            it.refresh()
        self.scene.changed_model.emit()

    def _apply_note_cfg(self, note, cfg: dict) -> None:
        note.title = cfg["title"]
        note.fields = cfg["fields"]
        note.labels = cfg.get("labels", {})
        note.comment = cfg["comment"]

    # ----- texto libre (anotaciones) ----------------------------------
    def add_text_note(self, pos=None) -> None:
        t = TextNote()
        dlg = TextNoteDialog(t, self)
        if not dlg.exec():
            return
        cfg = dlg.result_cfg()
        if not cfg["text"].strip():
            return
        self._apply_text_cfg(t, cfg)
        # pos viene del menú contextual ("Colocar aquí"); False = señal de menú
        if pos is None or isinstance(pos, bool):
            pos = self.view.mapToScene(self.view.viewport().rect().center())
        self.scene.add_text(t, pos)
        self.statusBar().showMessage(
            self.tr("Text added · drag it into place · double-click to edit"),
            5000)

    # ----- empalmes -----------------------------------------------------
    def add_splice_node(self, pos=None) -> None:
        """Coloca un empalme en la hoja: un punto al que pueden llegar varios
        hilos (quedan unidos eléctricamente). Sale en la vista de crimpado
        como zona de empalmes."""
        # pos viene del menú contextual ("Colocar aquí"); False = señal de menú
        if pos is None or isinstance(pos, bool):
            pos = self.view.mapToScene(self.view.viewport().rect().center())
        s = self.scene.add_splice(pos)
        self.statusBar().showMessage(
            self.tr("Splice {0} added · connect wires to its center port · "
                    "drag it into place").format(s.ref), 5000)

    def edit_text_note(self, textnote) -> None:
        dlg = TextNoteDialog(textnote, self)
        if not dlg.exec():
            return
        self._apply_text_cfg(textnote, dlg.result_cfg())
        it = self.scene.text_item(textnote.id)
        if it:
            it.refresh()
        self.scene.changed_model.emit()

    def _apply_text_cfg(self, t, cfg: dict) -> None:
        t.text = cfg["text"]
        t.pt = cfg["pt"]
        t.bold = cfg["bold"]
        t.family = cfg["family"]
        t.angle = cfg["angle"]
        t.color = cfg["color"]

    # ----- editar el componente seleccionado (tecla E) ----------------
    def edit_selected(self) -> None:
        sel = self.scene.selectedItems()
        if len(sel) != 1:
            return
        it = sel[0]
        if isinstance(it, NoteItem):
            self.edit_note(it.note)
        elif isinstance(it, TextItem):
            self.edit_text_note(it.textnote)
        elif isinstance(it, ConnectorItem):
            self._edit_selected_part("connector", it.connector.part_number)
        elif isinstance(it, CableItem):
            self._edit_selected_part("cable", it.cable.part_number)

    def _edit_selected_part(self, kind: str, pn: str) -> None:
        lib, part = self._find_library_part(kind, pn)
        if part:
            self.edit_library_component(lib, part)
        else:
            QMessageBox.information(
                self, self.tr("No library"),
                self.tr("“{0}” is not in a loaded library; it cannot be "
                        "edited.").format(pn))

    # ----- librerias --------------------------------------------------
    def _project_dir(self) -> str:
        """Carpeta del proyecto abierto (para tabla por proyecto y caché)."""
        path = getattr(self, "current_path", None)
        if path and os.path.splitext(path)[1].lower() == PROJECT_EXT:
            return os.path.dirname(path)
        return ""

    def _export_by_mode(self, menu, kind: str) -> None:
        """Una opción de exportar por cada modo."""
        menu.addSeparator()
        self._act(menu, self.tr("System diagram…"), None,
                  lambda: self.export_system(kind))
        self._act(menu, self.tr("Installation manual…"), None,
                  lambda: self._do_install(kind))
        for what, text in (("diagram", self.tr("Diagram only…")),
                           ("build", self.tr("Build sheets…")),
                           ("crimp", self.tr("Crimping sheets…"))):
            self._act(menu, text, None,
                      lambda _=False, w=what: self.export_sheets(kind, w))
        menu.addSeparator()

    # ----- reportes ---------------------------------------------------
    def set_mode(self, index: int) -> None:
        """Cambia entre Diagrama, Armado, Crimpado, Instalación y Sistema. Armado y Crimpado se regeneran del diagrama al
        entrar (misma fuente de verdad); Instalación es un documento propio
        del proyecto que jala cables/conectores de los ensamblajes."""
        index = Mode(index)
        log.info("Modo: %s", index.name)
        prev = self._mode()
        if prev is Mode.SYSTEM and index is not Mode.SYSTEM:
            # al bajar del esquema se genera / actualiza el resto
            self._sync_from_system()
        self._center.setCurrentIndex(index)
        (self.act_mode_diagram, self.act_mode_build,
         self.act_mode_crimp, self.act_mode_install,
         self.act_mode_system)[index].setChecked(True)
        self._toggle_diagram_docks(index, prev)
        self._apply_mode_ui(index)
        if index is Mode.BUILD:
            self.build_widget.set_harness(self.harness)
        elif index is Mode.CRIMP:
            self.crimp_widget.set_harness(self.harness)
        elif index is Mode.INSTALL:
            self._sync_install_project()
            self.install_widget.update_empty_state()
            self.install_widget.sync_crimped()
            self.install_widget.refresh_sources()
            self._push_drc_marks()
            self.install_widget.view.setFocus()
        elif index is Mode.SYSTEM:
            self._sync_system_project()
            self.system_widget.refresh()
            self.system_widget.view.setFocus()
        if getattr(self, "_drc_marks", None):
            self._push_drc_arrows()

    # ----- selector visual de la librería ---------------------------
    _MODE_KIND = {Mode.DIAGRAM: "connector", Mode.INSTALL: "panel",
                  Mode.SYSTEM: "connector"}

    def _place_from_library(self, spec: str) -> None:
        """Doble clic en el selector: la pieza va al centro de la vista del
        modo actual (igual que arrastrarla ahí)."""
        mode = self._mode()
        if mode is Mode.SYSTEM:
            v = self.system_widget.view
            self.system_widget.on_drop(
                spec, v.mapToScene(v.viewport().rect().center()))
        elif mode is Mode.INSTALL:
            v = self.install_widget.view
            self.install_widget.on_drop(
                spec, v.mapToScene(v.viewport().rect().center()))
        elif mode is Mode.DIAGRAM:
            self.drop_component(
                spec, self.view.mapToScene(
                    self.view.viewport().rect().center()))
        else:
            self.statusBar().showMessage(self.tr(
                "Pieces are placed in System, Installation or Diagram"), 4000)

    _MODE_HINTS = {
        Mode.DIAGRAM: QT_TRANSLATE_NOOP(
            "MainWindow", "Drag connectors and cables onto the sheet · click "
            "one pin and then another to make a wire · Del deletes · wheel = "
            "zoom"),
        Mode.BUILD: QT_TRANSLATE_NOOP(
            "MainWindow", "One fabrication sheet per cable of the assembly"),
        Mode.CRIMP: QT_TRANSLATE_NOOP(
            "MainWindow", "One sheet per jumper, with connector and terminal"),
        Mode.INSTALL: QT_TRANSLATE_NOOP(
            "MainWindow", "Drag panel devices from the library onto the "
            "plate · W = wire, J = jumper, R = rotate"),
        Mode.SYSTEM: QT_TRANSLATE_NOOP(
            "MainWindow", "Drag from a port to make a cable · drop pieces "
            "from the library on blocks or ports · double click: enclosure → "
            "panel, cable → assembly"),
    }

    def _apply_mode_ui(self, index: int) -> None:
        """Lo que cambia con el modo: tipo del selector, acciones que solo
        valen en el Diagrama y la ayuda de la barra de estado."""
        diagram = index == Mode.DIAGRAM
        for a in (getattr(self, "_diagram_place_actions", [])
                  + getattr(self, "_diagram_edit_actions", [])):
            a.setEnabled(diagram)
        fp = getattr(self, "_fit_page_action", None)
        if fp is not None:
            fp.setEnabled(diagram)
        am = getattr(self, "_assembly_menu", None)
        if am is not None:
            am.setEnabled(index in (0, 1, 2))
        panel = getattr(self, "library_panel", None)
        if panel is not None and index in self._MODE_KIND:
            panel.set_kind(self._MODE_KIND[index])
        hint = self._MODE_HINTS.get(index)
        if hint:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", hint))

    def _arrange_docks(self) -> None:
        """A la derecha la librería y, debajo, Propiedades; abajo, Reportes
        y Vista previa como pestañas (tablas anchas)."""
        props = self._props_dock
        # los paneles laterales bajan hasta el fondo: Reportes queda solo
        # bajo el lienzo
        self.setCorner(Qt.BottomRightCorner, Qt.RightDockWidgetArea)
        self.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, self._lib_dock)
        self.splitDockWidget(self._lib_dock, props, Qt.Vertical)
        rep = getattr(self, "_reports_dock", None)
        pre = getattr(self, "_preview_dock", None)
        if rep is not None:
            self.addDockWidget(Qt.BottomDockWidgetArea, rep)
            if pre is not None:
                self.addDockWidget(Qt.BottomDockWidgetArea, pre)
                self.tabifyDockWidget(rep, pre)
            rep.raise_()
        self.resizeDocks([self._lib_dock, props], [460, 320], Qt.Vertical)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not getattr(self, "_docks_sized", False):
            self._docks_sized = True
            # los tamaños de los paneles solo se aplican con la ventana visible
            QTimer.singleShot(0, self._size_docks)

    def _size_docks(self) -> None:
        self.resizeDocks([self._lib_dock], [330], Qt.Horizontal)
        if not self._props_dock.isHidden():
            self.resizeDocks([self._lib_dock, self._props_dock], [470, 300],
                             Qt.Vertical)
        rep = getattr(self, "_reports_dock", None)
        if rep is not None and not rep.isHidden():
            self.resizeDocks([rep], [190], Qt.Vertical)

    def _toggle_diagram_docks(self, index: int, prev: int) -> None:
        """En Sistema e Instalación los paneles del diagrama (Proyecto,
        Propiedades, Reportes, Vista previa) no aplican: el modo trae los
        suyos. Se sacan de la ventana para dar espacio al lienzo y vuelven
        como estaban al salir."""
        docks = [d for d in (getattr(self, "_props_dock", None),
                             getattr(self, "_reports_dock", None),
                             getattr(self, "_preview_dock", None),
                             getattr(self, "_project_dock", None)) if d]
        own = Mode(index).has_own_panels
        was_own = Mode(prev).has_own_panels
        # cada modo con su barra (Armado y Crimpado no tienen)
        self._show_mode_toolbar(Mode(index))
        if own and not was_own:
            # isHidden y no isVisible: al arrancar la ventana aún no se
            # muestra y todos contarían como ocultos
            self._docks_before_install = {d: not d.isHidden() for d in docks}
            for d in docks:
                # quitarlos (no solo ocultarlos): un grupo de pestañas oculto
                # deja su barra de pestañas vacía
                self.removeDockWidget(d)
        elif was_own and not own:
            saved = getattr(self, "_docks_before_install", {})
            if saved:
                self.addDockWidget(Qt.LeftDockWidgetArea, self._project_dock)
                self._arrange_docks()
                for d, vis in saved.items():
                    d.setVisible(vis)
                self._props_dock.raise_()
                if self.isVisible():
                    QTimer.singleShot(0, self._size_docks)

    def closeEvent(self, event):
        if self._dirty:
            ret = QMessageBox.question(
                self, self.tr("Quit"),
                self.tr("There are unsaved changes. Save before quitting?"),
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if ret == QMessageBox.Cancel:
                event.ignore()
                return
            if ret == QMessageBox.Save:
                self.save_file()
                if self._dirty:   # el guardado se canceló -> no cerrar
                    event.ignore()
                    return
        # cierre limpio: descarta la copia de recuperación
        self._clear_recovery()
        super().closeEvent(event)

    def _on_config_changed(self) -> None:
        self._make_scene()
        self.scene.default_gauge = self.gauge_combo.currentText()
        self.scene.default_color = self.color_combo.currentText()
        self.view.setScene(self.scene)
        self._apply_page_to_scene()
        self.show_properties(None)
        self.refresh_reports()
        self._schedule_snapshot()
        self._mark_dirty()

    def _reload_scene(self):
        if hasattr(self, "install_widget"):
            self._sync_install_project()
        if hasattr(self, "system_widget"):
            self._sync_system_project()
        self._make_scene()
        self.scene.default_gauge = self.gauge_combo.currentText()
        self.scene.default_color = self.color_combo.currentText()
        self.view.setScene(self.scene)
        self._apply_page_to_scene()
        self.view.request_fit()
        self.show_properties(None)
        self.refresh_reports()
        if hasattr(self, "config_tree"):
            self.config_tree.refresh()
        # al cambiar de ensamblaje/proyecto se empieza un historial nuevo; durante
        # un deshacer/rehacer NO se resetea (se está restaurando un estado).
        if not self._restoring:
            self._reset_history()
