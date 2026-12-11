"""Ventana principal de WireFlash."""

from __future__ import annotations

import os
import uuid

from PySide6.QtCore import (
    QByteArray, QCoreApplication, QMimeData, QRectF, QSize, Qt, QTimer,
    QT_TRANSLATE_NOOP)
from PySide6.QtGui import (
    QAction, QActionGroup, QBrush, QColor, QCursor, QDrag, QFont, QIcon,
    QKeySequence)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import pdf_export as pdfexport
from .. import i18n
from ..model import reports
from ..view import icons
from ..view import items
from ..view import theme
from ..view.buildsheet import BuildModeWidget
from ..view.crimpsheet import CrimpModeWidget
from ..view.installmode import InstallModeWidget
from ..view.systemmode import SystemModeWidget
from ..view.drcdialog import DrcDialog
from ..view import installdraw
from ..model import drc as drcmod
from ..model.terminals import TermSpec
from ..model.install import PadRef
from ..view.dialogs import (
    AssemblyBlockDialog,
    ComponentEditorDialog,
    FieldTemplatesDialog,
    PdfExportDialog,
    PreferencesDialog,
    ProjectInfoDialog,
    TextNoteDialog,
)
from ..model.templates import FrameTemplate
from ..model.library import (
    BUILTIN_PANEL_DEVICES,
    LEGACY_LIBRARY_NAMES,
    ComponentLibrary,
    app_icon_path,
    assembly_path_for,
    discover_assemblies,
    discover_libraries,
    ensure_assemblies_root,
    ensure_libraries_root,
    import_library_folder,
    mates_of,
    package_image_into_project,
    recovery_file_path,
    register_libraries,
    resolve_image,
    set_project_dir,
    LibraryTable,
    load_global_table,
    load_project_table,
    project_table_path,
    portable_table_path,
)
from ..view.items import (
    CableItem, ConnectorItem, NoteItem, SpliceItem, TextItem)
from ..model import (
    AWG_SIZES, ASSEMBLY_EXT, Cable, Connector, Endpoint, Harness, Note, Project,
    PROJECT_EXT, Splice, TextNote, Wire)
from ..model.harness import WIRE_COLOR_CODES
from ..model.configs import all_items, display_name
from ..model.revisions import current as revision_current
from ..model.revisions import title_fields as revision_fields
from ..view.revisionsdialog import RevisionsDialog
from ..model.system import is_placeholder
from ..view.scene import HarnessScene
from ..view.canvas import HarnessView

# etiquetas en el idioma fuente; se traducen al mostrarse (contexto MainWindow)
SIDE_LABELS = [(QT_TRANSLATE_NOOP("MainWindow", "Right"), "right"),
               (QT_TRANSLATE_NOOP("MainWindow", "Left"), "left"),
               (QT_TRANSLATE_NOOP("MainWindow", "Top"), "top"),
               (QT_TRANSLATE_NOOP("MainWindow", "Bottom"), "bottom")]
_SIDE_VALUES = [v for _, v in SIDE_LABELS]


_LIB_ROLE = Qt.UserRole + 1
_COMP_ROLE = Qt.UserRole + 2
_SEARCH_ROLE = Qt.UserRole + 3
_CAT_ROLE = Qt.UserRole + 4      # ruta de subgrupo (categoría) en un nodo de grupo
_KIND_ROLE = Qt.UserRole + 5     # "connector" | "cable" | "terminal"
_LIBNODE_ROLE = Qt.UserRole + 6  # True si el nodo es la raíz de una librería


class PartTree(QTreeWidget):
    """Arbol de librerias con conectores y cables; arrastrables al lienzo.

    Soporta subcategorias: el campo ``category`` se divide por "/" para
    construir nodos anidados (estilo KiCad). Clic derecho sobre un componente
    para editarlo, duplicarlo o eliminarlo de su libreria.
    """

    def __init__(self, libraries: list[ComponentLibrary]) -> None:
        super().__init__()
        self.libraries = libraries
        self._filter = ""
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.populate()

    def populate(self) -> None:
        self.clear()
        for lib in self.libraries:
            ln = QTreeWidgetItem([f"📚 {lib.name}  ({len(lib)})"])
            ln.setData(0, _LIB_ROLE, lib)
            ln.setData(0, _LIBNODE_ROLE, True)
            self.addTopLevelItem(ln)
            if lib.connectors:
                cg = QTreeWidgetItem([self.tr("Connectors")])
                ln.addChild(cg)
                self._fill_group(cg, lib, lib.connectors, "connector")
                cg.setExpanded(True)
            if lib.enclosures:
                eg = QTreeWidgetItem([self.tr("Enclosures")])
                ln.addChild(eg)
                self._fill_group(eg, lib, lib.enclosures, "enclosure")
                eg.setExpanded(True)
            if lib.cables:
                kg = QTreeWidgetItem([self.tr("Cables")])
                ln.addChild(kg)
                self._fill_group(kg, lib, lib.cables, "cable")
                kg.setExpanded(True)
            # Los terminales NO se listan como nodos sueltos: no se arrastran al
            # lienzo, solo se asocian a un conector desde su editor de librería.
            ln.setExpanded(True)
        self.apply_filter(self._filter)

    # ----- busqueda ---------------------------------------------------
    def apply_filter(self, text: str) -> None:
        """Filtra el árbol por tipo / número de parte / SKU / fabricante."""
        self._filter = text or ""
        needle = self._filter.strip().lower()
        for i in range(self.topLevelItemCount()):
            self._filter_node(self.topLevelItem(i), needle)

    def _filter_node(self, item, needle: str) -> bool:
        """Devuelve True si el nodo (o algún descendiente) es visible."""
        search = item.data(0, _SEARCH_ROLE)
        if search is not None:                       # es una hoja (componente)
            visible = (not needle) or (needle in search)
            item.setHidden(not visible)
            return visible
        any_visible = False
        for i in range(item.childCount()):
            if self._filter_node(item.child(i), needle):
                any_visible = True
        item.setHidden(not any_visible)
        if needle and any_visible:
            item.setExpanded(True)
        return any_visible

    def _fill_group(self, group, lib, comps, kind):
        cache: dict[tuple, QTreeWidgetItem] = {}
        for comp in sorted(comps, key=lambda x: (x.category, x.part_number)):
            parent = self._category_node(group, comp.category, cache, lib, kind)
            self._leaf(parent, lib, comp, kind)

    def _category_node(self, group, category, cache, lib, kind):
        """Crea/recupera el nodo anidado para una ruta de categoria."""
        parent = group
        path = ()
        for seg in [s.strip() for s in (category or "").split("/") if s.strip()]:
            path = path + (seg,)
            node = cache.get(path)
            if node is None:
                node = QTreeWidgetItem([f"▸ {seg}"])
                parent.addChild(node)
                node.setExpanded(True)
                node.setData(0, _LIB_ROLE, lib)
                node.setData(0, _KIND_ROLE, kind)
                node.setData(0, _CAT_ROLE, "/".join(path))
                cache[path] = node
            parent = node
        return parent

    def _leaf(self, parent, lib, comp, kind):
        if kind == "cable":
            # los cables se listan por TIPO (4H 22AWG…) y su número de parte
            label = f"{comp.type_label()} · {comp.part_number}  ({comp.conductor_count}h)"
            tip = ((f"PN: {comp.part_number}")
                   + (f"\nSKU: {comp.sku}" if comp.sku else "")
                   + f"\n{comp.manufacturer}\n{comp.description}")
            search = f"{comp.type_label()} {comp.part_number} {comp.sku}"
        elif kind == "enclosure":
            label = QCoreApplication.translate("presets", comp.label())
            dims = (f"{comp.width:g}×{comp.height:g} mm"
                    if comp.width and comp.height else "")
            tip = "\n".join(x for x in (comp.part_number, dims,
                                         comp.manufacturer) if x)
            search = f"{comp.part_number} {label} {comp.sku}"
        elif kind == "terminal":
            sku = f"[{comp.sku}] " if comp.sku else ""
            orient = "⟷" if comp.orientation == "h" else "↕"
            label = f"{orient} {sku}{comp.part_number}"
            tip = f"{comp.manufacturer}\n{comp.description}"
            search = f"{comp.part_number} {comp.sku} terminal"
        else:
            sku = f"[{comp.sku}] " if comp.sku else ""
            label = f"{sku}{comp.part_number}  ({comp.pin_count}p)"
            tip = f"{comp.manufacturer}\n{comp.description}"
            search = f"{comp.part_number} {comp.sku}"
        leaf = QTreeWidgetItem([label])
        leaf.setToolTip(0, tip)
        leaf.setData(0, Qt.UserRole, f"{kind}|{comp.part_number}")
        leaf.setData(0, _LIB_ROLE, lib)
        leaf.setData(0, _COMP_ROLE, comp)
        leaf.setData(0, _SEARCH_ROLE, f"{search} {comp.manufacturer}".lower())
        parent.addChild(leaf)

    def _selected_component(self):
        item = self.currentItem()
        if item is None:
            return None, None
        return item.data(0, _LIB_ROLE), item.data(0, _COMP_ROLE)

    def _context_menu(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return
        self.setCurrentItem(item)
        lib, comp = item.data(0, _LIB_ROLE), item.data(0, _COMP_ROLE)
        win = self.window()
        cat = item.data(0, _CAT_ROLE)
        if comp is None:
            if cat:                       # nodo de subgrupo (categoría)
                self._category_menu(pos, win, lib, item.data(0, _KIND_ROLE), cat)
            elif item.data(0, _LIBNODE_ROLE):     # raíz de una librería
                self._library_menu(pos, win, lib)
            return
        menu = QMenu(self)
        a_edit = menu.addAction(self.tr("Edit component…"))
        a_dup = menu.addAction(self.tr("Duplicate…"))
        menu.addSeparator()
        a_del = menu.addAction(self.tr("Remove from library…"))
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_edit:
            win.edit_library_component(lib, comp)
        elif act == a_dup:
            win.duplicate_library_component(lib, comp)
        elif act == a_del:
            win.delete_library_component(lib, comp)

    def _category_menu(self, pos, win, lib, kind, cat):
        menu = QMenu(self)
        a_ren = menu.addAction(self.tr("Rename subgroup…"))
        a_del = menu.addAction(self.tr("Delete subgroup…"))
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_ren:
            win.rename_library_category(lib, kind, cat)
        elif act == a_del:
            win.delete_library_category(lib, kind, cat)

    def _library_menu(self, pos, win, lib):
        menu = QMenu(self)
        a_new = menu.addAction(self.tr("New component here…"))
        a_enc = menu.addAction(self.tr("New enclosure here…"))
        menu.addSeparator()
        a_del = menu.addAction(self.tr("Delete library…"))
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_new:
            win.open_component_editor()
        elif act == a_enc:
            win.open_enclosure_editor(lib)
        elif act == a_del:
            win.delete_library(lib)

    def startDrag(self, actions):
        item = self.currentItem()
        spec = item.data(0, Qt.UserRole) if item else None
        if not spec:
            return
        mime = QMimeData()
        mime.setData("application/x-rh-part", QByteArray(spec.encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)


class MainWindow(QMainWindow):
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
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._last_snapshot: dict = self.harness.to_dict()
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
    def _schedule_snapshot(self) -> None:
        if not self._restoring:
            self._snap_timer.start(350)

    def _commit_snapshot(self) -> None:
        if self._restoring:
            return
        state = self.harness.to_dict()
        if state != self._last_snapshot:
            self._undo.append(self._last_snapshot)
            if len(self._undo) > 100:
                self._undo.pop(0)
            self._last_snapshot = state
            self._redo.clear()

    def _reset_history(self) -> None:
        self._snap_timer.stop()
        self._undo.clear()
        self._redo.clear()
        self._last_snapshot = self.harness.to_dict()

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

    def _in_system_mode(self) -> bool:
        return self._center.currentIndex() == 4

    def undo(self) -> None:
        if self._in_system_mode():
            if not self.system_widget.undo():
                self.statusBar().showMessage(self.tr("Nothing to undo"), 2000)
            return
        if self._in_install_mode():
            if not self.install_widget.undo():
                self.statusBar().showMessage(self.tr("Nothing to undo"), 2000)
            return
        self._snap_timer.stop()
        self._commit_snapshot()        # captura cualquier cambio pendiente
        if not self._undo:
            self.statusBar().showMessage(self.tr("Nothing to undo"), 2000)
            return
        self._redo.append(self._last_snapshot)
        self._last_snapshot = self._undo.pop()
        self._restore_state(self._last_snapshot)
        self.statusBar().showMessage(self.tr("Undone"), 1500)

    def redo(self) -> None:
        if self._in_system_mode():
            if not self.system_widget.redo():
                self.statusBar().showMessage(self.tr("Nothing to redo"), 2000)
            return
        if self._in_install_mode():
            if not self.install_widget.redo():
                self.statusBar().showMessage(self.tr("Nothing to redo"), 2000)
            return
        if not self._redo:
            self.statusBar().showMessage(self.tr("Nothing to redo"), 2000)
            return
        self._undo.append(self._last_snapshot)
        self._last_snapshot = self._redo.pop()
        self._restore_state(self._last_snapshot)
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

    def _update_project_label(self):
        if hasattr(self, "project_label"):
            extra = []
            if self.project.version:
                extra.append(f"v{self.project.version}")
            if self.project.author:
                extra.append(self.project.author)
            suffix = f"  ({' · '.join(extra)})" if extra else ""
            self.project_label.setText(f"{self.project.name}{suffix}")

    def _refresh_assembly_list(self):
        self._switching = True
        self.assembly_list.clear()
        for i, h in enumerate(self.project.assemblies):
            label = f"{h.name}  ({len(h.connectors)}c · {len(h.wires)}h)"
            self.assembly_list.addItem(QListWidgetItem(label))
        self.assembly_list.setCurrentRow(self._active)
        self._switching = False

    def _on_assembly_row(self, row: int):
        if self._switching or row < 0 or row == self._active:
            return
        self._switch_assembly(row)

    def _switch_assembly(self, index: int):
        if index < 0 or index >= len(self.project.assemblies):
            return
        self._active = index
        self.harness = self.project.assemblies[index]
        self._reload_scene()

    def _assembly_context_menu(self, pos):
        item = self.assembly_list.itemAt(pos)
        if item is None:
            return
        row = self.assembly_list.row(item)
        menu = QMenu(self)
        a_ren = menu.addAction(self.tr("Rename assembly…"))
        a_dup = menu.addAction(self.tr("Duplicate assembly"))
        a_libsave = menu.addAction(self.tr("Save to assembly library…"))
        menu.addSeparator()
        a_del = menu.addAction(self.tr("Remove from project"))
        act = menu.exec(self.assembly_list.viewport().mapToGlobal(pos))
        if act == a_ren:
            self.rename_assembly(row)
        elif act == a_dup:
            self.duplicate_assembly(row)
        elif act == a_libsave:
            self.save_assembly_to_library(row)
        elif act == a_del:
            self.remove_assembly(row)

    # ----- gestión de ensamblajes ------------------------------------
    def add_assembly(self):
        name = self.project.unique_name(self.tr("Assembly"))
        h = self.project.add_assembly(Harness(name))
        self._active = len(self.project.assemblies) - 1
        self.harness = h
        self._refresh_assembly_list()
        self._reload_scene()
        self.statusBar().showMessage(
            self.tr("Assembly “{0}” added.").format(name), 4000)

    def rename_assembly(self, row: int):
        h = self.project.assemblies[row]
        name, ok = QInputDialog.getText(
            self, self.tr("Rename assembly"), self.tr("Name:"), text=h.name)
        if ok and name.strip():
            h.name = name.strip()
            self._refresh_assembly_list()
            self.refresh_reports()

    def duplicate_assembly(self, row: int):
        import copy
        clone = copy.deepcopy(self.project.assemblies[row])
        clone.name = self.project.unique_name(
            self.tr("{0} copy").format(clone.name))
        self.project.assemblies.insert(row + 1, clone)
        self._active = row + 1
        self.harness = clone
        self._refresh_assembly_list()
        self._reload_scene()

    def remove_assembly(self, row: int):
        if len(self.project.assemblies) <= 1:
            QMessageBox.information(
                self, self.tr("Not allowed"),
                self.tr("The project must have at least one assembly."))
            return
        h = self.project.assemblies[row]
        if QMessageBox.question(
                self, self.tr("Remove assembly"),
                self.tr("Remove “{0}” from the project?\n(This does not "
                        "delete the copy saved in the assembly library.)")
                .format(h.name)) != QMessageBox.Yes:
            return
        self.project.assemblies.pop(row)
        self._active = max(0, min(self._active, len(self.project.assemblies) - 1))
        self.harness = self.project.assemblies[self._active]
        self._refresh_assembly_list()
        self._reload_scene()

    def save_assembly_to_library(self, row: int):
        h = self.project.assemblies[row]
        name, ok = QInputDialog.getText(
            self, self.tr("Save to assembly library"),
            self.tr("Name of the assembly in the library:"), text=h.name)
        if not ok or not name.strip():
            return
        import copy
        to_save = copy.deepcopy(h)
        to_save.name = name.strip()
        path = assembly_path_for(name.strip())
        if os.path.exists(path) and QMessageBox.question(
                self, self.tr("Already exists"),
                self.tr("There is already an assembly “{0}” in the library. "
                        "Replace it?").format(name.strip())) != QMessageBox.Yes:
            return
        to_save.save(path)
        self.statusBar().showMessage(
            self.tr("Assembly saved to the library: {0}").format(
                os.path.basename(path)), 5000)

    def add_assembly_from_library(self):
        items = discover_assemblies()
        if not items:
            QMessageBox.information(
                self, self.tr("Empty library"),
                self.tr("There are no saved assemblies yet.\nSave one with "
                        "right click ▸ “Save to assembly library”."))
            return
        names = [n for n, _ in items]
        name, ok = QInputDialog.getItem(
            self, self.tr("Add assembly from library"),
            self.tr("Assembly:"), names, 0, False)
        if not ok or not name:
            return
        path = dict(items)[name]
        try:
            h = Harness.load(path)            # copia independiente en el proyecto
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not load:\n{0}").format(exc))
            return
        h.name = self.project.unique_name(h.name or name)
        self._hydrate_assemblies([h])    # el archivo viene sin catálogo
        self.project.add_assembly(h)
        self._active = len(self.project.assemblies) - 1
        self.harness = h
        self._refresh_assembly_list()
        self._reload_scene()
        self.statusBar().showMessage(
            self.tr("Assembly “{0}” inserted.").format(h.name), 4000)

    def _build_library_dock(self) -> None:
        self.part_tree = PartTree(self.libraries)
        self.part_tree.itemDoubleClicked.connect(self._add_center)

        search = QLineEdit()
        search.setClearButtonEnabled(True)
        search.setPlaceholderText(self.tr("🔎 Search by type or part number…"))
        search.textChanged.connect(self.part_tree.apply_filter)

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

    def _build_props_dock(self) -> None:
        self.props = QWidget()
        self.props_layout = QVBoxLayout(self.props)
        self.props_layout.setAlignment(Qt.AlignTop)
        self.show_properties(None)
        dock = QDockWidget(self.tr("Properties"), self)
        dock.setWidget(self.props)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self._props_dock = dock

    def _build_reports_dock(self) -> None:
        self.tabs = QTabWidget()
        self.bom_table = QTableWidget()
        self.cut_table = QTableWidget()
        self.net_table = QTableWidget()
        for t in (self.bom_table, self.cut_table, self.net_table):
            t.setEditTriggers(QTableWidget.NoEditTriggers)
            t.horizontalHeader().setStretchLastSection(True)
        self.tabs.addTab(self.bom_table, self.tr("BOM"))
        self.tabs.addTab(self.cut_table, self.tr("Cut list"))
        self.tabs.addTab(self.net_table, self.tr("Netlist"))

        # barra superior: control de tamaño de letra de los reportes (sobre todo
        # para el BOM, donde a veces el texto no se alcanza a leer).
        bar = QWidget()
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(6, 2, 6, 2)
        hb.addWidget(QLabel(self.tr("Text:")))
        self.report_pt_spin = QSpinBox()
        self.report_pt_spin.setRange(theme.MIN_REPORT_PT, theme.MAX_REPORT_PT)
        self.report_pt_spin.setValue(self._report_pt)
        self.report_pt_spin.setSuffix(" pt")
        self.report_pt_spin.setToolTip(
            self.tr("Font size of the report tables"))
        self.report_pt_spin.valueChanged.connect(self._set_report_pt)
        hb.addWidget(self.report_pt_spin)
        hb.addStretch(1)

        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(self.tabs)

        dock = QDockWidget(self.tr("Reports"), self)
        dock.setWidget(wrap)
        self._reports_dock = dock
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self._apply_report_font()

    # ----- vista previa de PDF (panel a la derecha) -------------------
    def _build_preview_dock(self) -> None:
        """Panel de vista previa del PDF (mismas páginas que la exportación),
        con navegación por hojas, a la derecha. Se abre con Ctrl+P."""
        from PySide6.QtPrintSupport import QPrinter, QPrintPreviewWidget

        self._preview_printer = QPrinter(QPrinter.HighResolution)
        self._preview = QPrintPreviewWidget(self._preview_printer)
        self._preview.setSinglePageViewMode()
        self._preview.paintRequested.connect(self._render_preview)
        self._preview.previewChanged.connect(self._update_preview_pagelabel)

        bar = QWidget(); hb = QHBoxLayout(bar)
        hb.setContentsMargins(6, 3, 6, 3); hb.setSpacing(4)
        b_prev = QPushButton("◀"); b_prev.setFixedWidth(30)
        b_prev.setToolTip(self.tr("Previous sheet")); b_prev.clicked.connect(self._preview_prev)
        b_next = QPushButton("▶"); b_next.setFixedWidth(30)
        b_next.setToolTip(self.tr("Next sheet")); b_next.clicked.connect(self._preview_next)
        self._pv_page = QLabel("—")
        b_zout = QPushButton("－"); b_zout.setFixedWidth(30)
        b_zout.clicked.connect(self._preview.zoomOut)
        b_zin = QPushButton("＋"); b_zin.setFixedWidth(30)
        b_zin.clicked.connect(self._preview.zoomIn)
        b_fit = QPushButton(self.tr("Fit")); b_fit.clicked.connect(self._preview.fitInView)
        b_ref = QPushButton("⟳"); b_ref.setFixedWidth(30)
        b_ref.setToolTip(self.tr("Refresh the preview"))
        b_ref.clicked.connect(self.refresh_preview)
        self._pv_all = QCheckBox(self.tr("Whole project"))
        self._pv_all.toggled.connect(lambda _=False: self.refresh_preview())
        b_pdf = QPushButton(self.tr("Save PDF…")); b_pdf.clicked.connect(self._preview_save_pdf)
        for wdg in (b_prev, b_next, self._pv_page):
            hb.addWidget(wdg)
        hb.addSpacing(10)
        for wdg in (b_zout, b_zin, b_fit, b_ref):
            hb.addWidget(wdg)
        hb.addStretch(1)
        hb.addWidget(self._pv_all); hb.addWidget(b_pdf)

        wrap = QWidget(); v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        v.addWidget(bar); v.addWidget(self._preview, 1)

        dock = QDockWidget(self.tr("PDF preview"), self)
        dock.setWidget(wrap)
        self._preview_dock = dock
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self.tabifyDockWidget(self._reports_dock, dock)
        self._reports_dock.raise_()   # arranca mostrando Reportes

    def _render_preview(self, printer) -> None:
        """Callback de QPrintPreviewWidget: pinta las páginas (idénticas al PDF)."""
        assemblies = (self.project.assemblies if self._pv_all.isChecked()
                      else [self.harness])
        try:
            pdfexport._render_to_device(
                printer, assemblies, self._pdf_fields_base(),
                page_name=self.page_name, landscape=self.landscape,
                template=FrameTemplate.generic(self.project.logo),
                **self._pdf_text_opts())
        except Exception as exc:
            self.statusBar().showMessage(
                self.tr("Could not generate the preview: {0}").format(exc), 5000)

    def refresh_preview(self) -> None:
        if not hasattr(self, "_preview"):
            return
        pdfexport._apply_page(self._preview_printer, self.page_name, self.landscape)
        self._preview.updatePreview()
        self._update_preview_pagelabel()

    def _update_preview_pagelabel(self) -> None:
        try:
            self._pv_page.setText(
                f"{self._preview.currentPage()} / {self._preview.pageCount()}")
        except Exception:
            self._pv_page.setText("—")

    def _preview_prev(self) -> None:
        self._preview.setCurrentPage(max(1, self._preview.currentPage() - 1))

    def _preview_next(self) -> None:
        self._preview.setCurrentPage(
            min(self._preview.pageCount(), self._preview.currentPage() + 1))

    def toggle_preview(self) -> None:
        """Muestra/enfoca el panel de vista previa y lo regenera (Ctrl+P)."""
        self._preview_dock.show()
        self._preview_dock.raise_()
        self.refresh_preview()

    def _preview_save_pdf(self) -> None:
        whole = self._pv_all.isChecked()
        assemblies = self.project.assemblies if whole else [self.harness]
        name = f"{self.project.name if whole else self.harness.name}.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save PDF"), name, self.tr("PDF (*.pdf)"))
        if not path:
            return
        try:
            pdfexport.export_pdf(
                assemblies, path, self._pdf_fields_base(),
                page_name=self.page_name, landscape=self.landscape,
                template=FrameTemplate.generic(self.project.logo),
                **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Could not export the PDF:\n{0}").format(exc))
            return
        self.statusBar().showMessage(
            self.tr("PDF exported: {0}").format(path), 6000)

    def _apply_report_font(self) -> None:
        f = QFont()
        f.setPointSize(self._report_pt)
        for t in (self.bom_table, self.cut_table, self.net_table):
            t.setFont(f)
            t.resizeColumnsToContents()
            t.resizeRowsToContents()

    def _set_report_pt(self, pt: int) -> None:
        self._report_pt = int(pt)
        theme.save_report_pt(self._report_pt)
        self._apply_report_font()

    # ----- alinear / menú contextual del lienzo -----------------------
    def _fill_align_menu(self, menu, register_shortcut: bool = False) -> None:
        """Opciones de alineado (compartidas por Edición y el clic derecho).
        El atajo real solo se registra UNA vez (menú Edición); las copias del
        menú contextual lo muestran como texto para no duplicarlo."""
        if register_shortcut:
            self._act(menu, self.tr("By connected pins (straight wires)"),
                      QKeySequence("Ctrl+L"), self.align_connected_nodes)
        else:
            menu.addAction(self.tr("By connected pins (straight wires)")
                           + "\tCtrl+L")\
                .triggered.connect(self.align_connected_nodes)
        menu.addSeparator()
        for label, mode in ((self.tr("Top edges"), "top"),
                            (self.tr("Bottom edges"), "bottom"),
                            (self.tr("Left edges"), "left"),
                            (self.tr("Right edges"), "right"),
                            (self.tr("Horizontal centers"), "vcenter"),
                            (self.tr("Vertical centers"), "hcenter")):
            menu.addAction(label).triggered.connect(
                lambda _=False, m=mode: self.align_edge_nodes(m))
        menu.addSeparator()
        menu.addAction(self.tr("Distribute horizontally")).triggered.connect(
            lambda: self.align_edge_nodes("hdist"))
        menu.addAction(self.tr("Distribute vertically")).triggered.connect(
            lambda: self.align_edge_nodes("vdist"))

    def align_connected_nodes(self) -> None:
        moved = self.scene.align_connected()
        if moved:
            self.statusBar().showMessage(
                self.tr("{0} node(s) aligned by their connected pins")
                .format(moved), 4000)
        else:
            self.statusBar().showMessage(
                self.tr("Select 2+ nodes joined by wires to align them"), 4000)

    def align_edge_nodes(self, mode: str) -> None:
        n = self.scene.align_edge(mode)
        if not n:
            self.statusBar().showMessage(
                self.tr("Select at least 2 nodes to align (3 to distribute)"),
                4000)

    def show_canvas_menu(self, global_pos, scene_pos) -> None:
        """Menú contextual del lienzo (clic derecho): operaciones comunes
        sobre la selección + colocar elementos en el punto del clic."""
        sel = self.scene.selectedItems()
        movable = [it for it in sel if hasattr(it, "node_id")]
        menu = QMenu(self)

        a = menu.addAction(self.tr("Edit…") + "\tE")
        a.triggered.connect(self.edit_selected)
        a.setEnabled(len(sel) == 1)
        menu.addSeparator()

        a = menu.addAction(self.tr("Copy") + "\tCtrl+C")
        a.triggered.connect(self.copy_selection); a.setEnabled(bool(movable))
        a = menu.addAction(self.tr("Cut") + "\tCtrl+X")
        a.triggered.connect(self.cut_selection); a.setEnabled(bool(movable))
        a = menu.addAction(self.tr("Paste") + "\tCtrl+V")
        a.triggered.connect(self.paste_clipboard)
        a.setEnabled(bool(self._clipboard))
        menu.addSeparator()

        a = menu.addAction(self.tr("Flip horizontal") + "\tX")
        a.triggered.connect(self.flip_selected_h); a.setEnabled(bool(sel))
        a = menu.addAction(self.tr("Flip vertical") + "\tY")
        a.triggered.connect(self.flip_selected_v); a.setEnabled(bool(sel))
        al = menu.addMenu(self.tr("Align"))
        self._fill_align_menu(al)
        al.setEnabled(len(movable) >= 2)
        menu.addSeparator()

        col = menu.addMenu(self.tr("Place here"))
        col.addAction(self.tr("Free text…")).triggered.connect(
            lambda: self.add_text_note(scene_pos))
        col.addAction(self.tr("Assembly title block…")).triggered.connect(
            lambda: self.add_assembly_note(scene_pos))
        col.addAction(self.tr("Splice (wire junction)")).triggered.connect(
            lambda: self.add_splice_node(scene_pos))
        menu.addSeparator()

        a = menu.addAction(self.tr("Delete") + "\tDel")
        a.triggered.connect(self.scene.delete_selected)
        a.setEnabled(bool(sel))
        menu.exec(global_pos)

    # ----- toolbar / menu --------------------------------------------
    def _build_toolbar(self) -> None:
        tb = QToolBar(self.tr("Actions"))
        tb.setObjectName("main_toolbar")
        tb.setIconSize(QSize(22, 22))
        # con su nombre al lado: así se sabe en qué modo se está
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        # modos Diagrama / Armado (excluyentes, como esquema/PCB en KiCad)
        self._mode_group = QActionGroup(self)
        self._mode_group.setExclusive(True)
        self.act_mode_diagram = QAction(icons.diagram_icon(),
                                        self.tr("Diagram"), self)
        self.act_mode_diagram.setCheckable(True)
        self.act_mode_diagram.setShortcut("F6")
        self.act_mode_diagram.setToolTip(
            self.tr("Diagram mode: full layout of the assembly (F6)"))
        self.act_mode_diagram.triggered.connect(lambda: self.set_mode(0))
        self.act_mode_build = QAction(icons.build_icon(),
                                      self.tr("Build"), self)
        self.act_mode_build.setCheckable(True)
        self.act_mode_build.setShortcut("F7")
        self.act_mode_build.setToolTip(
            self.tr("Build mode: one fabrication sheet per cable (F7)"))
        self.act_mode_build.triggered.connect(lambda: self.set_mode(1))
        self.act_mode_crimp = QAction(icons.crimp_icon(),
                                      self.tr("Crimping"), self)
        self.act_mode_crimp.setCheckable(True)
        self.act_mode_crimp.setShortcut("F8")
        self.act_mode_crimp.setToolTip(
            self.tr("Crimping view: one sheet per jumper, with connector and "
                    "terminal images (F8)"))
        self.act_mode_crimp.triggered.connect(lambda: self.set_mode(2))
        self.act_mode_install = QAction(icons.install_icon(),
                                        self.tr("Installation"), self)
        self.act_mode_install.setCheckable(True)
        self.act_mode_install.setShortcut("F5")
        self.act_mode_install.setToolTip(
            self.tr("Installation mode: devices on the mounting plate of "
                    "an enclosure, wiring by steps (F5)"))
        self.act_mode_install.triggered.connect(lambda: self.set_mode(3))
        self.act_mode_system = QAction(icons.system_icon(),
                                       self.tr("System"), self)
        self.act_mode_system.setCheckable(True)
        self.act_mode_system.setChecked(True)
        self.act_mode_system.setShortcut("F4")
        self.act_mode_system.setToolTip(
            self.tr("System mode: enclosures, field devices and the cables "
                    "between them; start here and go down to each panel and "
                    "each cable (F4)"))
        self.act_mode_system.triggered.connect(lambda: self.set_mode(4))
        # de arriba hacia abajo: esquema del sistema → plancha de cada caja
        # → ensamblaje de cada cable (diagrama, armado, crimpado)
        for a in (self.act_mode_system, self.act_mode_install,
                  self.act_mode_diagram, self.act_mode_build,
                  self.act_mode_crimp):
            self._mode_group.addAction(a)
            tb.addAction(a)
        tb.addSeparator()
        # acciones principales con icono (estilo KiCad). Se irán agregando más
        # iconos conforme avance el proyecto.
        self._tb_action(tb, icons.new_icon(), self.tr("New"), self.new_file,
                        self.tr("New project"))
        self._tb_action(tb, icons.open_icon(), self.tr("Open"), self.open_file,
                        self.tr("Open project / harness"))
        self._tb_action(tb, icons.save_icon(), self.tr("Save"), self.save_file,
                        self.tr("Save project (Ctrl+S)"))
        # modos y archivo se ven siempre; lo que sigue es del diagrama y se
        # oculta en Sistema e Instalación (traen su propia barra)
        self.addToolBar(tb)
        self._main_tb = tb
        tb = QToolBar(self.tr("Diagram"))
        tb.setIconSize(QSize(22, 22))
        self._tb_action(tb, icons.preview_icon(), self.tr("Preview"),
                        self.toggle_preview,
                        self.tr("PDF preview in side panel (Ctrl+P)"))
        self._tb_action(tb, icons.pdf_icon(), self.tr("PDF"),
                        self.export_assembly_pdf,
                        self.tr("Export assembly to PDF"))
        self._tb_action(tb, icons.svg_icon(), self.tr("SVG"),
                        self.export_assembly_svg,
                        self.tr("Export assembly to SVG (vector)"))
        tb.addSeparator()
        self._tb_action(tb, icons.text_icon(), self.tr("Text"),
                        self.add_text_note,
                        self.tr("Add free text (annotation on the sheet)"))
        tb.addSeparator()
        self._tb_action(tb, icons.sync_icon(), self.tr("Update"),
                        self.update_from_libraries,
                        self.tr("Update components from the libraries "
                                "(pins, images, catalog)"))
        tb.addSeparator()
        self._tb_action(tb, icons.flip_h_icon(), self.tr("Flip H"),
                        self.flip_selected_h,
                        self.tr("Flip selection left↔right (X key)"))
        self._tb_action(tb, icons.flip_v_icon(), self.tr("Flip V"),
                        self.flip_selected_v,
                        self.tr("Flip selection top↔bottom (Y key)"))
        self._tb_action(tb, icons.fit_icon(), self.tr("Fit sheet"),
                        self.fit_page,
                        self.tr("Fit the sheet in the view (Space)"))
        tb.addSeparator()
        tb.addWidget(QLabel(self.tr(" Loose wire — AWG: ")))
        self.gauge_combo = QComboBox(); self.gauge_combo.addItems(AWG_SIZES)
        self.gauge_combo.setCurrentText(self.scene.default_gauge)
        self.gauge_combo.currentTextChanged.connect(
            lambda v: setattr(self.scene, "default_gauge", v))
        tb.addWidget(self.gauge_combo)
        tb.addWidget(QLabel(self.tr("  Color: ")))
        self.color_combo = QComboBox(); self.color_combo.addItems(WIRE_COLOR_CODES)
        self.color_combo.setCurrentText(self.scene.default_color)
        self.color_combo.currentTextChanged.connect(
            lambda v: setattr(self.scene, "default_color", v))
        tb.addWidget(self.color_combo)
        self.addToolBar(tb)
        self._diagram_tb = tb

    def _tb_action(self, tb, icon, text, slot, tip):
        a = QAction(icon, text, self)
        a.setToolTip(tip)
        a.triggered.connect(slot)
        tb.addAction(a)
        return a

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu(self.tr("&File"))
        self._act(m, self.tr("New project"), QKeySequence.New, self.new_file)
        self._act(m, self.tr("Open project / harness…"), QKeySequence.Open,
                  self.open_file)
        self._act(m, self.tr("Save project"), QKeySequence.Save, self.save_file)
        self._act(m, self.tr("Save project as…"), QKeySequence.SaveAs,
                  self.save_file_as)
        m.addSeparator()
        self._act(m, self.tr("Project information (author, version, logo)…"),
                  None, self.edit_project_info)
        self._act(m, self.tr("General component fields…"), None,
                  self.edit_field_templates)
        # configuración de hoja (documento/impresión)
        hoja = m.addMenu(self.tr("Sheet setup"))
        self._frame_act = QAction(self.tr("Show frame and title block"), self,
                                  checkable=True)
        self._frame_act.setChecked(self.show_frame)
        self._frame_act.triggered.connect(self._toggle_frame)
        hoja.addAction(self._frame_act); self.addAction(self._frame_act)
        hoja.addSeparator()
        smenu = hoja.addMenu(self.tr("Size"))
        self._page_size_group = QActionGroup(self)
        self._page_size_group.setExclusive(True)
        for nm in ("A4", "A3", "A2", "A1"):
            a = QAction(nm, self, checkable=True)
            a.setChecked(nm == self.page_name)
            a.triggered.connect(lambda _=False, n=nm: self._set_page_size(n))
            self._page_size_group.addAction(a); smenu.addAction(a)
        omenu = hoja.addMenu(self.tr("Orientation"))
        self._page_orient_group = QActionGroup(self)
        self._page_orient_group.setExclusive(True)
        for label, land in ((self.tr("Portrait"), False),
                            (self.tr("Landscape"), True)):
            a = QAction(label, self, checkable=True)
            a.setChecked(land == self.landscape)
            a.triggered.connect(lambda _=False, l=land: self._set_page_orient(l))
            self._page_orient_group.addAction(a); omenu.addAction(a)
        m.addSeparator()
        # exportar agrupado: PDF + SVG + CSV (las hojas incluidas se eligen
        # en Preferencias ▸ Impresión y exportación)
        ex = m.addMenu(self.tr("Export"))
        pdf = ex.addMenu(self.tr("PDF"))
        self._act(pdf, self.tr("PDF preview (panel)…"), QKeySequence.Print,
                  self.toggle_preview)
        self._act(pdf, self.tr("Print preview (dialog)…"), None,
                  self.preview_assembly_pdf)
        pdf.addSeparator()
        self._act(pdf, self.tr("Whole project…"), None, self.export_project_pdf)
        a = self._act(pdf, self.tr("Current assembly…"),
                      QKeySequence("Ctrl+Shift+P"), self.export_assembly_pdf)
        a.setWhatsThis(self.tr("Export assembly to PDF"))   # nombre en Atajos
        svg = ex.addMenu(self.tr("SVG (vector)"))
        self._act(svg, self.tr("Whole project…"), None, self.export_project_svg)
        a = self._act(svg, self.tr("Current assembly…"),
                      QKeySequence("Ctrl+Shift+E"), self.export_assembly_svg)
        a.setWhatsThis(self.tr("Export assembly to SVG"))   # nombre en Atajos
        inst = ex.addMenu(self.tr("Installation manual"))
        self._act(inst, self.tr("Print preview…"), None,
                  self.preview_install_manual)
        self._act(inst, self.tr("PDF…"), None, self.export_install_pdf)
        self._act(inst, self.tr("SVG (vector)…"), None, self.export_install_svg)
        csv = ex.addMenu(self.tr("CSV"))
        self._act(csv, self.tr("Purchasing BOM (totals)…"), None,
                  lambda: self._export(reports.purchase_bom_to_csv, "bom_compras"))
        self._act(csv, self.tr("Assembly BOM (what goes with what)…"), None,
                  lambda: self._export(reports.bom_to_csv, "bom_armado"))
        self._act(csv, self.tr("Cut list…"), None,
                  lambda: self._export(reports.cut_list_to_csv, "cutlist"))
        self._act(csv, self.tr("Netlist…"), None,
                  lambda: self._export(reports.netlist_to_csv, "netlist"))
        ex.addSeparator()
        self._act(ex, self.tr("Print settings…"), None,
                  lambda: self.open_settings(page="pdf"))

        e = self.menuBar().addMenu(self.tr("&Edit"))
        self._act(e, self.tr("Undo"), QKeySequence.Undo, self.undo)
        a_redo = self._act(e, self.tr("Redo"), QKeySequence.Redo, self.redo)
        a_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        e.addSeparator()
        # atajos acotados al lienzo para no pisar el copiar/pegar de los
        # campos de texto del panel de propiedades
        for text, seq, slot in (
                (self.tr("Copy"), QKeySequence.Copy, self.copy_selection),
                (self.tr("Cut"), QKeySequence.Cut, self.cut_selection),
                (self.tr("Paste"), QKeySequence.Paste, self.paste_clipboard)):
            a = QAction(text, self)
            a.setShortcut(seq)
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.triggered.connect(slot)
            e.addAction(a)
            # cada lienzo (diagrama, sistema, instalación) los recibe
            for v in (self.view, self.system_widget.view,
                      self.install_widget.view):
                v.addAction(a)
        e.addSeparator()
        self._act(e, self.tr("Delete selection"), QKeySequence.Delete,
                  self.delete_selection)
        e.addSeparator()
        self._diagram_edit_actions = [
            self._act(e, self.tr("Flip horizontal (X)"), None,
                      self.flip_selected_h),
            self._act(e, self.tr("Flip vertical (Y)"), None,
                      self.flip_selected_v)]
        e.addSeparator()
        self._act(e, self.tr("Cancel connection (Esc)"), None,
                  lambda: self.scene.cancel_pending())

        e.addSeparator()
        alinear = e.addMenu(self.tr("Align"))
        self._fill_align_menu(alinear, register_shortcut=True)

        # menú Colocar (estilo KiCad): lo que se agrega a la hoja
        col = self.menuBar().addMenu(self.tr("&Place"))
        self._place_menu = col
        n0 = len(col.actions())
        self._act(col, self.tr("Assembly title block…"), QKeySequence("Ctrl+B"),
                  self.add_assembly_note)
        self._act(col, self.tr("Free text…"), QKeySequence("Ctrl+T"),
                  self.add_text_note)
        self._act(col, self.tr("Splice (wire junction)"),
                  QKeySequence("Ctrl+J"), self.add_splice_node)

        # lo que Colocar trae en el Diagrama; en Sistema e Instalación se
        # cambia por las herramientas de ese modo (ver _fill_place_menu)
        self._diagram_place_actions = col.actions()[n0:]
        col.aboutToShow.connect(self._fill_place_menu)
        en = self.menuBar().addMenu(self.tr("&Assembly"))
        self._assembly_menu = en
        self._act(en, self.tr("New assembly"), QKeySequence("Ctrl+Shift+N"),
                  self.add_assembly)
        self._act(en, self.tr("Rename assembly…"), None,
                  lambda: self.rename_assembly(self._active))
        self._act(en, self.tr("Duplicate assembly"), QKeySequence("Ctrl+D"),
                  lambda: self.duplicate_assembly(self._active))
        self._act(en, self.tr("Revisions…"), None, self.edit_revisions)
        en.addSeparator()
        self._act(en, self.tr("Save current assembly…"), None,
                  self.save_current_assembly)
        self._act(en, self.tr("Add from assembly library…"), None,
                  self.add_assembly_from_library)
        self._act(en, self.tr("Save assembly to library…"), None,
                  lambda: self.save_assembly_to_library(self._active))
        en.addSeparator()
        self._act(en, self.tr("Remove assembly from project"), None,
                  lambda: self.remove_assembly(self._active))

        insp = self.menuBar().addMenu(self.tr("&Inspect"))
        self._act(insp, self.tr("Design Rules Checker (DRC)…"),
                  QKeySequence("Ctrl+Shift+D"), self.open_drc)
        lib = self.menuBar().addMenu(self.tr("&Library"))
        self._act(lib, self.tr("Library manager…"), None,
                  lambda: self.open_settings(page="libraries"))
        lib.addSeparator()
        self._act(lib, self.tr("New library…"), None, self.new_library)
        self._act(lib, self.tr("Import library (folder)…"), None,
                  self.import_library)
        self._act(lib, self.tr("Add library with nickname (table)…"), None,
                  self.add_library_with_nickname)
        self._act(lib, self.tr("Save library table to the project…"), None,
                  self.save_library_table_to_project)
        self._act(lib, self.tr("New component…"), None,
                  self.open_component_editor)
        self._act(lib, self.tr("New enclosure (SVG from Inkscape)…"), None,
                  self.open_enclosure_editor)
        lib.addSeparator()
        self._act(lib, self.tr("Update components from libraries…"),
                  QKeySequence("Ctrl+F5"), self.update_from_libraries)
        self._act(lib, self.tr("Package images into the project (portable)…"),
                  None, self.package_project_images)
        self._act(lib, self.tr("Open libraries folder…"), None,
                  self.reveal_libraries_root)

        v = self.menuBar().addMenu(self.tr("&View"))
        v.addAction(self.act_mode_system)
        v.addAction(self.act_mode_install)
        v.addAction(self.act_mode_diagram)
        v.addAction(self.act_mode_build)
        v.addAction(self.act_mode_crimp)
        v.addSeparator()
        self._fit_page_action = self._act(
            v, self.tr("Fit sheet in view (Space)"), None, self.fit_page)
        v.addSeparator()
        panels = v.addMenu(self.tr("Panels"))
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
        pr = self.menuBar().addMenu(self.tr("&Preferences"))
        self._act(pr, self.tr("Preferences…"), QKeySequence("Ctrl+,"),
                  lambda: self.open_settings())

    def _act(self, menu, text, shortcut, slot):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(shortcut)
        a.triggered.connect(slot)
        menu.addAction(a); self.addAction(a)
        return a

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
    def _frame_fields(self) -> dict:
        from datetime import date
        return {
            "project": self.project.name,
            "assembly": display_name(self.harness),
            "author": self.project.author,
            "version": self.project.version,
            "logo": self.project.logo,
            "date": date.today().isoformat(),
            **revision_fields(self.harness),
        }

    def edit_revisions(self) -> None:
        """Revisiones A/B/C del ensamblaje activo (salen en el cajetín)."""
        dlg = RevisionsDialog(self.harness, display_name(self.harness),
                              self.project.author, self)
        if not dlg.exec():
            return
        self._apply_page_to_scene()
        self.scene.update()
        self._commit_snapshot()
        self._mark_dirty()
        rev = revision_current(self.harness)
        self.statusBar().showMessage(
            self.tr("Current revision: {0}").format(rev) if rev
            else self.tr("No revisions"), 4000)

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

    # ----- voltear / encajar (toolbar) -------------------------------
    def flip_selected_h(self) -> None:
        self.scene.flip_selected("h")

    def flip_selected_v(self) -> None:
        self.scene.flip_selected("v")

    def fit_page(self) -> None:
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
        if comp is not None and comp.kind == "enclosure":
            self.statusBar().showMessage(
                self.tr("Enclosures go in the System view"), 4000)
            return
        if comp:
            self.scene.add_component(comp, pos)

    # ----- cajetin de ensamblaje --------------------------------------
    def add_assembly_note(self, pos=None) -> None:
        note = Note()
        opts = reports.assembly_field_options(self.harness,
                                              self.project.field_templates)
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
        opts = reports.assembly_field_options(self.harness,
                                              self.project.field_templates)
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

    def _load_all_libraries(self) -> None:
        """Reconstruye self.libraries en este orden de PRIORIDAD de apodo:
        estándar embebida → tabla del PROYECTO → tabla GLOBAL → rutas heredadas
        del gestor → autodescubrimiento de ``librerias/``. El primer apodo gana,
        así la tabla del proyecto manda sobre el autodescubrimiento."""
        libs: list[ComponentLibrary] = ComponentLibrary.load_builtins()
        seen_dirs: set[str] = {os.path.abspath(b.directory) for b in libs
                               if b.directory}
        seen_nicks: set[str] = {b.name for b in libs}
        proj_dir = self._project_dir()

        # entradas con apodo EXPLÍCITO: proyecto (prioridad) + global
        entries: list[tuple[str, str]] = []
        if proj_dir:
            entries += load_project_table(proj_dir).resolved(proj_dir)
        entries += load_global_table().resolved(proj_dir)
        # compat: rutas heredadas sin apodo (apodo = nombre de carpeta)
        for p in self.library_paths:
            entries.append(
                (os.path.basename(os.path.abspath(p.rstrip("/\\"))), p))

        for nick, d in entries:
            if not nick or not d or not os.path.isdir(d):
                continue
            ap = os.path.abspath(d)
            if ap in seen_dirs or nick in seen_nicks:
                continue
            try:
                libs.append(ComponentLibrary.load(d, name=nick))
                seen_dirs.add(ap)
                seen_nicks.add(nick)
            except Exception:
                pass

        # autodescubrimiento de la carpeta estándar ``librerias/``
        for lib in discover_libraries():
            ap = os.path.abspath(lib.directory)
            if ap in seen_dirs or lib.name in seen_nicks:
                continue
            libs.append(lib)
            seen_dirs.add(ap)
            seen_nicks.add(lib.name)

        self.libraries = libs
        register_libraries(libs)   # mapa nickname->carpeta para resolver imágenes
        installdraw.set_terminal_lookup(self._terminal_spec)
        if hasattr(self, "install_widget"):
            self.install_widget.refresh_terminals()
        if hasattr(self, "part_tree"):
            self.part_tree.libraries = self.libraries
            self._refresh_library_views()

    def _refresh_library_views(self) -> None:
        """Árbol de componentes y selector visual, tras cambiar librerías."""
        self.part_tree.libraries = self.libraries
        self.part_tree.populate()
        panel = getattr(self, "library_panel", None)
        if panel is not None:
            panel.set_libraries(self.libraries)

    def add_library_with_nickname(self):
        """Agrega una librería a la tabla GLOBAL con un apodo explícito (estilo
        KiCad): la carpeta puede llamarse distinto al apodo y vivir donde sea."""
        d = QFileDialog.getExistingDirectory(
            self, self.tr("Library folder (any location)"))
        if not d:
            return
        default = os.path.basename(d.rstrip("/\\")) or self.tr("Library")
        nick, ok = QInputDialog.getText(
            self, self.tr("Library nickname"),
            self.tr("Nickname used to reference it in projects:"),
            text=default)
        if not ok or not nick.strip():
            return
        nick = nick.strip()
        table = load_global_table()
        table.add(nick, portable_table_path(d))
        table.save()
        self._load_all_libraries()
        self.scene.rebuild()
        self.statusBar().showMessage(
            self.tr("Library “{0}” added to the global table.").format(nick),
            5000)

    def save_library_table_to_project(self):
        """Escribe la tabla de librerías DENTRO de la carpeta del proyecto, con
        rutas portables (${PROJ}/${LIBS}). Así el proyecto lleva consigo a qué
        apodos resolver, aunque la otra PC tenga las carpetas en otro sitio."""
        proj_dir = self._project_dir()
        if not proj_dir:
            QMessageBox.information(
                self, self.tr("Library table"),
                self.tr("First save the project as a folder ({0}).\n\nThe "
                        "per-project table is stored next to the {0} "
                        "file.").format(PROJECT_EXT))
            return
        table = LibraryTable(source_path=project_table_path(proj_dir))
        builtin_names = ComponentLibrary.builtin_names()
        for lib in self.libraries:
            if lib.name in builtin_names or not lib.directory:
                continue   # la estándar va embebida; no se tabula
            table.add(lib.name,
                      portable_table_path(lib.directory, project_dir=proj_dir))
        table.save()
        QMessageBox.information(
            self, self.tr("Library table"),
            self.tr("Table saved in the project ({0} library/ies):\n{1}\n\n"
                    "When opening the project on another PC, libraries will "
                    "be resolved by nickname using this table.")
            .format(len(table.entries), table.source_path))

    def load_library(self):
        d = QFileDialog.getExistingDirectory(
            self, self.tr("External library folder"))
        if d:
            self.libraries.append(ComponentLibrary.load(d))
            register_libraries(self.libraries)   # registra nickname->carpeta
            self._refresh_library_views()
            self.scene.rebuild()                  # ya resuelve imágenes nuevas
            self.statusBar().showMessage(
                self.tr("Library loaded: {0}").format(d), 4000)

    def new_library(self):
        name, ok = QInputDialog.getText(self, self.tr("New library"),
                                        self.tr("Library name:"))
        if not ok or not name.strip():
            return
        std = ensure_libraries_root()
        # elegir DÓNDE crearla (por defecto, la carpeta estándar; puede ser
        # cualquier carpeta, p.ej. una que hayas agregado en el gestor).
        parent = QFileDialog.getExistingDirectory(
            self, self.tr("Folder where the library will be created "
                          "(default: the standard one)"), std)
        if not parent:
            return
        from ..model.library import _slug
        path = os.path.join(parent, _slug(name.strip()))
        os.makedirs(path, exist_ok=True)
        # si se crea FUERA de la carpeta estándar, registrar su ruta para que
        # persista entre sesiones, se cargue al arrancar y aparezca en
        # "Guardar en" del editor de componentes.
        if os.path.abspath(parent) != os.path.abspath(std):
            if path not in self.library_paths:
                self.library_paths.append(path)
                theme.save_library_paths(self.library_paths)
        self._load_all_libraries()
        self.statusBar().showMessage(
            self.tr("Library created: {0}").format(path), 6000)

    def import_library(self):
        d = QFileDialog.getExistingDirectory(
            self, self.tr("Library folder to import (it will be copied into "
                          "librerias/)"))
        if not d:
            return
        try:
            lib = import_library_folder(d)
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not import:\n{0}").format(exc))
            return
        self.libraries.append(lib)
        register_libraries(self.libraries)   # registra nickname->carpeta
        self._refresh_library_views()
        self.scene.rebuild()                  # resuelve ya las imágenes del proyecto
        self.statusBar().showMessage(
            self.tr("Library imported: {0} ({1} components)")
            .format(lib.name, len(lib)), 5000)

    def reveal_libraries_root(self):
        QMessageBox.information(
            self, self.tr("Libraries folder"),
            self.tr("Shareable libraries live in:\n\n{0}\n\nEach subfolder is "
                    "one library. Copy someone else's folder there (or use "
                    "“Import library”) and restart to see it.")
            .format(ensure_libraries_root()))

    def open_component_editor(self):
        dlg = ComponentEditorDialog(self.libraries, self)
        if dlg.exec() and dlg.saved_library is not None:
            self._refresh_library_views()
            self.statusBar().showMessage(
                self.tr("Component saved to its JSON file."), 4000)

    def open_enclosure_editor(self, lib=None, component=None,
                              edit_library=None) -> None:
        """Gabinete nuevo (o editado): medidas, dibujo SVG y salidas."""
        from ..view.enclosure_editor import EnclosureEditorDialog
        dlg = EnclosureEditorDialog(self.libraries, self, component=component,
                                    edit_library=edit_library)
        if lib is not None and edit_library is None:
            i = dlg.lib_combo.findData(lib)
            if i >= 0:
                dlg.lib_combo.setCurrentIndex(i)
        if dlg.exec() and dlg.saved_library is not None:
            register_libraries(self.libraries)
            self._refresh_library_views()
            self.system_widget.refresh()
            self.statusBar().showMessage(
                self.tr("Enclosure saved in “{0}”.").format(
                    dlg.saved_library.name), 5000)

    # ----- edicion de componentes de libreria ------------------------
    def edit_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        if comp.kind == "enclosure":
            self.open_enclosure_editor(component=comp, edit_library=lib)
            return
        old_pn = comp.part_number
        dlg = ComponentEditorDialog(self.libraries, self,
                                    component=comp, edit_library=lib)
        if dlg.exec() and dlg.saved_library is not None:
            # propaga los cambios a las instancias ya colocadas (sin re-arrastrar)
            n = self._propagate_part_to_instances(dlg.saved_component, old_pn)
            self._refresh_library_views()
            self.scene.rebuild()
            self.refresh_reports()
            self.statusBar().showMessage(
                self.tr("Component updated in “{0}” · {1} instance(s) "
                        "synchronized.").format(lib.name, n), 5000)

    def _apply_part_to_instance(self, inst, part) -> None:
        """Vuelca los valores de catalogo de un Part de libreria a una instancia.
        Respeta los datos propios de la instancia (ref, posicion, longitud,
        nombres de pin). La imagen se guarda RELATIVA + nickname (portable)."""
        inst.sku = part.sku
        inst.part_number = part.part_number
        inst.manufacturer = part.manufacturer
        inst.description = part.description
        inst.image = part.image          # relativa a la librería (portable)
        inst.library = getattr(part, "library", "")
        # los params de librería son la base; los valores por instancia
        # (p.ej. campos generales del proyecto) NUNCA se pisan
        inst.params = {**dict(getattr(part, "params", {})),
                       **(inst.params or {})}
        if part.kind == "connector":
            inst.color = part.color
            inst.terminal = part.terminal
            inst.terminal_desc = part.terminal_desc
            # resincroniza la cantidad y numeración de pines (preserva ids ⇒ no
            # rompe conexiones cuyo índice siga existiendo). Las conexiones que
            # queden huérfanas se limpian con Harness.prune_orphan_wires.
            # El auxiliar no: tiene tantos pines como conductores le llegan.
            if not is_placeholder(inst.part_number):
                inst.resync_pins(list(part.pins))
        elif part.kind == "cable":
            inst.cable_type = part.cable_type
            inst.gauge = part.gauge
            inst.conductor_colors = list(part.conductor_colors)
        elif part.kind == "terminal":
            inst.orientation = part.orientation

    def _hydrate_instance(self, inst, part) -> None:
        """Rellena los campos de CATÁLOGO de una instancia desde su Part de
        librería SIN tocar la topología: los pines/conductores guardados
        mandan (las conexiones dependen de ellos); sincronizarlos es la
        acción explícita «Actualizar desde librerías» (F5)."""
        inst.sku = part.sku
        inst.manufacturer = part.manufacturer
        inst.description = part.description
        inst.image = part.image
        inst.params = {**dict(getattr(part, "params", {})),
                       **(inst.params or {})}
        if part.kind == "connector":
            inst.color = part.color
            inst.terminal = part.terminal
            inst.terminal_desc = part.terminal_desc
        elif part.kind == "cable":
            inst.cable_type = part.cable_type
            inst.gauge = part.gauge
            # los colores solo se refrescan si la cantidad coincide
            if len(part.conductor_colors) == len(inst.conductor_colors):
                inst.conductor_colors = list(part.conductor_colors)

    def _hydrate_assemblies(self, assemblies) -> set[str]:
        """Rehidrata el catálogo de las instancias de los ensamblajes dados
        (los archivos van «slim»: no duplican los datos de la librería).
        Devuelve los part numbers que no se encontraron."""
        missing: set[str] = set()
        for h in assemblies:
            for kind, insts in (("connector", h.connectors),
                                ("cable", h.cables)):
                for inst in insts:
                    if not inst.part_number:
                        continue
                    part = self._find_part_for(
                        kind, getattr(inst, "library", ""), inst.part_number)
                    if part is None:
                        missing.add(inst.part_number)
                        continue
                    self._hydrate_instance(inst, part)
        return missing

    def _propagate_part_to_instances(self, part, old_pn: str) -> int:
        """Vuelca los valores de catalogo a las instancias colocadas con el part
        number anterior (en el ensamblaje activo)."""
        if part is None:
            return 0
        is_conn = part.kind == "connector"
        pool = self.harness.connectors if is_conn else self.harness.cables
        count = 0
        for inst in pool:
            if inst.part_number != old_pn:
                continue
            self._apply_part_to_instance(inst, part)
            count += 1
        if count:
            self.harness.prune_orphan_wires()   # por si cambió la cantidad de pines
        return count

    def _find_part_for(self, kind: str, library: str, part_number: str):
        """Busca el Part de catalogo para una instancia. Prioriza la libreria
        con el nickname indicado; si no, cae a cualquier libreria que tenga ese
        part number (para instancias antiguas sin nickname)."""
        # apodos antiguos: "Gabinete" → "Equipos de tablero"; "Estándar" se
        # repartió por tipo y se resuelve por número de parte
        library = LEGACY_LIBRARY_NAMES.get(library, library)
        if library:
            for lib in self.libraries:
                if lib.name == library:
                    p = lib.find_part(kind, part_number)
                    if p is not None:
                        return p
        for lib in self.libraries:
            p = lib.find_part(kind, part_number)
            if p is not None:
                return p
        return None

    def update_from_libraries(self) -> None:
        """Re-sincroniza TODAS las instancias del proyecto con las librerias
        cargadas, emparejando por (nickname, part number). Util tras copiar el
        proyecto a otra PC: migra imagenes a relativas y refresca catalogo."""
        updated = 0
        missing: set[str] = set()
        pools = [("connector", lambda h: all_items(h, "connectors")),
                 ("cable", lambda h: all_items(h, "cables"))]
        for h in self.project.assemblies:
            for kind, getter in pools:
                for inst in getter(h):
                    pn = inst.part_number
                    if not pn:
                        continue
                    part = self._find_part_for(
                        kind, getattr(inst, "library", ""), pn)
                    if part is None:
                        missing.add(pn)
                        continue
                    self._apply_part_to_instance(inst, part)
                    updated += 1
            h.prune_orphan_wires()   # limpia conexiones rotas por cambios de pines
        # equipos de las planchas (modo Instalación): huella y bornes
        self._sync_install_project()
        updated += self.install_widget.sync_all_from_libraries()
        self.scene.rebuild()
        self.refresh_reports()
        msg = self.tr("{0} instance(s) synchronized with the "
                      "libraries.").format(updated)
        if missing:
            faltan = ", ".join(sorted(missing)[:8])
            extra = "…" if len(missing) > 8 else ""
            QMessageBox.information(
                self, self.tr("Update from libraries"),
                self.tr("{0}\n\nNot found in any loaded library ({1} part "
                        "number/s):\n{2}{3}\n\nImport the corresponding "
                        "library and try again.")
                .format(msg, len(missing), faltan, extra))
        else:
            self.statusBar().showMessage(msg, 6000)

    def package_project_images(self) -> None:
        """OPCIONAL: copia las imágenes usadas dentro de ``<proyecto>/cache`` para
        que el proyecto abra en otra PC aunque no tenga las librerías. No se hace
        al guardar; es una acción explícita ("archivar/empaquetar")."""
        if (not self.current_path or
                os.path.splitext(self.current_path)[1].lower() != PROJECT_EXT):
            QMessageBox.information(
                self, self.tr("Package images"),
                self.tr("First save the project as a folder ({0}).\n\n"
                        "Packaging copies the images in use into the project "
                        "folder so it opens on another PC without the "
                        "libraries.").format(PROJECT_EXT))
            return
        project_dir = os.path.dirname(self.current_path)
        seen: set[tuple[str, str]] = set()
        copied = 0
        missing: set[str] = set()
        for h in self.project.assemblies:
            insts = list(h.connectors) + list(h.cables)
            for inst in insts:
                lib = getattr(inst, "library", "")
                img = getattr(inst, "image", "")
                if not img or os.path.isabs(img):
                    continue
                key = (lib, img)
                if key in seen:
                    continue
                seen.add(key)
                if package_image_into_project(lib, img, project_dir):
                    copied += 1
                else:
                    missing.add(f"{lib}:{img}" if lib else img)
        extra = ""
        if missing:
            faltan = ", ".join(sorted(missing)[:6])
            mas = "…" if len(missing) > 6 else ""
            extra = self.tr("\n\n{0} image(s) could not be resolved (import "
                            "those libraries and retry):\n{1}{2}").format(
                len(missing), faltan, mas)
        QMessageBox.information(
            self, self.tr("Package images"),
            self.tr("Packaged into “{0}/cache”: {1} image(s).").format(
                os.path.basename(project_dir), copied)
            + (extra if extra else
               self.tr("\n\nThe project now opens with its images even if "
                       "the other PC does not have the libraries.")))

    def duplicate_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        import copy
        clone = copy.deepcopy(comp)
        clone.image = comp.image_abs()   # absoluta: se re-importará al guardar
        fp = getattr(clone, "footprint", None)
        if fp and fp.get("image") and comp.source_path:
            # la imagen de la huella también se copia a la librería destino
            fp["image"] = resolve_image(fp["image"],
                                        os.path.dirname(comp.source_path))
        clone.source_path = ""
        clone.part_number = comp.part_number + self.tr("-copy")
        if comp.kind == "enclosure":
            self.open_enclosure_editor(lib=lib, component=clone)
            return
        dlg = ComponentEditorDialog(self.libraries, self, component=clone)
        if dlg.exec() and dlg.saved_library is not None:
            self._refresh_library_views()
            self.statusBar().showMessage(self.tr("Component duplicated."), 4000)

    def delete_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        if QMessageBox.question(
                self, self.tr("Delete component"),
                self.tr("Delete “{0}” from the “{1}” library?\nIts JSON file "
                        "will be deleted (already placed instances are "
                        "kept).").format(comp.part_number, lib.name)
                ) != QMessageBox.Yes:
            return
        lib.remove_component(comp)
        self._refresh_library_views()
        self.statusBar().showMessage(
            self.tr("Component removed from the library."), 4000)

    # ----- subgrupos (categorías) ------------------------------------
    def _lib_comps(self, lib, kind):
        return {"connector": lib.connectors, "cable": lib.cables,
                "terminal": lib.terminals}[kind]

    def _category_members(self, lib, kind, path):
        """Componentes en la categoría exacta o en cualquier subcategoría."""
        return [c for c in self._lib_comps(lib, kind)
                if c.category == path or c.category.startswith(path + "/")]

    def delete_library_category(self, lib, kind, path):
        if lib is None:
            return
        comps = self._category_members(lib, kind, path)
        if not comps:
            return
        if QMessageBox.question(
                self, self.tr("Delete subgroup"),
                self.tr("Delete the “{0}” subgroup and its {1} component(s) "
                        "from “{2}”?\nTheir JSON files will be deleted "
                        "(already placed instances are kept).")
                .format(path, len(comps), lib.name)) != QMessageBox.Yes:
            return
        for c in list(comps):
            lib.remove_component(c)
        self._refresh_library_views()
        self.statusBar().showMessage(
            self.tr("Subgroup “{0}” deleted ({1} components).")
            .format(path, len(comps)), 4000)

    def rename_library_category(self, lib, kind, path):
        if lib is None:
            return
        comps = self._category_members(lib, kind, path)
        if not comps:
            return
        segs = path.split("/")
        new_leaf, ok = QInputDialog.getText(
            self, self.tr("Rename subgroup"), self.tr("New subgroup name:"),
            text=segs[-1])
        if not ok:
            return
        new_leaf = new_leaf.strip().replace("/", "-")
        if not new_leaf:
            return
        new_path = "/".join(segs[:-1] + [new_leaf])
        if new_path == path:
            return
        for c in comps:
            c.category = new_path + c.category[len(path):]
            lib.save_component(c)
        self._refresh_library_views()
        self.statusBar().showMessage(
            self.tr("Subgroup renamed to “{0}”.").format(new_path), 4000)

    def delete_library(self, lib):
        if lib is None:
            return
        from ..model.library import LIBRARIES_ROOT
        root = os.path.abspath(LIBRARIES_ROOT)
        d = os.path.abspath(lib.directory)
        # solo librerías de usuario (dentro de librerias/); la estándar se protege
        if not d.startswith(root + os.sep):
            QMessageBox.information(
                self, self.tr("Not editable"),
                self.tr("The standard library cannot be deleted.\nOnly user "
                        "libraries (inside the “librerias/” folder)."))
            return
        if QMessageBox.question(
                self, self.tr("Delete library"),
                self.tr("Delete the “{0}” library and its WHOLE folder?\n\n"
                        "{1}\n\nThis action cannot be undone.")
                .format(lib.name, d)) != QMessageBox.Yes:
            return
        import shutil
        try:
            shutil.rmtree(d)
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Error"),
                                self.tr("Could not delete:\n{0}").format(exc))
            return
        if lib in self.libraries:
            self.libraries.remove(lib)
        self._refresh_library_views()
        self.statusBar().showMessage(
            self.tr("Library “{0}” deleted.").format(lib.name), 4000)

    # ----- propiedades -----------------------------------------------
    def _clear_props(self):
        while self.props_layout.count():
            w = self.props_layout.takeAt(0).widget()
            if w:
                w.hide()            # si no, se ve hasta que Qt lo borra
                w.deleteLater()

    def _form(self):
        wrap = QWidget(); form = QFormLayout(wrap)
        self.props_layout.addWidget(wrap)
        return form

    def show_properties(self, obj):
        self._clear_props()
        if obj is None:
            lbl = QLabel(self.tr("No selection.\nSelect a connector, a "
                                 "cable or a wire."))
            lbl.setStyleSheet("color:#90a4ae;")
            self.props_layout.addWidget(lbl)
        elif isinstance(obj, Connector):
            self._props_connector(obj)
        elif isinstance(obj, Cable):
            self._props_cable(obj)
        elif isinstance(obj, Splice):
            self._props_splice(obj)
        elif isinstance(obj, Wire):
            self._props_wire(obj)
        elif isinstance(obj, Note):
            self._props_note(obj)
        elif isinstance(obj, TextNote):
            self._props_text(obj)

    def _terminal_options(self) -> list[str]:
        """PNs de terminales disponibles en todas las librerías cargadas."""
        seen: set[str] = set()
        result: list[str] = []
        for lib in self.libraries:
            for t in getattr(lib, "terminals", []):
                if t.part_number and t.part_number not in seen:
                    seen.add(t.part_number)
                    result.append(t.part_number)
        for lib in self.libraries:
            for conn in getattr(lib, "connectors", []):
                if conn.terminal and conn.terminal not in seen:
                    seen.add(conn.terminal)
                    result.append(conn.terminal)
        return sorted(result)

    def _connector_terminal_options(self, part_number: str) -> list[str]:
        """Terminales compatibles para este conector (definidos en su entrada de librería).
        Si no tiene lista propia, devuelve todos los terminales de la librería."""
        for lib in self.libraries:
            part = lib.find_connector(part_number)
            if part and getattr(part, "compatible_terminals", []):
                return list(part.compatible_terminals)
        return self._terminal_options()

    def _terminal_descs(self) -> dict[str, str]:
        """Mapa PN de terminal -> descripción (de TerminalPart o del conector)."""
        desc: dict[str, str] = {}
        for lib in self.libraries:
            for t in getattr(lib, "terminals", []):
                if t.part_number and t.description and not desc.get(t.part_number):
                    desc[t.part_number] = t.description
            for conn in getattr(lib, "connectors", []):
                if conn.terminal and conn.terminal_desc and not desc.get(conn.terminal):
                    desc[conn.terminal] = conn.terminal_desc
        return desc

    def _terminal_choices(self, part_number: str) -> list[tuple[str, str]]:
        """Terminales válidos para este conector como (PN, etiqueta legible)."""
        desc = self._terminal_descs()
        out: list[tuple[str, str]] = []
        for pn in self._connector_terminal_options(part_number):
            d = desc.get(pn, "")
            out.append((pn, f"{pn} — {d}" if d else pn))
        return out

    def _stock_cables(self) -> list[tuple[str, str]]:
        """Cables de stock como (part_number, etiqueta tipo) para el combo."""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for lib in self.libraries:
            for cp in sorted(lib.cables, key=lambda x: x.type_label()):
                if cp.part_number and cp.part_number not in seen:
                    seen.add(cp.part_number)
                    out.append((cp.part_number, f"{cp.type_label()} · {cp.part_number}"))
        for cab in self.harness.cables:
            if cab.part_number and cab.part_number not in seen:
                seen.add(cab.part_number)
                out.append((cab.part_number, f"{cab.type_label()} · {cab.part_number}"))
        return out

    def _source_cable_colors(self, pn: str) -> list[str]:
        """Códigos de color de conductor disponibles en el cable de origen."""
        for lib in self.libraries:
            cp = lib.find_cable(pn)
            if cp:
                return list(cp.conductor_colors)
        for cab in self.harness.cables:
            if cab.part_number == pn:
                return list(cab.conductor_colors)
        return []

    def _set_wire_source(self, w, combo):
        pn = combo.currentData()
        if pn:
            colors = self._source_cable_colors(pn)
            if colors and w.color not in colors:
                QMessageBox.warning(
                    self, self.tr("Color not available"),
                    self.tr("You cannot cut this jumper from the “{0}” "
                            "cable:\nit has no conductor of color {1}.\n\n"
                            "Available colors: {2}.")
                    .format(pn, w.color, ", ".join(colors)))
                idx = combo.findData(w.source_cable)
                combo.blockSignals(True)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
                combo.blockSignals(False)
                return
        w.source_cable = pn
        self.refresh_reports()

    def _find_library_part(self, kind, pn):
        for lib in self.libraries:
            part = lib.find_part(kind, pn)
            if part:
                return lib, part
        return None, None

    def _edit_in_library_row(self, kind, pn):
        wrap = QWidget(); row = QHBoxLayout(wrap); row.setContentsMargins(0, 0, 0, 0)
        lib, part = self._find_library_part(kind, pn)
        if part is None:
            lbl = QLabel(self.tr("(not in a loaded library)"))
            lbl.setStyleSheet("color:#90a4ae;")
            row.addWidget(lbl)
        else:
            btn = QPushButton(self.tr("Edit “{0}” in {1}…").format(pn, lib.name))
            btn.clicked.connect(lambda: self.edit_library_component(lib, part))
            row.addWidget(btn)
        return wrap

    def _props_connector(self, c: Connector):
        self.props_layout.addWidget(QLabel(
            self.tr("<b>Connector {0}</b>").format(c.ref)))
        form = self._form()
        ref = QLineEdit(c.ref)
        ref.editingFinished.connect(lambda: (setattr(c, "ref", ref.text()), self._repaint()))
        form.addRow(self.tr("Reference"), ref)
        form.addRow("SKU", QLabel(c.sku or "—"))
        form.addRow(self.tr("Part number"), QLabel(c.part_number or "—"))
        form.addRow(self.tr("Manufacturer"), QLabel(c.manufacturer or "—"))
        form.addRow(self.tr("Description"), QLabel(c.description or "—"))
        if c.location:
            form.addRow(self.tr("Goes on"), QLabel(c.location))
        side = QComboBox()
        for label, val in SIDE_LABELS:
            side.addItem(self.tr(label), val)
        side.setCurrentIndex(_SIDE_VALUES.index(c.side) if c.side in _SIDE_VALUES else 0)
        side.currentIndexChanged.connect(lambda: self._set_side(c, side.currentData()))
        form.addRow(self.tr("Cable exit side"), side)
        if c.terminal or c.terminal_desc:
            t_info = c.terminal
            if c.terminal_desc:
                t_info = f"{t_info}  ({c.terminal_desc})" if t_info else c.terminal_desc
            lbl = QLabel(t_info)
            lbl.setStyleSheet("color:#90a4ae;")
            form.addRow(self.tr("Terminal (library)"), lbl)
        form.addRow(self.tr("Library"),
                    self._edit_in_library_row("connector", c.part_number))
        self._general_fields_rows(form, c)

        self.props_layout.addWidget(QLabel(
            self.tr("<b>Pins</b>  (signal · terminal):")))
        term_choices = self._terminal_choices(c.part_number)
        inherit_lbl = (self.tr("(inherits: {0})").format(c.terminal)
                       if c.terminal
                       else self.tr("(inherits — connector without terminal)"))
        for pin in c.pins:
            wrap = QWidget(); row = QHBoxLayout(wrap); row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(QLabel(f"  {pin.number}"))
            sig_edit = QLineEdit(pin.name)
            sig_edit.setPlaceholderText(self.tr("signal…"))
            sig_edit.editingFinished.connect(
                lambda e=sig_edit, p=pin: (setattr(p, "name", e.text()), self._repaint()))
            row.addWidget(sig_edit, 2)

            # selector restringido a la lista de la librería (sin texto libre)
            term_combo = QComboBox()
            term_combo.addItem(inherit_lbl, "")     # vacío = hereda del conector
            term_combo.addItem(self.tr("No terminal"), "-")  # explícitamente sin terminal
            for pn, label in term_choices:
                term_combo.addItem(label, pn)
            cur = pin.terminal.strip()
            idx = term_combo.findData(cur)
            if idx < 0 and cur not in ("", "-"):
                # PN heredado de un proyecto previo que ya no está en la librería
                term_combo.addItem(
                    self.tr("{0}  (not in library)").format(cur), cur)
                idx = term_combo.count() - 1
            term_combo.setCurrentIndex(max(idx, 0))
            term_combo.setToolTip(self.tr(
                "Terminal for this pin (library options only).\n"
                "  inherits  →  uses the connector's default terminal\n"
                "  no terminal  →  this pin carries no contact\n"
                "  PN  →  specific terminal for this pin"
            ))

            def _update_terminal(idx, p=pin, combo=term_combo):
                p.terminal = (combo.currentData() or "").strip()
                self.refresh_reports()
                self._repaint()

            term_combo.activated.connect(_update_terminal)
            row.addWidget(term_combo, 2)
            self.props_layout.addWidget(wrap)

    def _props_cable(self, c: Cable):
        self.props_layout.addWidget(QLabel(
            self.tr("<b>Cable {0}</b>").format(c.ref)))
        form = self._form()
        ref = QLineEdit(c.ref)
        ref.editingFinished.connect(lambda: (setattr(c, "ref", ref.text()), self._repaint()))
        form.addRow(self.tr("Reference"), ref)
        form.addRow(self.tr("Type"), QLabel(f"<b>{c.type_label()}</b>"))
        form.addRow("SKU", QLabel(c.sku or "—"))
        form.addRow(self.tr("Part number"), QLabel(c.part_number or "—"))
        form.addRow(self.tr("Manufacturer"), QLabel(c.manufacturer or "—"))
        form.addRow(self.tr("Gauge"), QLabel(f"AWG {c.gauge}"))
        form.addRow(self.tr("Conductors"), QLabel(
            ", ".join(f"{i+1}:{col}" for i, col in enumerate(c.conductor_colors))))
        length = QDoubleSpinBox(); length.setRange(0, 100000); length.setSuffix(" mm")
        length.setValue(c.length_mm)
        length.valueChanged.connect(lambda v: (setattr(c, "length_mm", v), self._repaint()))
        form.addRow(self.tr("Length"), length)
        form.addRow(self.tr("Library"),
                    self._edit_in_library_row("cable", c.part_number))
        self._general_fields_rows(form, c)

    def _general_fields_rows(self, form, comp) -> None:
        """Filas editables de los campos generales del proyecto (vacíos por
        defecto); el valor por instancia se guarda en ``comp.params``."""
        fields = self.project.field_templates
        if not fields:
            return
        for name in fields:
            edit = QLineEdit((comp.params or {}).get(name, ""))
            edit.setPlaceholderText("—")
            edit.editingFinished.connect(
                lambda e=edit, c=comp, n=name:
                self._set_general_field(c, n, e.text()))
            form.addRow(name, edit)

    def _set_general_field(self, comp, name: str, value: str) -> None:
        value = value.strip()
        params = comp.params or {}
        if value:
            params[name] = value
        else:
            params.pop(name, None)   # vacío = no se guarda (queda "sin valor")
        comp.params = params
        self.scene.changed_model.emit()   # dirty + reportes + undo
        self.scene.update()               # cajetines con esa columna

    def _props_note(self, n: Note):
        self.props_layout.addWidget(QLabel(
            self.tr("<b>Title block: {0}</b>").format(n.title)))
        lbl = QLabel(self.tr("Terminal↔connector table placeable on the "
                             "sheet (printed with the diagram)."))
        lbl.setStyleSheet("color:#90a4ae;"); lbl.setWordWrap(True)
        self.props_layout.addWidget(lbl)
        btn = QPushButton(self.tr("Edit title block…"))
        btn.clicked.connect(lambda: self.edit_note(n))
        self.props_layout.addWidget(btn)
        self.props_layout.addStretch(1)

    def _props_text(self, t: TextNote):
        self.props_layout.addWidget(QLabel(self.tr("<b>Free text</b>")))
        lbl = QLabel(self.tr("Annotation placeable on the sheet (printed "
                             "with the diagram)."))
        lbl.setStyleSheet("color:#90a4ae;"); lbl.setWordWrap(True)
        self.props_layout.addWidget(lbl)
        btn = QPushButton(self.tr("Edit text…"))
        btn.clicked.connect(lambda: self.edit_text_note(t))
        self.props_layout.addWidget(btn)
        self.props_layout.addStretch(1)

    def _props_splice(self, s: Splice):
        self.props_layout.addWidget(QLabel(
            self.tr("<b>Splice {0}</b>").format(s.ref)))
        form = self._form()
        ref = QLineEdit(s.ref)
        ref.editingFinished.connect(
            lambda: (setattr(s, "ref", ref.text()), self._repaint()))
        form.addRow(self.tr("Reference"), ref)
        label = QLineEdit(s.label)
        label.setPlaceholderText(self.tr("e.g. soldered · heat-shrink"))
        label.editingFinished.connect(
            lambda: (setattr(s, "label", label.text()), self._repaint()))
        form.addRow(self.tr("Detail"), label)
        wires = self.harness.wires_on_node(s.id)
        form.addRow(self.tr("Joined wires"), QLabel(str(len(wires))))
        hint = QLabel(self.tr("All wires reaching this point are electrically "
                              "joined. It is drawn in the Crimping view as "
                              "part of the splice zone."))
        hint.setStyleSheet("color:#90a4ae;"); hint.setWordWrap(True)
        self.props_layout.addWidget(hint)

    def _props_wire(self, w: Wire):
        self.props_layout.addWidget(QLabel(self.tr("<b>Wire / connection</b>")))
        form = self._form()
        form.addRow(self.tr("From"), QLabel(self.harness.endpoint_label(w.a)))
        form.addRow(self.tr("To"), QLabel(self.harness.endpoint_label(w.b)))
        on_cable = w.a.kind == "cable" or w.b.kind == "cable"
        sig = QLineEdit(w.signal)
        sig.editingFinished.connect(lambda: (setattr(w, "signal", sig.text()), self.refresh_reports()))
        form.addRow(self.tr("Signal"), sig)
        g, col = self.harness.wire_style(w)
        if on_cable:
            form.addRow("AWG", QLabel(
                self.tr("{0}  (inherited from the cable)").format(g)))
            form.addRow(self.tr("Color"), QLabel(
                self.tr("{0}  (inherited from the cable)").format(col)))
        else:
            gauge = QComboBox(); gauge.addItems(AWG_SIZES); gauge.setCurrentText(w.gauge)
            gauge.currentTextChanged.connect(lambda v: (setattr(w, "gauge", v), self._refresh_styles()))
            form.addRow("AWG", gauge)
            color = QComboBox(); color.addItems(WIRE_COLOR_CODES); color.setCurrentText(w.color)
            color.currentTextChanged.connect(lambda v: (setattr(w, "color", v), self._refresh_styles()))
            form.addRow(self.tr("Color"), color)
            length = QDoubleSpinBox(); length.setRange(0, 100000); length.setSuffix(" mm")
            length.setValue(w.length_mm)
            length.valueChanged.connect(lambda v: (setattr(w, "length_mm", v), self._repaint()))
            form.addRow(self.tr("Length"), length)

            # ----- puenteo / cable de origen -----
            jumper = QCheckBox(self.tr("Is a jumper (goes out and comes back)"))
            jumper.setChecked(w.is_jumper)
            form.addRow(self.tr("Jumper"), jumper)
            extra = QDoubleSpinBox(); extra.setRange(0, 100000); extra.setSuffix(" mm")
            extra.setValue(w.extra_length_mm)
            extra.setToolTip(self.tr("Extra wire to route the jumper "
                                     "(added to the BOM/cut list)"))
            extra.valueChanged.connect(lambda v: (setattr(w, "extra_length_mm", v), self._repaint()))
            form.addRow(self.tr("Extra length"), extra)
            jumper.toggled.connect(
                lambda on: (setattr(w, "is_jumper", on),
                            extra.setEnabled(on), self._repaint()))
            extra.setEnabled(w.is_jumper)

            source = QComboBox()
            source.addItem(self.tr("— loose (no source) —"), "")
            for pn, label in self._stock_cables():
                source.addItem(label, pn)
            if w.source_cable and source.findData(w.source_cable) < 0:
                source.addItem(w.source_cable, w.source_cable)
            source.setCurrentIndex(max(0, source.findData(w.source_cable)))
            source.setToolTip(self.tr("Stock cable this wire is cut from "
                                      "(accumulated in the BOM)"))
            source.currentIndexChanged.connect(
                lambda: self._set_wire_source(w, source))
            form.addRow(self.tr("Cut from cable"), source)

            cut = QLineEdit(w.cut_group)
            cut.setPlaceholderText(
                self.tr("empty = same cut as the rest of that cable"))
            cut.setToolTip(self.tr(
                "Conductors from the same source cable and same cut group "
                "count as ONE cut (the maximum). Leave empty if everything "
                "comes from the same cut; use labels (1, 2…) for separate "
                "cuts."))
            cut.editingFinished.connect(
                lambda: (setattr(w, "cut_group", cut.text().strip()),
                         self.refresh_reports()))
            form.addRow(self.tr("Cut group"), cut)

    # ----- handlers ---------------------------------------------------
    def _set_side(self, c, side):
        c.side = side
        self.scene.relayout_connector(c.id)

    def _refresh_styles(self):
        self.scene.refresh_styles()
        self.refresh_reports()

    def _repaint(self):
        self.scene.update()
        self.refresh_reports()

    # ----- reportes ---------------------------------------------------
    def set_mode(self, index: int) -> None:
        """Cambia entre Diagrama (0), Armado (1), Crimpado (2) e
        Instalación (3). Armado y Crimpado se regeneran del diagrama al
        entrar (misma fuente de verdad); Instalación es un documento propio
        del proyecto que jala cables/conectores de los ensamblajes."""
        prev = self._center.currentIndex()
        if prev == 4 and index != 4:
            # al bajar del esquema se genera / actualiza el resto
            self._sync_from_system()
        self._center.setCurrentIndex(index)
        (self.act_mode_diagram, self.act_mode_build,
         self.act_mode_crimp, self.act_mode_install,
         self.act_mode_system)[index].setChecked(True)
        self._toggle_diagram_docks(index, prev)
        self._apply_mode_ui(index)
        if index == 1:
            self.build_widget.set_harness(self.harness)
        elif index == 2:
            self.crimp_widget.set_harness(self.harness)
        elif index == 3:
            self._sync_install_project()
            self.install_widget._update_empty_state()
            self.install_widget.refresh_sources()
            self._push_drc_marks()
            self.install_widget.view.setFocus()
        elif index == 4:
            self._sync_system_project()
            self.system_widget.refresh()
            self.system_widget.view.setFocus()

    # ----- selector visual de la librería ---------------------------
    _MODE_KIND = {0: "connector", 3: "panel", 4: "connector"}

    def _place_from_library(self, spec: str) -> None:
        """Doble clic en el selector: la pieza va al centro de la vista del
        modo actual (igual que arrastrarla ahí)."""
        mode = self._center.currentIndex()
        if mode == 4:
            v = self.system_widget.view
            self.system_widget._on_drop(
                spec, v.mapToScene(v.viewport().rect().center()))
        elif mode == 3:
            v = self.install_widget.view
            self.install_widget._on_drop(
                spec, v.mapToScene(v.viewport().rect().center()))
        elif mode == 0:
            self.drop_component(
                spec, self.view.mapToScene(
                    self.view.viewport().rect().center()))
        else:
            self.statusBar().showMessage(self.tr(
                "Pieces are placed in System, Installation or Diagram"), 4000)

    def _new_library_part(self, kind: str, lib) -> None:
        if kind == "enclosure":
            self.open_enclosure_editor(lib)
            return
        dlg = ComponentEditorDialog(self.libraries, self)
        i = dlg.type_combo.findData("connector" if kind == "panel" else kind)
        if i >= 0:
            dlg.type_combo.setCurrentIndex(i)
        if lib is not None:
            j = dlg.lib_combo.findData(lib)
            if j >= 0:
                dlg.lib_combo.setCurrentIndex(j)
        if dlg.exec() and dlg.saved_library is not None:
            self._refresh_library_views()
            self.statusBar().showMessage(
                self.tr("Component saved to its JSON file."), 4000)

    def _fill_place_menu(self) -> None:
        """Colocar muestra las herramientas del modo en que se está."""
        menu = self._place_menu
        menu.clear()
        mode = self._center.currentIndex()
        if mode in (3, 4):
            w = self.install_widget if mode == 3 else self.system_widget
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

    _MODE_HINTS = {
        0: QT_TRANSLATE_NOOP(
            "MainWindow", "Drag connectors and cables onto the sheet · click "
            "one pin and then another to make a wire · Del deletes · wheel = "
            "zoom"),
        1: QT_TRANSLATE_NOOP(
            "MainWindow", "One fabrication sheet per cable of the assembly"),
        2: QT_TRANSLATE_NOOP(
            "MainWindow", "One sheet per jumper, with connector and terminal"),
        3: QT_TRANSLATE_NOOP(
            "MainWindow", "Drag panel devices from the library onto the "
            "plate · W = wire, J = jumper, R = rotate"),
        4: QT_TRANSLATE_NOOP(
            "MainWindow", "Drag from a port to make a cable · drop pieces "
            "from the library on blocks or ports · double click: enclosure → "
            "panel, cable → assembly"),
    }

    def _apply_mode_ui(self, index: int) -> None:
        """Lo que cambia con el modo: tipo del selector, acciones que solo
        valen en el Diagrama y la ayuda de la barra de estado."""
        diagram = index == 0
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
        own = (3, 4)          # modos con sus propios paneles
        tb = getattr(self, "_diagram_tb", None)
        if tb is not None:
            # la barra de dibujo solo en el Diagrama
            tb.setVisible(index == 0)
        if index in own and prev not in own:
            # isHidden y no isVisible: al arrancar la ventana aún no se
            # muestra y todos contarían como ocultos
            self._docks_before_install = {d: not d.isHidden() for d in docks}
            for d in docks:
                # quitarlos (no solo ocultarlos): un grupo de pestañas oculto
                # deja su barra de pestañas vacía
                self.removeDockWidget(d)
        elif prev in own and index not in own:
            saved = getattr(self, "_docks_before_install", {})
            if saved:
                self.addDockWidget(Qt.LeftDockWidgetArea, self._project_dock)
                self._arrange_docks()
                for d, vis in saved.items():
                    d.setVisible(vis)
                self._props_dock.raise_()
                if self.isVisible():
                    QTimer.singleShot(0, self._size_docks)

    def _sync_install_project(self) -> None:
        """El modo Instalación sigue al proyecto abierto (nuevo/abrir/
        recuperar reemplazan el objeto ``Project``)."""
        if self.install_widget.project is not self.project:
            self.install_widget.set_project(self.project)

    def _in_install_mode(self) -> bool:
        return self._center.currentIndex() == 3

    def _sync_system_project(self) -> None:
        if self.system_widget.project is not self.project:
            self.system_widget.set_project(self.project)

    # ----- bajar del sistema a cada pieza --------------------------------
    def _sync_from_system(self, verbose: bool = False) -> list:
        """El esquema manda: crea la plancha de cada caja y el ensamblaje
        de cada cable, y actualiza los que cambiaron en el sistema."""
        from ..model.system import sync_project
        if self.project.system.is_empty():
            if verbose:
                self.statusBar().showMessage(
                    self.tr("The system is empty: add enclosures, devices "
                            "and cables first"), 6000)
            return []
        active = self.harness
        before = active.to_dict()
        touched = sync_project(
            self.project,
            find_connector=lambda lib, pn: self._find_part_for(
                "connector", lib, pn),
            find_cable=lambda lib, pn: self._find_part_for(
                "cable", lib, pn))
        if active not in self.project.assemblies:
            self._active = 0
            self.harness = self.project.assemblies[0]
        else:
            self._active = self.project.assemblies.index(active)
        if touched:
            self._mark_dirty()
            self._refresh_assembly_list()
            if (self.harness is not active
                    or self.harness.to_dict() != before):
                self._reload_scene()
            self._sync_install_project()
            self.install_widget._reload_panels(
                max(0, self.install_widget.panel_combo.currentIndex()))
            self.statusBar().showMessage(
                self.tr("Generated / updated from the system: {0}").format(
                    ", ".join(touched[:6]) + ("…" if len(touched) > 6
                                               else "")), 8000)
        elif verbose:
            self.statusBar().showMessage(
                self.tr("Panels and assemblies are up to date with the "
                        "system"), 6000)
        return touched

    def _open_system_panel(self, block) -> None:
        """Caja del sistema → su plancha en el modo Instalación (se genera
        con el tamaño de gabinete del bloque si todavía no existe)."""
        self._sync_from_system()
        panel = next((p for p in self.project.panels
                      if block.panel_id and p.id == block.panel_id), None)
        if panel is None:
            return
        self._sync_install_project()
        self.set_mode(3)
        iw = self.install_widget
        iw._reload_panels(self.project.panels.index(panel))
        iw.refresh_sources()
        self.statusBar().showMessage(
            self.tr("Panel of {0}: pull its cables from 'From the diagram' "
                    "(they enter through their gland)").format(block.ref),
            7000)

    def _open_system_assembly(self, link) -> None:
        """Cable del sistema → su ensamblaje (generado con el cable y los
        conectores de cada extremo)."""
        self._sync_from_system()
        design = self.project.system
        h = next((a for a in self.project.assemblies
                  if link.assembly and a.name == link.assembly), None)
        if h is None:
            return
        idx = self.project.assemblies.index(h)
        if idx != self._active:
            self._active = idx
            self.harness = h
            self._reload_scene()
        self._refresh_assembly_list()
        self.set_mode(0)
        self.statusBar().showMessage(
            self.tr("Assembly of cable {0}: {1}").format(
                link.ref, design.describe(link)), 7000)

    def delete_selection(self) -> None:
        if self._center.currentIndex() == 4:
            self.system_widget.delete_selected()
            return
        if self._in_install_mode():
            iw = self.install_widget
            # Supr sobre la lista de pasos borra el paso, no el lienzo
            if iw.step_list.hasFocus():
                iw.remove_step()
            elif not iw.step_note.hasFocus():
                iw.delete_selected()
        else:
            self.scene.delete_selected()

    def refresh_reports(self):
        if self._center.currentIndex() == 1:
            self.build_widget.set_harness(self.harness)
        elif self._center.currentIndex() == 2:
            self.crimp_widget.set_harness(self.harness)
        self._fill_bom(self.bom_table, reports.bill_of_materials(self.harness))
        self._fill(self.cut_table,
                   [self.tr("Cable"), self.tr("Signal"), "AWG",
                    self.tr("Color"), "mm", self.tr("From"), self.tr("To"),
                    self.tr("Strip (mm)")],
                   [[r.cable, r.signal, r.gauge, r.color, f"{r.length_mm:g}",
                     r.from_end, r.to_end, r.strip_text]
                    for r in reports.cut_list(self.harness)])
        self._fill(self.net_table, ["Net", self.tr("Pins")],
                   [[name, " , ".join(labels)]
                    for name, labels in reports.netlist(self.harness)])
        n, w, cab = (len(self.harness.connectors), len(self.harness.wires),
                     len(self.harness.cables))
        title_parts = [self.tr("{0} connectors").format(n),
                       self.tr("{0} cables").format(cab),
                       self.tr("{0} wires").format(w)]
        self.setWindowTitle(
            f"WireFlash — {self.project.name}"
            f"{'*' if self.current_path is None else ''}"
            f"  ▸  {self.harness.name}  [{' · '.join(title_parts)}]")
        # mantiene fresca la etiqueta del ensamblaje activo en el dock
        if hasattr(self, "assembly_list"):
            it = self.assembly_list.item(self._active)
            if it is not None:
                it.setText(f"{self.harness.name}  ({n}c · {w}h)")
        self._update_project_label()

    def _fill(self, table, headers, rows):
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, val in enumerate(row):
                table.setItem(i, j, QTableWidgetItem(val))
        table.resizeColumnsToContents()
        table.resizeRowsToContents()

    def _fill_bom(self, table, rows):
        headers = [self.tr("Category"), "SKU", self.tr("Item"),
                   self.tr("Description"), self.tr("Qty"), self.tr("Unit")]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        sub_fg = QBrush(QColor("#78909c"))
        sub_bg = QBrush(QColor(255, 255, 255, 8))
        for i, r in enumerate(rows):
            data = [r.category, r.sku, r.item, r.description, str(r.qty), r.unit]
            for j, val in enumerate(data):
                it = QTableWidgetItem(val)
                if r.level == 1:
                    it.setForeground(sub_fg)
                    it.setBackground(sub_bg)
                table.setItem(i, j, it)
        table.resizeColumnsToContents()
        table.resizeRowsToContents()

    # ----- archivo ----------------------------------------------------
    def new_file(self):
        self.project = Project(self.tr("Untitled project"))
        self.project.add_assembly(Harness(self.tr("Assembly 1")))
        self._active = 0
        self.harness = self.project.assemblies[0]
        self.current_path = None
        set_project_dir("")
        self._load_all_libraries()   # descarta la tabla por-proyecto anterior
        self._refresh_assembly_list()
        self._reload_scene()
        self._enter_start_mode()
        self._mark_clean()
        self._clear_recovery()

    def _enter_start_mode(self) -> None:
        """Se empieza por el esquema del sistema. Un proyecto sin sistema
        pero con ensamblajes ya dibujados (de antes) abre en el diagrama."""
        legacy = self.project.system.is_empty() and any(
            a.connectors or a.cables for a in self.project.assemblies)
        self.set_mode(0 if legacy else 4)

    def open_file(self):
        flt = (self.tr("Project") + f" ({'*' + PROJECT_EXT});;"
               + self.tr("Assembly") + f" ({'*' + ASSEMBLY_EXT});;"
               + self.tr("Project / Harness JSON (*.json)") + ";;"
               + self.tr("All (*)"))
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Open project or assembly"), "", flt)
        if not path:
            return
        try:
            ext = os.path.splitext(path)[1].lower()
            if ext == PROJECT_EXT:
                self.project = Project.load_project(path)
            elif ext == ASSEMBLY_EXT:
                # abrir un ensamblaje suelto como proyecto de un solo ensamblaje
                h = Harness.load(path)
                h.filename = os.path.basename(path)
                self.project = Project(h.name or self.tr("Project"))
                self.project.assemblies = [h]
            else:
                # compatibilidad: JSON antiguo (proyecto o arnés embebido)
                self.project = Project.load(path)
            self._active = 0
            self.harness = self.project.assemblies[0]
            self.current_path = path
            set_project_dir(os.path.dirname(path))
            self._load_all_libraries()   # aplica la tabla por-proyecto si existe
            # los archivos no duplican el catálogo: se rellena de la librería
            missing = self._hydrate_assemblies(self.project.assemblies)
            self._refresh_assembly_list()
            self._reload_scene()
            self._enter_start_mode()
            self._mark_clean()
            self._clear_recovery()
            if missing:
                faltan = ", ".join(sorted(missing)[:6])
                extra = "…" if len(missing) > 6 else ""
                self.statusBar().showMessage(
                    self.tr("No library for {0} part number(s): {1}{2} — "
                            "import the library and press F5")
                    .format(len(missing), faltan, extra), 9000)
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not open:\n{0}").format(exc))

    def _save_to(self, path: str) -> None:
        """Guarda según la extensión: formato carpeta (PROJECT_EXT) o JSON."""
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            self.project.save_project(path)
        else:
            self.project.save(path)

    def save_file(self):
        if self.current_path:
            self._save_to(self.current_path)
            self.statusBar().showMessage(
                self.tr("Saved to {0}").format(self.current_path), 4000)
            self._mark_clean()
            self._clear_recovery()
            self.refresh_reports()
        else:
            self.save_file_as()

    def save_file_as(self):
        if (not self.project.name
                or self.project.name == self.tr("Untitled project")):
            suggested = self.tr("Project")
        else:
            suggested = self.project.name
        path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Save project (a folder with its name will be created)"),
            f"{suggested}{PROJECT_EXT}",
            self.tr("Project") + f" ({'*' + PROJECT_EXT});;"
            + self.tr("Project JSON (*.json)"))
        if not path:
            return
        # extensión por defecto si el usuario no la escribió
        if not os.path.splitext(path)[1]:
            path += PROJECT_EXT
        # si el proyecto sigue sin nombre propio, toma el del archivo
        if (not self.project.name
                or self.project.name == self.tr("Untitled project")):
            self.project.name = os.path.splitext(os.path.basename(path))[0]
        # formato carpeta: inicializa una carpeta con el nombre del proyecto
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            base = os.path.splitext(os.path.basename(path))[0]
            folder = os.path.dirname(path)
            if os.path.basename(folder) != base:
                folder = os.path.join(folder, base)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, base + PROJECT_EXT)
        try:
            self._save_to(path)
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not save:\n{0}").format(exc))
            return
        self.current_path = path
        set_project_dir(os.path.dirname(path))
        self._mark_clean()
        self._clear_recovery()
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            self.statusBar().showMessage(
                self.tr("Project saved in folder: {0}")
                .format(os.path.dirname(path)), 6000)
        else:
            self.statusBar().showMessage(
                self.tr("Saved to {0}").format(path), 4000)
        self.refresh_reports()

    def save_current_assembly(self):
        """Guarda SOLO el ensamblaje activo en su propio archivo."""
        default = f"{self.harness.name}{ASSEMBLY_EXT}"
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save assembly"), default,
            self.tr("Assembly") + f" ({'*' + ASSEMBLY_EXT});;JSON (*.json)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ASSEMBLY_EXT
        try:
            self.harness.save(path)
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not save:\n{0}").format(exc))
            return
        self.harness.filename = os.path.basename(path)
        self.statusBar().showMessage(
            self.tr("Assembly saved: {0}").format(path), 4000)

    # ----- autoguardado / recuperación ante cuelgues -----------------
    def _mark_dirty(self) -> None:
        self._dirty = True

    def _mark_clean(self) -> None:
        self._dirty = False

    def _configure_autosave(self) -> None:
        """(Re)inicia el temporizador de autoguardado según la configuración."""
        self._autosave_timer.stop()
        if theme.saved_autosave_enabled():
            self._autosave_timer.start(theme.saved_autosave_minutes() * 60_000)

    def _autosave_tick(self) -> None:
        if self._dirty:
            self._write_recovery()

    def _write_recovery(self) -> None:
        """Escribe una copia autocontenida del proyecto para recuperación."""
        import json
        from datetime import datetime
        try:
            data = {
                "kind": "recovery",
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "original_path": self.current_path or "",
                "active": self._active,
                "project": self.project.to_dict(),
            }
            with open(recovery_file_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            self.statusBar().showMessage(self.tr("Recovery copy saved"), 2000)
        except Exception:
            pass   # el autoguardado nunca debe interrumpir el trabajo

    def _clear_recovery(self) -> None:
        try:
            p = recovery_file_path()
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

    def _maybe_offer_recovery(self) -> None:
        """Al arrancar: si quedó una copia de recuperación (cierre no limpio),
        ofrece restaurarla."""
        import json
        p = recovery_file_path()
        if not os.path.exists(p):
            return
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            self._clear_recovery()
            return
        when = data.get("saved_at", "")
        orig = data.get("original_path", "")
        detail = self.tr("\nSaved: {0}").format(when) if when else ""
        if orig:
            detail += self.tr("\nProject: {0}").format(orig)
        ret = QMessageBox.question(
            self, self.tr("Recover progress"),
            self.tr("An autosave copy from a previous session that did not "
                    "close correctly was found.") + detail +
            self.tr("\n\nDo you want to recover that progress?"),
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            self._clear_recovery()
            return
        try:
            self.project = Project.from_dict(data.get("project", {}))
            self._active = max(0, min(int(data.get("active", 0)),
                                      len(self.project.assemblies) - 1))
            self.harness = self.project.assemblies[self._active]
            self.current_path = orig or None
            set_project_dir(os.path.dirname(orig) if orig else "")
            self._load_all_libraries()
            self._refresh_assembly_list()
            self._reload_scene()
            self._update_project_label()
            self._dirty = True   # recuperado, pero aún sin guardar en su archivo
            self.statusBar().showMessage(
                self.tr("Progress recovered (not saved yet)"), 6000)
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not recover:\n{0}").format(exc))
            self._clear_recovery()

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

    # ----- copiar / cortar / pegar (nodos) ---------------------------
    def copy_selection(self) -> bool:
        if self._in_system_mode():
            return bool(self.system_widget.copy_selection())
        if self._in_install_mode():
            return bool(self.install_widget.copy_selection())
        nodes: list[tuple] = []
        node_ids: set[str] = set()
        for it in self.scene.selectedItems():
            if isinstance(it, ConnectorItem):
                nodes.append(("conn", it.connector.to_dict()))
                node_ids.add(it.connector.id)
            elif isinstance(it, CableItem):
                nodes.append(("cable", it.cable.to_dict()))
                node_ids.add(it.cable.id)
            elif isinstance(it, SpliceItem):
                nodes.append(("splice", it.splice.to_dict()))
                node_ids.add(it.splice.id)
        if not nodes:
            return False
        # incluye los hilos cuyos dos extremos estén dentro de la selección
        wires = [w.to_dict() for w in self.harness.wires
                 if w.a.node in node_ids and w.b.node in node_ids]
        self._clipboard = {"nodes": nodes, "wires": wires}
        self.statusBar().showMessage(
            self.tr("Copied: {0} element(s)").format(len(nodes)), 3000)
        return True

    def cut_selection(self) -> None:
        if self._in_system_mode():
            self.system_widget.cut_selection()
            return
        if self._in_install_mode():
            self.install_widget.cut_selection()
            return
        if self.copy_selection():
            self.scene.delete_selected()

    def _paste_target_scene(self):
        """Posición de escena donde pegar: bajo el ratón si está sobre el
        lienzo; si no, el centro de la vista."""
        vp = self.view.viewport()
        local = vp.mapFromGlobal(QCursor.pos())
        if vp.rect().contains(local):
            return self.view.mapToScene(local)
        return self.view.mapToScene(vp.rect().center())

    def paste_clipboard(self) -> None:
        if self._in_system_mode():
            self.system_widget.paste()
            return
        if self._in_install_mode():
            self.install_widget.paste()
            return
        cb = self._clipboard
        if not cb or not cb.get("nodes"):
            return
        # ancla = esquina sup-izq del grupo copiado; se traslada al ratón
        xs = [d.get("x", 0.0) for _, d in cb["nodes"]]
        ys = [d.get("y", 0.0) for _, d in cb["nodes"]]
        target = self._paste_target_scene()
        ox, oy = target.x() - min(xs), target.y() - min(ys)

        def place(obj):
            obj.x = round((obj.x + ox) / 10) * 10
            obj.y = round((obj.y + oy) / 10) * 10

        nid = lambda: uuid.uuid4().hex[:8]
        idmap: dict[str, str] = {}
        pinmap: dict[str, str] = {}
        new_ids: list[str] = []
        for kind, d in cb["nodes"]:
            if kind == "conn":
                c = Connector.from_dict(d)
                idmap[c.id] = c.id = nid()
                c.ref = self.harness.next_ref()
                place(c)
                for p in c.pins:
                    pinmap[p.id] = p.id = nid()
                self.harness.add_connector(c); new_ids.append(c.id)
            elif kind == "cable":
                c = Cable.from_dict(d)
                idmap[c.id] = c.id = nid()
                c.ref = self.harness.next_cable_ref()
                place(c)
                self.harness.add_cable(c); new_ids.append(c.id)
            elif kind == "splice":
                s = Splice.from_dict(d)
                idmap[s.id] = s.id = nid()
                s.ref = self.harness.next_splice_ref()
                place(s)
                self.harness.add_splice(s); new_ids.append(s.id)
        for wd in cb.get("wires", []):
            w = Wire.from_dict(wd)
            w.id = nid()
            w.a = Endpoint(w.a.kind, idmap.get(w.a.node, w.a.node),
                           pinmap.get(w.a.port, w.a.port))
            w.b = Endpoint(w.b.kind, idmap.get(w.b.node, w.b.node),
                           pinmap.get(w.b.port, w.b.port))
            self.harness.add_wire(w)
        self.scene.rebuild()
        for i in new_ids:
            item = self.scene._node_items.get(i)
            if item is not None:
                item.setSelected(True)
        self.refresh_reports()
        self.statusBar().showMessage(
            self.tr("Pasted: {0} element(s)").format(len(new_ids)), 3000)

    def edit_project_info(self):
        dlg = ProjectInfoDialog(self.project, self)
        if dlg.exec():
            self._apply_page_to_scene()
            self.refresh_reports()

    def edit_field_templates(self):
        """Campos generales de componentes del proyecto (estilo KiCad):
        aparecen vacíos en TODOS los conectores/cables colocados."""
        dlg = FieldTemplatesDialog(list(self.project.field_templates), self)
        if not dlg.exec():
            return
        self.project.field_templates = dlg.result_fields()
        # migra los valores (params) y las columnas/etiquetas de los cajetines
        # de los campos renombrados, en TODO el proyecto
        for old, new in dlg.renames.items():
            for h in self.project.assemblies:
                for comp in list(h.connectors) + list(h.cables):
                    if old in (comp.params or {}):
                        comp.params[new] = comp.params.pop(old)
                for note in h.notes:
                    note.fields = [new if k == old else k for k in note.fields]
                    if old in note.labels:
                        note.labels[new] = note.labels.pop(old)
        self._mark_dirty()
        self.scene.update()          # los cajetines releen sus columnas
        self.show_properties(None)   # fuerza re-selección para ver los campos

    def _export(self, func, default_name):
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Export CSV"),
                                              f"{default_name}.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(func(self.harness))
            self.statusBar().showMessage(
                self.tr("Exported to {0}").format(path), 4000)

    def export_project_pdf(self):
        self._do_pdf(self.project.assemblies, f"{self.project.name}.pdf")

    def export_assembly_pdf(self):
        self._do_pdf([self.harness], f"{self.harness.name}.pdf")

    def export_assembly_svg(self):
        self._do_svg([self.harness], f"{self.harness.name}.svg")

    def export_project_svg(self):
        self._do_svg(self.project.assemblies, f"{self.project.name}.svg")

    def _do_svg(self, harnesses, suggested_name):
        """Exporta las mismas hojas que el PDF pero en SVG (si hay varias
        hojas se generan archivos numerados)."""
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Export to SVG"), suggested_name,
            self.tr("SVG (*.svg)"))
        if not path:
            return
        try:
            files = pdfexport.export_svg(
                harnesses, path, self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not export the SVG:\n{0}")
                                 .format(exc))
            return
        self.statusBar().showMessage(
            self.tr("SVG exported ({0} sheet/s): {1}")
            .format(len(files), files[0]), 6000)

    def _pdf_fields_base(self) -> dict:
        return {"project": self.project.name, "author": self.project.author,
                "version": self.project.version, "logo": self.project.logo}

    def _pdf_text_opts(self) -> dict:
        """Opciones de impresión configurables: tamaños de texto y qué hojas
        se incluyen (BOM inicial / tabla de corte). Las usan el PDF, el SVG
        y las dos vistas previas."""
        return {
            "bom_pt": theme.saved_pdf_bom_pt(),
            "title_scale": theme.saved_pdf_title_pct() / 100.0,
            "diagram_scale": theme.saved_pdf_diagram_pct() / 100.0,
            "include_bom": theme.saved_pdf_include_bom(),
            "include_cut": theme.saved_pdf_include_cut(),
            "include_build": theme.saved_pdf_include_build(),
            "include_crimp": theme.saved_pdf_include_crimp(),
        }

    def _pdf_options(self):
        """Muestra el diálogo de opciones (tamaño/orientación/plantilla) y
        devuelve ``(opciones, template)`` o ``None`` si se cancela."""
        opt = PdfExportDialog(self, page_name=self.page_name,
                              landscape=self.landscape)
        if not opt.exec():
            return None
        o = opt.result_options()
        if o["svg_path"]:
            try:
                template = FrameTemplate.from_svg(o["svg_path"])
            except Exception as exc:
                QMessageBox.critical(self, self.tr("Error"),
                                     self.tr("Could not read the SVG "
                                             "template:\n{0}").format(exc))
                return None
        else:
            template = FrameTemplate.generic(self.project.logo)
        return o, template

    def _do_pdf(self, harnesses, suggested_name):
        # el PDF hereda el tamaño/orientación de hoja configurados
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Export to PDF"), suggested_name,
            self.tr("PDF (*.pdf)"))
        if not path:
            return
        try:
            pdfexport.export_pdf(
                harnesses, path, self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(
                self, self.tr("Error"),
                self.tr("Could not export the PDF:\n{0}").format(exc))
            return
        self.statusBar().showMessage(
            self.tr("PDF exported ({0} assembly/ies): {1}")
            .format(len(harnesses), path), 6000)

    # ----- manual de instalación (modo Instalación) -------------------
    def _install_panels(self):
        panels = [p for p in self.project.panels
                  if p.devices or p.wires or p.cables]
        if not panels:
            QMessageBox.information(
                self, self.tr("Installation manual"),
                self.tr("The project has no panel with devices or wiring "
                        "yet. Create one in Installation mode (F6)."))
        return panels

    # ----- terminales / DRC ---------------------------------------------
    def _all_terminals(self) -> list:
        seen, out = set(), []
        for lib in self.libraries:
            for t in lib.terminals:
                if t.part_number not in seen:
                    seen.add(t.part_number)
                    out.append(t)
        return out

    def _find_terminal(self, pn: str):
        for lib in self.libraries:
            t = lib.find_terminal(pn)
            if t is not None:
                return t
        return None

    def _terminal_spec(self, pn: str):
        t = self._find_terminal(pn)
        return TermSpec.from_part(t) if t is not None else None

    def _run_drc(self) -> list:
        return drcmod.check_project(
            self.project, self._find_terminal,
            lambda c: self._find_part_for("connector", c.library,
                                          c.part_number),
            lambda pn: self._find_part_for("connector", "", pn),
            lambda pn: mates_of(pn, self.libraries))

    def open_drc(self) -> None:
        """Verificación de reglas (DRC) en un diálogo no modal, como KiCad."""
        if self._drc_dialog is None:
            dlg = DrcDialog(self)
            dlg.run_checks = self._run_drc
            dlg.navigate.connect(self._drc_navigate)
            dlg.results_changed.connect(self._on_drc_results)
            dlg.settings_changed.connect(self._mark_dirty)
            self._drc_dialog = dlg
        dlg = self._drc_dialog
        if dlg.project is not self.project:
            dlg.set_project(self.project)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        dlg.run()

    def _on_drc_results(self, issues: list) -> None:
        self._drc_marks = issues
        self._push_drc_marks()

    def _push_drc_marks(self) -> None:
        iw = self.install_widget
        panel = iw.panel
        marks = []
        for i in getattr(self, "_drc_marks", []):
            if (panel is not None and i.scope_kind == "panel"
                    and i.scope == panel.name
                    and i.severity in (drcmod.ERROR, drcmod.WARNING)):
                marks += [(tuple(k), i.severity) for k in i.pads]
        iw.scene.set_drc_marks(marks)

    def _drc_live_refresh(self) -> None:
        # con el diálogo abierto, los resultados siguen a los cambios
        dlg = getattr(self, "_drc_dialog", None)
        if dlg is not None and dlg.isVisible() and dlg.issues:
            QTimer.singleShot(400, dlg.run)

    def _drc_navigate(self, issue) -> None:
        ids = {tid for _, tid in issue.targets}
        if issue.scope_kind == "system":
            self.set_mode(4)
            sw = self.system_widget
            sw.scene.clearSelection()
            for i in ids:
                it = sw.scene.item_for(i)
                if it is not None:
                    it.setSelected(True)
                    sw.view.centerOn(it)
            return
        if issue.scope_kind == "panel":
            idx = next((k for k, p in enumerate(self.project.panels)
                        if p.name == issue.scope), -1)
            if idx < 0:
                return
            self.set_mode(3)
            iw = self.install_widget
            if iw.panel_combo.currentIndex() != idx:
                iw.panel_combo.setCurrentIndex(idx)
            iw.step_list.setCurrentRow(0)          # vista general
            iw.scene.clearSelection()
            rect = None
            for i in ids:
                it = iw.scene.item_for(i)
                if it is not None:
                    it.setSelected(True)
                    r = it.sceneBoundingRect()
                    rect = r if rect is None else rect.united(r)
            for did, pin in issue.pads:
                pos = iw.panel.pad_pos(PadRef(did, pin))
                if pos is not None:
                    r = QRectF(pos[0] - 15, pos[1] - 15, 30, 30)
                    rect = r if rect is None else rect.united(r)
            if rect is not None:
                iw.view.fitInView(rect.adjusted(-40, -40, 40, 40),
                                  Qt.KeepAspectRatio)
            self._push_drc_marks()
            return
        idx = next((k for k, h in enumerate(self.project.assemblies)
                    if h.name == issue.scope), -1)
        if idx < 0:
            return
        self.set_mode(0)
        if idx != self._active:
            self._switch_assembly(idx)
            self._refresh_assembly_list()
        self.scene.clearSelection()
        rect = None
        for it in self.scene.items():
            for attr in ("connector", "cable", "splice", "wire"):
                obj = getattr(it, attr, None)
                if obj is not None and getattr(obj, "id", None) in ids:
                    it.setSelected(True)
                    r = it.sceneBoundingRect()
                    rect = r if rect is None else rect.united(r)
        if rect is not None:
            self.view.ensureVisible(rect, 60, 60)

    def _drc_gate(self, panels) -> bool:
        """Antes de exportar el manual: si el DRC de las planchas tiene
        errores, avisa (como el DRC previo a fabricar en KiCad)."""
        settings = getattr(self.project, "drc_settings", {}) or {}
        excl = set(settings.get("exclusions", []))
        issues = []
        for p in panels:
            issues += drcmod.check_panel(p, self._find_terminal)
        issues = [i for i in drcmod.apply_settings(issues, settings)
                  if i.severity == drcmod.ERROR and i.key() not in excl]
        if not issues:
            return True
        first = "\n".join("• " + i.text(lambda t: QCoreApplication.translate(
            "drc", t)) for i in issues[:6])
        more = "\n…" if len(issues) > 6 else ""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(self.tr("Design Rules Checker"))
        box.setText(self.tr("The DRC found {0} error(s) in the panels:")
                    .format(len(issues)))
        box.setInformativeText(first + more)
        b_open = box.addButton(self.tr("Open DRC"), QMessageBox.AcceptRole)
        b_go = box.addButton(self.tr("Export anyway"),
                             QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is b_open:
            self.open_drc()
            return False
        return box.clickedButton() is b_go

    def _edit_part_from_install(self, library: str, pn: str) -> None:
        part = self._find_part_for("connector", library, pn)
        lib = next((lb for lb in self.libraries
                    if part is not None and part in lb.connectors), None)
        if part is None or lib is None:
            self.statusBar().showMessage(
                self.tr("{0} is not in the loaded libraries").format(pn), 5000)
            return
        self.edit_library_component(lib, part)
        self.install_widget.sync_all_from_libraries()

    def _do_install(self, kind: str) -> None:
        """Manual de fabricación de las planchas: vista general + BOM y una
        hoja por paso de cableado (PDF, SVG o vista previa)."""
        panels = self._install_panels()
        if not panels:
            return
        if kind != "preview" and not self._drc_gate(panels):
            return
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        kw = dict(page_name=o["page_name"], landscape=o["landscape"],
                  template=template, **self._pdf_text_opts())
        kw["term_wires"] = lambda pn: (self._terminal_spec(pn).wires
                                       if self._terminal_spec(pn) else 1)
        try:
            if kind == "preview":
                pdfexport.preview_install_pdf(self, panels,
                                              self._pdf_fields_base(), **kw)
                return
            ext = ".pdf" if kind == "pdf" else ".svg"
            flt = self.tr("PDF (*.pdf)") if kind == "pdf" else \
                self.tr("SVG (*.svg)")
            path, _ = QFileDialog.getSaveFileName(
                self, self.tr("Export installation manual"),
                f"{self.project.name} - {self.tr('installation')}{ext}", flt)
            if not path:
                return
            if kind == "pdf":
                pdfexport.export_install_pdf(panels, path,
                                             self._pdf_fields_base(), **kw)
                msg = path
            else:
                files = pdfexport.export_install_svg(
                    panels, path, self._pdf_fields_base(), **kw)
                msg = self.tr("{0} sheet/s: {1}").format(len(files), files[0])
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not export the installation "
                                         "manual:\n{0}").format(exc))
            return
        self.statusBar().showMessage(
            self.tr("Installation manual exported: {0}").format(msg), 6000)

    def preview_install_manual(self) -> None:
        self._do_install("preview")

    def export_install_pdf(self) -> None:
        self._do_install("pdf")

    def export_install_svg(self) -> None:
        self._do_install("svg")

    def preview_assembly_pdf(self):
        """Vista previa de impresión del ensamblaje activo (mismas páginas que
        el PDF). Desde el diálogo se puede imprimir o guardar como PDF."""
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        try:
            pdfexport.preview_pdf(
                self, [self.harness], self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(self, self.tr("Error"),
                                 self.tr("Could not generate the "
                                         "preview:\n{0}").format(exc))

    # ----- configuraciones del ensamblaje ------------------------------
    def _diagram_selected_ids(self) -> list:
        ids = []
        for it in self.scene.selectedItems():
            for attr in ("model", "cable", "splice", "wire"):
                o = getattr(it, attr, None)
                oid = getattr(o, "id", None)
                if isinstance(oid, str) and oid not in ids:
                    ids.append(oid)
                    break
        return ids

    def _resolve_connector(self, item, pn: str) -> dict:
        """Campos del conector ``pn`` de la librería para reemplazar a
        ``item`` en una configuración (mismos pines: los hilos siguen)."""
        from ..model.configs import CONNECTOR_PART_KEYS
        if not isinstance(item, Connector):
            raise ValueError(self.tr("Only connectors can be replaced"))
        part = self._find_part_for("connector", "", pn)
        if part is None:
            raise ValueError(self.tr("{0} is not in the libraries").format(pn))
        if len(part.pins) != len(item.pins):
            raise ValueError(self.tr(
                "{0} has {1} pins and {2} has {3}: use a connector with the "
                "same pins").format(pn, len(part.pins), item.ref,
                                    len(item.pins)))
        return {k: getattr(part, k) for k in CONNECTOR_PART_KEYS
                if hasattr(part, k)}

    def _select_in_diagram(self, oid: str) -> None:
        self.scene.clearSelection()
        for it in self.scene.items():
            for attr in ("model", "cable", "splice"):
                o = getattr(it, attr, None)
                if getattr(o, "id", None) == oid and it.isVisible():
                    it.setSelected(True)
                    self.view.ensureVisible(it)
                    return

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
