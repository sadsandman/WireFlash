"""Ventana principal de WireFlash."""

from __future__ import annotations

import os
import uuid

from PySide6.QtCore import QByteArray, QMimeData, QSize, Qt, QTimer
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
from ..model import reports
from ..view import icons
from ..view import items
from ..view import theme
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
    ComponentLibrary,
    app_icon_path,
    assembly_path_for,
    discover_assemblies,
    discover_libraries,
    ensure_assemblies_root,
    ensure_libraries_root,
    import_library_folder,
    package_image_into_project,
    recovery_file_path,
    register_libraries,
    set_project_dir,
    LibraryTable,
    load_global_table,
    load_project_table,
    project_table_path,
    portable_table_path,
)
from ..view.items import CableItem, ConnectorItem, NoteItem, TextItem
from ..model import (
    AWG_SIZES, ASSEMBLY_EXT, Cable, Connector, Endpoint, Harness, Note, Project,
    PROJECT_EXT, TextNote, WIRE_COLORS, Wire)
from ..view.scene import HarnessScene
from ..view.canvas import HarnessView

SIDE_LABELS = [("Derecha", "right"), ("Izquierda", "left"),
               ("Arriba", "top"), ("Abajo", "bottom")]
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
                cg = QTreeWidgetItem(["Conectores"])
                ln.addChild(cg)
                self._fill_group(cg, lib, lib.connectors, "connector")
                cg.setExpanded(True)
            if lib.cables:
                kg = QTreeWidgetItem(["Cables"])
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
        a_edit = menu.addAction("Editar componente…")
        a_dup = menu.addAction("Duplicar…")
        menu.addSeparator()
        a_del = menu.addAction("Eliminar de la librería…")
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_edit:
            win.edit_library_component(lib, comp)
        elif act == a_dup:
            win.duplicate_library_component(lib, comp)
        elif act == a_del:
            win.delete_library_component(lib, comp)

    def _category_menu(self, pos, win, lib, kind, cat):
        menu = QMenu(self)
        a_ren = menu.addAction("Renombrar subgrupo…")
        a_del = menu.addAction("Eliminar subgrupo…")
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_ren:
            win.rename_library_category(lib, kind, cat)
        elif act == a_del:
            win.delete_library_category(lib, kind, cat)

    def _library_menu(self, pos, win, lib):
        menu = QMenu(self)
        a_new = menu.addAction("Nuevo componente aquí…")
        menu.addSeparator()
        a_del = menu.addAction("Eliminar librería…")
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_new:
            win.open_component_editor()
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
        self.setWindowTitle("WireFlash — editor local de arneses")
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
        self.project = Project("Proyecto sin titulo")
        self.project.add_assembly(Harness("Ensamblaje 1"))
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
        self.setCentralWidget(self.view)

        self._build_project_dock()
        self._build_library_dock()
        self._build_props_dock()
        self._build_reports_dock()
        self._build_preview_dock()
        self._build_toolbar()
        self._build_menu()
        self.statusBar().showMessage(
            "Arrastra conectores y cables al lienzo · clic en un puerto y luego "
            "en otro para conectar · Supr borra · rueda=zoom")
        self.refresh_reports()
        self.set_theme(theme.saved_theme())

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

    def undo(self) -> None:
        self._snap_timer.stop()
        self._commit_snapshot()        # captura cualquier cambio pendiente
        if not self._undo:
            self.statusBar().showMessage("Nada que deshacer", 2000)
            return
        self._redo.append(self._last_snapshot)
        self._last_snapshot = self._undo.pop()
        self._restore_state(self._last_snapshot)
        self.statusBar().showMessage("Deshecho", 1500)

    def redo(self) -> None:
        if not self._redo:
            self.statusBar().showMessage("Nada que rehacer", 2000)
            return
        self._undo.append(self._last_snapshot)
        self._last_snapshot = self._redo.pop()
        self._restore_state(self._last_snapshot)
        self.statusBar().showMessage("Rehecho", 1500)

    # ----- docks ------------------------------------------------------
    def _build_project_dock(self) -> None:
        self.assembly_list = QListWidget()
        self.assembly_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.assembly_list.customContextMenuRequested.connect(
            self._assembly_context_menu)
        self.assembly_list.currentRowChanged.connect(self._on_assembly_row)
        self._switching = False

        btns = QHBoxLayout(); btns.setContentsMargins(0, 0, 0, 0); btns.setSpacing(4)
        b_new = QPushButton("＋ Nuevo")
        b_new.setToolTip("Añadir un ensamblaje vacío al proyecto")
        b_new.clicked.connect(self.add_assembly)
        b_lib = QPushButton("Desde librería…")
        b_lib.setToolTip("Insertar un ensamblaje ya armado de la librería")
        b_lib.clicked.connect(self.add_assembly_from_library)
        btns.addWidget(b_new); btns.addWidget(b_lib)

        name_row = QHBoxLayout(); name_row.setContentsMargins(0, 0, 0, 0)
        self.project_label = QLabel()
        self.project_label.setStyleSheet("font-weight:bold; font-size:13px;")
        self.project_label.setWordWrap(True)
        edit_btn = QPushButton("✎")
        edit_btn.setToolTip("Datos del proyecto (nombre, autor, versión, logo)")
        edit_btn.setFixedWidth(28)
        edit_btn.clicked.connect(self.edit_project_info)
        name_row.addWidget(self.project_label, 1)
        name_row.addWidget(edit_btn)

        wrap = QWidget(); v = QVBoxLayout(wrap)
        v.setContentsMargins(4, 4, 4, 4); v.setSpacing(4)
        v.addWidget(QLabel("Proyecto:"))
        v.addLayout(name_row)
        v.addWidget(QLabel("Ensamblajes del proyecto:"))
        v.addWidget(self.assembly_list)
        v.addLayout(btns)

        dock = QDockWidget("Proyecto", self)
        dock.setWidget(wrap)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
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
        a_ren = menu.addAction("Renombrar ensamblaje…")
        a_dup = menu.addAction("Duplicar ensamblaje")
        a_libsave = menu.addAction("Guardar en librería de ensamblajes…")
        menu.addSeparator()
        a_del = menu.addAction("Quitar del proyecto")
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
        name = self.project.unique_name("Ensamblaje")
        h = self.project.add_assembly(Harness(name))
        self._active = len(self.project.assemblies) - 1
        self.harness = h
        self._refresh_assembly_list()
        self._reload_scene()
        self.statusBar().showMessage(f"Ensamblaje «{name}» añadido.", 4000)

    def rename_assembly(self, row: int):
        h = self.project.assemblies[row]
        name, ok = QInputDialog.getText(
            self, "Renombrar ensamblaje", "Nombre:", text=h.name)
        if ok and name.strip():
            h.name = name.strip()
            self._refresh_assembly_list()
            self.refresh_reports()

    def duplicate_assembly(self, row: int):
        import copy
        clone = copy.deepcopy(self.project.assemblies[row])
        clone.name = self.project.unique_name(f"{clone.name} copia")
        self.project.assemblies.insert(row + 1, clone)
        self._active = row + 1
        self.harness = clone
        self._refresh_assembly_list()
        self._reload_scene()

    def remove_assembly(self, row: int):
        if len(self.project.assemblies) <= 1:
            QMessageBox.information(
                self, "No se puede", "El proyecto debe tener al menos un ensamblaje.")
            return
        h = self.project.assemblies[row]
        if QMessageBox.question(
                self, "Quitar ensamblaje",
                f"¿Quitar «{h.name}» del proyecto?\n"
                "(No borra el que esté guardado en la librería de ensamblajes.)"
                ) != QMessageBox.Yes:
            return
        self.project.assemblies.pop(row)
        self._active = max(0, min(self._active, len(self.project.assemblies) - 1))
        self.harness = self.project.assemblies[self._active]
        self._refresh_assembly_list()
        self._reload_scene()

    def save_assembly_to_library(self, row: int):
        h = self.project.assemblies[row]
        name, ok = QInputDialog.getText(
            self, "Guardar en librería de ensamblajes",
            "Nombre del ensamblaje en la librería:", text=h.name)
        if not ok or not name.strip():
            return
        import copy
        to_save = copy.deepcopy(h)
        to_save.name = name.strip()
        path = assembly_path_for(name.strip())
        if os.path.exists(path) and QMessageBox.question(
                self, "Ya existe",
                f"Ya hay un ensamblaje «{name.strip()}» en la librería. "
                "¿Reemplazarlo?") != QMessageBox.Yes:
            return
        to_save.save(path)
        self.statusBar().showMessage(
            f"Ensamblaje guardado en la librería: {os.path.basename(path)}", 5000)

    def add_assembly_from_library(self):
        items = discover_assemblies()
        if not items:
            QMessageBox.information(
                self, "Librería vacía",
                "No hay ensamblajes guardados todavía.\n"
                "Guarda uno con clic derecho ▸ «Guardar en librería de ensamblajes».")
            return
        names = [n for n, _ in items]
        name, ok = QInputDialog.getItem(
            self, "Añadir ensamblaje desde librería",
            "Ensamblaje:", names, 0, False)
        if not ok or not name:
            return
        path = dict(items)[name]
        try:
            h = Harness.load(path)            # copia independiente en el proyecto
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo cargar:\n{exc}")
            return
        h.name = self.project.unique_name(h.name or name)
        self._hydrate_assemblies([h])    # el archivo viene sin catálogo
        self.project.add_assembly(h)
        self._active = len(self.project.assemblies) - 1
        self.harness = h
        self._refresh_assembly_list()
        self._reload_scene()
        self.statusBar().showMessage(f"Ensamblaje «{h.name}» insertado.", 4000)

    def _build_library_dock(self) -> None:
        self.part_tree = PartTree(self.libraries)
        self.part_tree.itemDoubleClicked.connect(self._add_center)

        search = QLineEdit()
        search.setClearButtonEnabled(True)
        search.setPlaceholderText("🔎 Buscar por tipo o número de parte…")
        search.textChanged.connect(self.part_tree.apply_filter)

        wrap = QWidget(); v = QVBoxLayout(wrap)
        v.setContentsMargins(4, 4, 4, 4); v.setSpacing(4)
        v.addWidget(search); v.addWidget(self.part_tree)

        dock = QDockWidget("Componentes", self)
        dock.setWidget(wrap)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)

    def _build_props_dock(self) -> None:
        self.props = QWidget()
        self.props_layout = QVBoxLayout(self.props)
        self.props_layout.setAlignment(Qt.AlignTop)
        self.show_properties(None)
        dock = QDockWidget("Propiedades", self)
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
        self.tabs.addTab(self.bom_table, "BOM")
        self.tabs.addTab(self.cut_table, "Tabla de corte")
        self.tabs.addTab(self.net_table, "Netlist")

        # barra superior: control de tamaño de letra de los reportes (sobre todo
        # para el BOM, donde a veces el texto no se alcanza a leer).
        bar = QWidget()
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(6, 2, 6, 2)
        hb.addWidget(QLabel("Texto:"))
        self.report_pt_spin = QSpinBox()
        self.report_pt_spin.setRange(theme.MIN_REPORT_PT, theme.MAX_REPORT_PT)
        self.report_pt_spin.setValue(self._report_pt)
        self.report_pt_spin.setSuffix(" pt")
        self.report_pt_spin.setToolTip("Tamaño de letra de las tablas de reporte")
        self.report_pt_spin.valueChanged.connect(self._set_report_pt)
        hb.addWidget(self.report_pt_spin)
        hb.addStretch(1)

        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(self.tabs)

        dock = QDockWidget("Reportes", self)
        dock.setWidget(wrap)
        self._reports_dock = dock
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self.resizeDocks([self._props_dock, dock], [360, 500], Qt.Vertical)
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
        b_prev.setToolTip("Hoja anterior"); b_prev.clicked.connect(self._preview_prev)
        b_next = QPushButton("▶"); b_next.setFixedWidth(30)
        b_next.setToolTip("Hoja siguiente"); b_next.clicked.connect(self._preview_next)
        self._pv_page = QLabel("—")
        b_zout = QPushButton("－"); b_zout.setFixedWidth(30)
        b_zout.clicked.connect(self._preview.zoomOut)
        b_zin = QPushButton("＋"); b_zin.setFixedWidth(30)
        b_zin.clicked.connect(self._preview.zoomIn)
        b_fit = QPushButton("Ajustar"); b_fit.clicked.connect(self._preview.fitInView)
        b_ref = QPushButton("⟳"); b_ref.setFixedWidth(30)
        b_ref.setToolTip("Actualizar la vista previa")
        b_ref.clicked.connect(self.refresh_preview)
        self._pv_all = QCheckBox("Todo el proyecto")
        self._pv_all.toggled.connect(lambda _=False: self.refresh_preview())
        b_pdf = QPushButton("Guardar PDF…"); b_pdf.clicked.connect(self._preview_save_pdf)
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

        dock = QDockWidget("Vista previa PDF", self)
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
            self.statusBar().showMessage(f"No se pudo previsualizar: {exc}", 5000)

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
        path, _ = QFileDialog.getSaveFileName(self, "Guardar PDF", name, "PDF (*.pdf)")
        if not path:
            return
        try:
            pdfexport.export_pdf(
                assemblies, path, self._pdf_fields_base(),
                page_name=self.page_name, landscape=self.landscape,
                template=FrameTemplate.generic(self.project.logo),
                **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo exportar el PDF:\n{exc}")
            return
        self.statusBar().showMessage(f"PDF exportado: {path}", 6000)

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
            self._act(menu, "Por pines conectados (cables rectos)",
                      QKeySequence("Ctrl+L"), self.align_connected_nodes)
        else:
            menu.addAction("Por pines conectados (cables rectos)\tCtrl+L")\
                .triggered.connect(self.align_connected_nodes)
        menu.addSeparator()
        for label, mode in (("Bordes superiores", "top"),
                            ("Bordes inferiores", "bottom"),
                            ("Bordes izquierdos", "left"),
                            ("Bordes derechos", "right"),
                            ("Centros en horizontal", "vcenter"),
                            ("Centros en vertical", "hcenter")):
            menu.addAction(label).triggered.connect(
                lambda _=False, m=mode: self.align_edge_nodes(m))
        menu.addSeparator()
        menu.addAction("Distribuir en horizontal").triggered.connect(
            lambda: self.align_edge_nodes("hdist"))
        menu.addAction("Distribuir en vertical").triggered.connect(
            lambda: self.align_edge_nodes("vdist"))

    def align_connected_nodes(self) -> None:
        moved = self.scene.align_connected()
        if moved:
            self.statusBar().showMessage(
                f"{moved} nodo(s) alineado(s) por sus pines conectados", 4000)
        else:
            self.statusBar().showMessage(
                "Selecciona 2+ nodos unidos por hilos para alinearlos", 4000)

    def align_edge_nodes(self, mode: str) -> None:
        n = self.scene.align_edge(mode)
        if not n:
            self.statusBar().showMessage(
                "Selecciona al menos 2 nodos para alinear "
                "(3 para distribuir)", 4000)

    def show_canvas_menu(self, global_pos, scene_pos) -> None:
        """Menú contextual del lienzo (clic derecho): operaciones comunes
        sobre la selección + colocar elementos en el punto del clic."""
        sel = self.scene.selectedItems()
        movable = [it for it in sel if hasattr(it, "node_id")]
        menu = QMenu(self)

        a = menu.addAction("Editar…\tE")
        a.triggered.connect(self.edit_selected)
        a.setEnabled(len(sel) == 1)
        menu.addSeparator()

        a = menu.addAction("Copiar\tCtrl+C")
        a.triggered.connect(self.copy_selection); a.setEnabled(bool(movable))
        a = menu.addAction("Cortar\tCtrl+X")
        a.triggered.connect(self.cut_selection); a.setEnabled(bool(movable))
        a = menu.addAction("Pegar\tCtrl+V")
        a.triggered.connect(self.paste_clipboard)
        a.setEnabled(bool(self._clipboard))
        menu.addSeparator()

        a = menu.addAction("Voltear horizontal\tX")
        a.triggered.connect(self.flip_selected_h); a.setEnabled(bool(sel))
        a = menu.addAction("Voltear vertical\tY")
        a.triggered.connect(self.flip_selected_v); a.setEnabled(bool(sel))
        al = menu.addMenu("Alinear")
        self._fill_align_menu(al)
        al.setEnabled(len(movable) >= 2)
        menu.addSeparator()

        col = menu.addMenu("Colocar aquí")
        col.addAction("Texto libre…").triggered.connect(
            lambda: self.add_text_note(scene_pos))
        col.addAction("Cajetín de ensamblaje…").triggered.connect(
            lambda: self.add_assembly_note(scene_pos))
        menu.addSeparator()

        a = menu.addAction("Eliminar\tSupr")
        a.triggered.connect(self.scene.delete_selected)
        a.setEnabled(bool(sel))
        menu.exec(global_pos)

    # ----- toolbar / menu --------------------------------------------
    def _build_toolbar(self) -> None:
        tb = QToolBar("Acciones")
        tb.setIconSize(QSize(22, 22))
        # acciones principales con icono (estilo KiCad). Se irán agregando más
        # iconos conforme avance el proyecto.
        self._tb_action(tb, icons.new_icon(), "Nuevo", self.new_file,
                        "Nuevo proyecto")
        self._tb_action(tb, icons.open_icon(), "Abrir", self.open_file,
                        "Abrir proyecto / arnés")
        self._tb_action(tb, icons.save_icon(), "Guardar", self.save_file,
                        "Guardar proyecto (Ctrl+S)")
        self._tb_action(tb, icons.preview_icon(), "Vista previa",
                        self.toggle_preview,
                        "Vista previa PDF en panel lateral (Ctrl+P)")
        self._tb_action(tb, icons.pdf_icon(), "PDF", self.export_assembly_pdf,
                        "Exportar ensamblaje a PDF")
        self._tb_action(tb, icons.svg_icon(), "SVG", self.export_assembly_svg,
                        "Exportar ensamblaje a SVG (vectorial)")
        tb.addSeparator()
        self._tb_action(tb, icons.text_icon(), "Texto", self.add_text_note,
                        "Agregar texto libre (anotación en la hoja)")
        tb.addSeparator()
        self._tb_action(tb, icons.sync_icon(), "Actualizar",
                        self.update_from_libraries,
                        "Actualizar componentes desde las librerías "
                        "(pines, imágenes, catálogo)")
        tb.addSeparator()
        self._tb_action(tb, icons.flip_h_icon(), "Voltear H",
                        self.flip_selected_h,
                        "Voltear selección izquierda↔derecha (tecla X)")
        self._tb_action(tb, icons.flip_v_icon(), "Voltear V",
                        self.flip_selected_v,
                        "Voltear selección arriba↔abajo (tecla Y)")
        self._tb_action(tb, icons.fit_icon(), "Encajar hoja", self.fit_page,
                        "Encajar la hoja en la vista (Espacio)")
        tb.addSeparator()
        tb.addWidget(QLabel(" Hilo suelto — AWG: "))
        self.gauge_combo = QComboBox(); self.gauge_combo.addItems(AWG_SIZES)
        self.gauge_combo.setCurrentText(self.scene.default_gauge)
        self.gauge_combo.currentTextChanged.connect(
            lambda v: setattr(self.scene, "default_gauge", v))
        tb.addWidget(self.gauge_combo)
        tb.addWidget(QLabel("  Color: "))
        self.color_combo = QComboBox(); self.color_combo.addItems(list(WIRE_COLORS))
        self.color_combo.setCurrentText(self.scene.default_color)
        self.color_combo.currentTextChanged.connect(
            lambda v: setattr(self.scene, "default_color", v))
        tb.addWidget(self.color_combo)
        self.addToolBar(tb)

    def _tb_action(self, tb, icon, text, slot, tip):
        a = QAction(icon, text, self)
        a.setToolTip(tip)
        a.triggered.connect(slot)
        tb.addAction(a)
        return a

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&Archivo")
        self._act(m, "Nuevo proyecto", QKeySequence.New, self.new_file)
        self._act(m, "Abrir proyecto / arnés…", QKeySequence.Open, self.open_file)
        self._act(m, "Guardar proyecto", QKeySequence.Save, self.save_file)
        self._act(m, "Guardar proyecto como…", QKeySequence.SaveAs, self.save_file_as)
        m.addSeparator()
        self._act(m, "Datos del proyecto (autor, versión, logo)…", None,
                  self.edit_project_info)
        self._act(m, "Campos generales de componentes…", None,
                  self.edit_field_templates)
        # configuración de hoja (documento/impresión)
        hoja = m.addMenu("Configurar hoja")
        self._frame_act = QAction("Mostrar marco y cajetín", self, checkable=True)
        self._frame_act.setChecked(self.show_frame)
        self._frame_act.triggered.connect(self._toggle_frame)
        hoja.addAction(self._frame_act); self.addAction(self._frame_act)
        hoja.addSeparator()
        smenu = hoja.addMenu("Tamaño")
        self._page_size_group = QActionGroup(self)
        self._page_size_group.setExclusive(True)
        for nm in ("A4", "A3", "A2", "A1"):
            a = QAction(nm, self, checkable=True)
            a.setChecked(nm == self.page_name)
            a.triggered.connect(lambda _=False, n=nm: self._set_page_size(n))
            self._page_size_group.addAction(a); smenu.addAction(a)
        omenu = hoja.addMenu("Orientación")
        self._page_orient_group = QActionGroup(self)
        self._page_orient_group.setExclusive(True)
        for label, land in (("Vertical", False), ("Horizontal", True)):
            a = QAction(label, self, checkable=True)
            a.setChecked(land == self.landscape)
            a.triggered.connect(lambda _=False, l=land: self._set_page_orient(l))
            self._page_orient_group.addAction(a); omenu.addAction(a)
        m.addSeparator()
        # exportar agrupado: PDF + SVG + CSV (las hojas incluidas se eligen
        # en Preferencias ▸ Impresión y exportación)
        ex = m.addMenu("Exportar")
        pdf = ex.addMenu("PDF")
        self._act(pdf, "Vista previa PDF (panel)…", QKeySequence.Print,
                  self.toggle_preview)
        self._act(pdf, "Vista previa de impresión (diálogo)…", None,
                  self.preview_assembly_pdf)
        pdf.addSeparator()
        self._act(pdf, "Proyecto completo…", None, self.export_project_pdf)
        a = self._act(pdf, "Ensamblaje actual…", QKeySequence("Ctrl+Shift+P"),
                      self.export_assembly_pdf)
        a.setWhatsThis("Exportar ensamblaje a PDF")   # nombre en Atajos
        svg = ex.addMenu("SVG (vectorial)")
        self._act(svg, "Proyecto completo…", None, self.export_project_svg)
        a = self._act(svg, "Ensamblaje actual…", QKeySequence("Ctrl+Shift+E"),
                      self.export_assembly_svg)
        a.setWhatsThis("Exportar ensamblaje a SVG")   # nombre en Atajos
        csv = ex.addMenu("CSV")
        self._act(csv, "BOM compras (totales)…", None,
                  lambda: self._export(reports.purchase_bom_to_csv, "bom_compras"))
        self._act(csv, "BOM armado (qué va con qué)…", None,
                  lambda: self._export(reports.bom_to_csv, "bom_armado"))
        self._act(csv, "Tabla de corte…", None, lambda: self._export(reports.cut_list_to_csv, "cutlist"))
        self._act(csv, "Netlist…", None, lambda: self._export(reports.netlist_to_csv, "netlist"))
        ex.addSeparator()
        self._act(ex, "Configurar impresión…", None,
                  lambda: self.open_settings(page="Impresión y exportación"))

        e = self.menuBar().addMenu("&Edición")
        self._act(e, "Deshacer", QKeySequence.Undo, self.undo)
        a_redo = self._act(e, "Rehacer", QKeySequence.Redo, self.redo)
        a_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        e.addSeparator()
        # atajos acotados al lienzo para no pisar el copiar/pegar de los
        # campos de texto del panel de propiedades
        for text, seq, slot in (
                ("Copiar", QKeySequence.Copy, self.copy_selection),
                ("Cortar", QKeySequence.Cut, self.cut_selection),
                ("Pegar", QKeySequence.Paste, self.paste_clipboard)):
            a = QAction(text, self)
            a.setShortcut(seq)
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.triggered.connect(slot)
            e.addAction(a)
            self.view.addAction(a)
        e.addSeparator()
        self._act(e, "Borrar selección", QKeySequence.Delete,
                  lambda: self.scene.delete_selected())
        e.addSeparator()
        self._act(e, "Voltear horizontal (X)", None, self.flip_selected_h)
        self._act(e, "Voltear vertical (Y)", None, self.flip_selected_v)
        e.addSeparator()
        self._act(e, "Cancelar conexión (Esc)", None,
                  lambda: self.scene.cancel_pending())

        e.addSeparator()
        alinear = e.addMenu("Alinear")
        self._fill_align_menu(alinear, register_shortcut=True)

        # menú Colocar (estilo KiCad): lo que se agrega a la hoja
        col = self.menuBar().addMenu("&Colocar")
        self._act(col, "Cajetín de ensamblaje…", QKeySequence("Ctrl+B"),
                  self.add_assembly_note)
        self._act(col, "Texto libre…", QKeySequence("Ctrl+T"),
                  self.add_text_note)

        en = self.menuBar().addMenu("&Ensamblaje")
        self._act(en, "Nuevo ensamblaje", QKeySequence("Ctrl+Shift+N"),
                  self.add_assembly)
        self._act(en, "Renombrar ensamblaje…", None,
                  lambda: self.rename_assembly(self._active))
        self._act(en, "Duplicar ensamblaje", QKeySequence("Ctrl+D"),
                  lambda: self.duplicate_assembly(self._active))
        en.addSeparator()
        self._act(en, "Guardar ensamblaje actual…", None,
                  self.save_current_assembly)
        self._act(en, "Añadir desde librería de ensamblajes…", None,
                  self.add_assembly_from_library)
        self._act(en, "Guardar ensamblaje en librería…", None,
                  lambda: self.save_assembly_to_library(self._active))
        en.addSeparator()
        self._act(en, "Quitar ensamblaje del proyecto", None,
                  lambda: self.remove_assembly(self._active))

        lib = self.menuBar().addMenu("&Librería")
        self._act(lib, "Gestor de librerías…", None,
                  lambda: self.open_settings(page="Librerías"))
        lib.addSeparator()
        self._act(lib, "Nueva librería…", None, self.new_library)
        self._act(lib, "Importar librería (carpeta)…", None, self.import_library)
        self._act(lib, "Agregar librería con apodo (tabla)…", None,
                  self.add_library_with_nickname)
        self._act(lib, "Guardar tabla de librerías en el proyecto…", None,
                  self.save_library_table_to_project)
        self._act(lib, "Nuevo componente…", None, self.open_component_editor)
        lib.addSeparator()
        self._act(lib, "Actualizar componentes desde librerías…",
                  QKeySequence("F5"), self.update_from_libraries)
        self._act(lib, "Empaquetar imágenes en el proyecto (portátil)…", None,
                  self.package_project_images)
        self._act(lib, "Abrir carpeta de librerías…", None, self.reveal_libraries_root)

        v = self.menuBar().addMenu("&Ver")
        self._act(v, "Encajar hoja en la vista (Espacio)", None, self.fit_page)

        # menú de preferencias (estilo KiCad): todas las opciones en un solo
        # diálogo con categorías; el tema y demás ajustes viven ahí
        pr = self.menuBar().addMenu("&Preferencias")
        self._act(pr, "Preferencias…", QKeySequence("Ctrl+,"),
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
        theme.save_theme(name)

    # ----- marco de hoja (plantilla en el lienzo) --------------------
    def _frame_fields(self) -> dict:
        from datetime import date
        return {
            "project": self.project.name,
            "assembly": self.harness.name,
            "author": self.project.author,
            "version": self.project.version,
            "logo": self.project.logo,
            "date": date.today().isoformat(),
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
            ("Encajar hoja en la vista", "Espacio"),
            ("Voltear selección horizontal", "X"),
            ("Voltear selección vertical", "Y"),
            ("Editar elemento seleccionado", "E"),
            ("Borrar selección (lienzo)", "Supr / Retroceso"),
            ("Cancelar conexión en curso", "Esc"),
            ("Zoom del lienzo", "Rueda del ratón"),
        ]
        return rows

    def open_settings(self, page: str | None = None) -> None:
        fam, pt = theme.saved_ui_font()
        scr, prn = theme.saved_palettes()
        dlg = PreferencesDialog({
            "theme": theme.saved_theme(),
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
        # librerías externas
        if r["library_paths"] != self.library_paths:
            self.library_paths = r["library_paths"]
            theme.save_library_paths(self.library_paths)
            self._load_all_libraries()
            self.statusBar().showMessage(
                f"Librerías recargadas ({len(self.libraries)} en total)", 5000)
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
            "Cajetín agregado · arrástralo a su sitio · doble clic para editar", 5000)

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
            "Texto agregado · arrástralo a su sitio · doble clic para editar", 5000)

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
                self, "Sin librería",
                f"«{pn}» no está en una librería cargada; no se puede editar.")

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
        builtin = ComponentLibrary.load_builtin()
        libs: list[ComponentLibrary] = [builtin]
        seen_dirs: set[str] = (
            {os.path.abspath(builtin.directory)} if builtin.directory else set())
        seen_nicks: set[str] = {builtin.name}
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
        if hasattr(self, "part_tree"):
            self.part_tree.libraries = self.libraries
            self.part_tree.populate()

    def add_library_with_nickname(self):
        """Agrega una librería a la tabla GLOBAL con un apodo explícito (estilo
        KiCad): la carpeta puede llamarse distinto al apodo y vivir donde sea."""
        d = QFileDialog.getExistingDirectory(
            self, "Carpeta de la librería (cualquier ubicación)")
        if not d:
            return
        default = os.path.basename(d.rstrip("/\\")) or "Librería"
        nick, ok = QInputDialog.getText(
            self, "Apodo de la librería",
            "Apodo (nickname) con el que se referenciará en los proyectos:",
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
            f"Librería «{nick}» agregada a la tabla global.", 5000)

    def save_library_table_to_project(self):
        """Escribe la tabla de librerías DENTRO de la carpeta del proyecto, con
        rutas portables (${PROJ}/${LIBS}). Así el proyecto lleva consigo a qué
        apodos resolver, aunque la otra PC tenga las carpetas en otro sitio."""
        proj_dir = self._project_dir()
        if not proj_dir:
            QMessageBox.information(
                self, "Tabla de librerías",
                f"Primero guarda el proyecto como carpeta ({PROJECT_EXT}).\n\n"
                f"La tabla por proyecto se guarda junto al {PROJECT_EXT}.")
            return
        table = LibraryTable(source_path=project_table_path(proj_dir))
        builtin_name = ComponentLibrary.load_builtin().name
        for lib in self.libraries:
            if lib.name == builtin_name or not lib.directory:
                continue   # la estándar va embebida; no se tabula
            table.add(lib.name,
                      portable_table_path(lib.directory, project_dir=proj_dir))
        table.save()
        QMessageBox.information(
            self, "Tabla de librerías",
            f"Tabla guardada en el proyecto ({len(table.entries)} librería/s):\n"
            f"{table.source_path}\n\n"
            "Al abrir el proyecto en otra PC, las librerías se resolverán por "
            "apodo según esta tabla.")

    def load_library(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de librería externa")
        if d:
            self.libraries.append(ComponentLibrary.load(d))
            register_libraries(self.libraries)   # registra nickname->carpeta
            self.part_tree.populate()
            self.scene.rebuild()                  # ya resuelve imágenes nuevas
            self.statusBar().showMessage(f"Librería cargada: {d}", 4000)

    def new_library(self):
        name, ok = QInputDialog.getText(self, "Nueva librería",
                                        "Nombre de la librería:")
        if not ok or not name.strip():
            return
        std = ensure_libraries_root()
        # elegir DÓNDE crearla (por defecto, la carpeta estándar; puede ser
        # cualquier carpeta, p.ej. una que hayas agregado en el gestor).
        parent = QFileDialog.getExistingDirectory(
            self, "Carpeta donde crear la librería (por defecto, la estándar)", std)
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
        self.statusBar().showMessage(f"Librería creada: {path}", 6000)

    def import_library(self):
        d = QFileDialog.getExistingDirectory(
            self, "Carpeta de librería a importar (se copiará a librerias/)")
        if not d:
            return
        try:
            lib = import_library_folder(d)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo importar:\n{exc}")
            return
        self.libraries.append(lib)
        register_libraries(self.libraries)   # registra nickname->carpeta
        self.part_tree.populate()
        self.scene.rebuild()                  # resuelve ya las imágenes del proyecto
        self.statusBar().showMessage(
            f"Librería importada: {lib.name} ({len(lib)} componentes)", 5000)

    def reveal_libraries_root(self):
        QMessageBox.information(
            self, "Carpeta de librerías",
            "Las librerías compartibles viven en:\n\n"
            f"{ensure_libraries_root()}\n\n"
            "Cada subcarpeta es una librería. Copia ahí la carpeta de otra "
            "persona (o usa «Importar librería») y reiníciala para verla.")

    def open_component_editor(self):
        dlg = ComponentEditorDialog(self.libraries, self)
        if dlg.exec() and dlg.saved_library is not None:
            self.part_tree.populate()
            self.statusBar().showMessage("Componente guardado en su archivo JSON.", 4000)

    # ----- edicion de componentes de libreria ------------------------
    def edit_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        old_pn = comp.part_number
        dlg = ComponentEditorDialog(self.libraries, self,
                                    component=comp, edit_library=lib)
        if dlg.exec() and dlg.saved_library is not None:
            # propaga los cambios a las instancias ya colocadas (sin re-arrastrar)
            n = self._propagate_part_to_instances(dlg.saved_component, old_pn)
            self.part_tree.populate()
            self.scene.rebuild()
            self.refresh_reports()
            self.statusBar().showMessage(
                f"Componente actualizado en «{lib.name}» · "
                f"{n} instancia(s) sincronizada(s).", 5000)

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
        pools = [("connector", lambda h: h.connectors),
                 ("cable", lambda h: h.cables)]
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
        self.scene.rebuild()
        self.refresh_reports()
        msg = f"{updated} instancia(s) sincronizada(s) con las librerías."
        if missing:
            faltan = ", ".join(sorted(missing)[:8])
            extra = "…" if len(missing) > 8 else ""
            QMessageBox.information(
                self, "Actualizar desde librerías",
                f"{msg}\n\nNo se encontró en ninguna librería cargada "
                f"({len(missing)} part number/s):\n{faltan}{extra}\n\n"
                "Importa la librería correspondiente y vuelve a intentarlo.")
        else:
            self.statusBar().showMessage(msg, 6000)

    def package_project_images(self) -> None:
        """OPCIONAL: copia las imágenes usadas dentro de ``<proyecto>/cache`` para
        que el proyecto abra en otra PC aunque no tenga las librerías. No se hace
        al guardar; es una acción explícita ("archivar/empaquetar")."""
        if (not self.current_path or
                os.path.splitext(self.current_path)[1].lower() != PROJECT_EXT):
            QMessageBox.information(
                self, "Empaquetar imágenes",
                f"Primero guarda el proyecto como carpeta ({PROJECT_EXT}).\n\n"
                "El empaquetado copia las imágenes usadas dentro de la carpeta "
                "del proyecto para que abra en otra PC sin tener las librerías.")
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
            extra = (f"\n\nNo se pudieron resolver {len(missing)} imagen(es) "
                     f"(importa esas librerías y reintenta):\n{faltan}{mas}")
        QMessageBox.information(
            self, "Empaquetar imágenes",
            f"Empaquetadas en «{os.path.basename(project_dir)}/cache»: "
            f"{copied} imagen(es)." + (extra if extra else
             "\n\nEl proyecto ahora abre con sus imágenes aunque la otra PC no "
             "tenga las librerías."))

    def duplicate_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        import copy
        clone = copy.deepcopy(comp)
        clone.image = comp.image_abs()   # absoluta: se re-importará al guardar
        clone.source_path = ""
        clone.part_number = f"{comp.part_number}-copia"
        dlg = ComponentEditorDialog(self.libraries, self, component=clone)
        if dlg.exec() and dlg.saved_library is not None:
            self.part_tree.populate()
            self.statusBar().showMessage("Componente duplicado.", 4000)

    def delete_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        if QMessageBox.question(
                self, "Eliminar componente",
                f"¿Eliminar «{comp.part_number}» de la librería «{lib.name}»?\n"
                "Se borrará su archivo JSON (las instancias ya colocadas se "
                "conservan).") != QMessageBox.Yes:
            return
        lib.remove_component(comp)
        self.part_tree.populate()
        self.statusBar().showMessage("Componente eliminado de la librería.", 4000)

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
                self, "Eliminar subgrupo",
                f"¿Eliminar el subgrupo «{path}» y sus {len(comps)} "
                f"componente(s) de «{lib.name}»?\n"
                "Se borrarán sus archivos JSON (las instancias ya colocadas se "
                "conservan).") != QMessageBox.Yes:
            return
        for c in list(comps):
            lib.remove_component(c)
        self.part_tree.populate()
        self.statusBar().showMessage(
            f"Subgrupo «{path}» eliminado ({len(comps)} componentes).", 4000)

    def rename_library_category(self, lib, kind, path):
        if lib is None:
            return
        comps = self._category_members(lib, kind, path)
        if not comps:
            return
        segs = path.split("/")
        new_leaf, ok = QInputDialog.getText(
            self, "Renombrar subgrupo", "Nuevo nombre del subgrupo:",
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
        self.part_tree.populate()
        self.statusBar().showMessage(
            f"Subgrupo renombrado a «{new_path}».", 4000)

    def delete_library(self, lib):
        if lib is None:
            return
        from ..model.library import LIBRARIES_ROOT
        root = os.path.abspath(LIBRARIES_ROOT)
        d = os.path.abspath(lib.directory)
        # solo librerías de usuario (dentro de librerias/); la estándar se protege
        if not d.startswith(root + os.sep):
            QMessageBox.information(
                self, "No editable",
                "La librería estándar no se puede eliminar.\n"
                "Solo las librerías de usuario (en la carpeta «librerias/»).")
            return
        if QMessageBox.question(
                self, "Eliminar librería",
                f"¿Eliminar la librería «{lib.name}» y TODA su carpeta?\n\n"
                f"{d}\n\nEsta acción no se puede deshacer.") != QMessageBox.Yes:
            return
        import shutil
        try:
            shutil.rmtree(d)
        except OSError as exc:
            QMessageBox.warning(self, "Error", f"No se pudo borrar:\n{exc}")
            return
        if lib in self.libraries:
            self.libraries.remove(lib)
        self.part_tree.populate()
        self.statusBar().showMessage(f"Librería «{lib.name}» eliminada.", 4000)

    # ----- propiedades -----------------------------------------------
    def _clear_props(self):
        while self.props_layout.count():
            w = self.props_layout.takeAt(0).widget()
            if w:
                w.deleteLater()

    def _form(self):
        wrap = QWidget(); form = QFormLayout(wrap)
        self.props_layout.addWidget(wrap)
        return form

    def show_properties(self, obj):
        self._clear_props()
        if obj is None:
            lbl = QLabel("Sin selección.\nSelecciona un conector, un cable o un hilo.")
            lbl.setStyleSheet("color:#90a4ae;")
            self.props_layout.addWidget(lbl)
        elif isinstance(obj, Connector):
            self._props_connector(obj)
        elif isinstance(obj, Cable):
            self._props_cable(obj)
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
                    self, "Color no disponible",
                    f"No puedes sacar este puenteo del cable «{pn}»:\n"
                    f"no tiene un conductor de color {w.color}.\n\n"
                    f"Colores disponibles: {', '.join(colors)}.")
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
            lbl = QLabel("(no está en una librería cargada)")
            lbl.setStyleSheet("color:#90a4ae;")
            row.addWidget(lbl)
        else:
            btn = QPushButton(f"Editar «{pn}» en {lib.name}…")
            btn.clicked.connect(lambda: self.edit_library_component(lib, part))
            row.addWidget(btn)
        return wrap

    def _props_connector(self, c: Connector):
        self.props_layout.addWidget(QLabel(f"<b>Conector {c.ref}</b>"))
        form = self._form()
        ref = QLineEdit(c.ref)
        ref.editingFinished.connect(lambda: (setattr(c, "ref", ref.text()), self._repaint()))
        form.addRow("Referencia", ref)
        form.addRow("SKU", QLabel(c.sku or "—"))
        form.addRow("Part number", QLabel(c.part_number or "—"))
        form.addRow("Fabricante", QLabel(c.manufacturer or "—"))
        form.addRow("Descripción", QLabel(c.description or "—"))
        side = QComboBox()
        for label, val in SIDE_LABELS:
            side.addItem(label, val)
        side.setCurrentIndex(_SIDE_VALUES.index(c.side) if c.side in _SIDE_VALUES else 0)
        side.currentIndexChanged.connect(lambda: self._set_side(c, side.currentData()))
        form.addRow("Salida de cables", side)
        if c.terminal or c.terminal_desc:
            t_info = c.terminal
            if c.terminal_desc:
                t_info = f"{t_info}  ({c.terminal_desc})" if t_info else c.terminal_desc
            lbl = QLabel(t_info)
            lbl.setStyleSheet("color:#90a4ae;")
            form.addRow("Terminal (librería)", lbl)
        form.addRow("Librería", self._edit_in_library_row("connector", c.part_number))
        self._general_fields_rows(form, c)

        self.props_layout.addWidget(QLabel("<b>Pines</b>  (señal · terminal):"))
        term_choices = self._terminal_choices(c.part_number)
        inherit_lbl = (f"(hereda: {c.terminal})" if c.terminal
                       else "(hereda — conector sin terminal)")
        for pin in c.pins:
            wrap = QWidget(); row = QHBoxLayout(wrap); row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(QLabel(f"  {pin.number}"))
            sig_edit = QLineEdit(pin.name); sig_edit.setPlaceholderText("señal…")
            sig_edit.editingFinished.connect(
                lambda e=sig_edit, p=pin: (setattr(p, "name", e.text()), self._repaint()))
            row.addWidget(sig_edit, 2)

            # selector restringido a la lista de la librería (sin texto libre)
            term_combo = QComboBox()
            term_combo.addItem(inherit_lbl, "")     # vacío = hereda del conector
            term_combo.addItem("Sin terminal", "-")  # explícitamente sin terminal
            for pn, label in term_choices:
                term_combo.addItem(label, pn)
            cur = pin.terminal.strip()
            idx = term_combo.findData(cur)
            if idx < 0 and cur not in ("", "-"):
                # PN heredado de un proyecto previo que ya no está en la librería
                term_combo.addItem(f"{cur}  (fuera de librería)", cur)
                idx = term_combo.count() - 1
            term_combo.setCurrentIndex(max(idx, 0))
            term_combo.setToolTip(
                "Terminal de este pin (solo opciones de la librería).\n"
                "  hereda  →  usa el terminal por defecto del conector\n"
                "  sin terminal  →  este pin no lleva contacto\n"
                "  PN  →  terminal específico para este pin"
            )

            def _update_terminal(idx, p=pin, combo=term_combo):
                p.terminal = (combo.currentData() or "").strip()
                self.refresh_reports()
                self._repaint()

            term_combo.activated.connect(_update_terminal)
            row.addWidget(term_combo, 2)
            self.props_layout.addWidget(wrap)

    def _props_cable(self, c: Cable):
        self.props_layout.addWidget(QLabel(f"<b>Cable {c.ref}</b>"))
        form = self._form()
        ref = QLineEdit(c.ref)
        ref.editingFinished.connect(lambda: (setattr(c, "ref", ref.text()), self._repaint()))
        form.addRow("Referencia", ref)
        form.addRow("Tipo", QLabel(f"<b>{c.type_label()}</b>"))
        form.addRow("SKU", QLabel(c.sku or "—"))
        form.addRow("Part number", QLabel(c.part_number or "—"))
        form.addRow("Fabricante", QLabel(c.manufacturer or "—"))
        form.addRow("Calibre", QLabel(f"AWG {c.gauge}"))
        form.addRow("Conductores", QLabel(
            ", ".join(f"{i+1}:{col}" for i, col in enumerate(c.conductor_colors))))
        length = QDoubleSpinBox(); length.setRange(0, 100000); length.setSuffix(" mm")
        length.setValue(c.length_mm)
        length.valueChanged.connect(lambda v: (setattr(c, "length_mm", v), self._repaint()))
        form.addRow("Longitud", length)
        form.addRow("Librería", self._edit_in_library_row("cable", c.part_number))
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
        self.props_layout.addWidget(QLabel(f"<b>Cajetín: {n.title}</b>"))
        lbl = QLabel("Tabla terminal↔conector colocable en la hoja "
                     "(se imprime con el diagrama).")
        lbl.setStyleSheet("color:#90a4ae;"); lbl.setWordWrap(True)
        self.props_layout.addWidget(lbl)
        btn = QPushButton("Editar cajetín…")
        btn.clicked.connect(lambda: self.edit_note(n))
        self.props_layout.addWidget(btn)
        self.props_layout.addStretch(1)

    def _props_text(self, t: TextNote):
        self.props_layout.addWidget(QLabel("<b>Texto libre</b>"))
        lbl = QLabel("Anotación colocable en la hoja (se imprime con el "
                     "diagrama).")
        lbl.setStyleSheet("color:#90a4ae;"); lbl.setWordWrap(True)
        self.props_layout.addWidget(lbl)
        btn = QPushButton("Editar texto…")
        btn.clicked.connect(lambda: self.edit_text_note(t))
        self.props_layout.addWidget(btn)
        self.props_layout.addStretch(1)

    def _props_wire(self, w: Wire):
        self.props_layout.addWidget(QLabel("<b>Hilo / conexión</b>"))
        form = self._form()
        form.addRow("Desde", QLabel(self.harness.endpoint_label(w.a)))
        form.addRow("Hasta", QLabel(self.harness.endpoint_label(w.b)))
        on_cable = w.a.kind == "cable" or w.b.kind == "cable"
        sig = QLineEdit(w.signal)
        sig.editingFinished.connect(lambda: (setattr(w, "signal", sig.text()), self.refresh_reports()))
        form.addRow("Señal", sig)
        g, col = self.harness.wire_style(w)
        if on_cable:
            form.addRow("AWG", QLabel(f"{g}  (heredado del cable)"))
            form.addRow("Color", QLabel(f"{col}  (heredado del cable)"))
        else:
            gauge = QComboBox(); gauge.addItems(AWG_SIZES); gauge.setCurrentText(w.gauge)
            gauge.currentTextChanged.connect(lambda v: (setattr(w, "gauge", v), self._refresh_styles()))
            form.addRow("AWG", gauge)
            color = QComboBox(); color.addItems(list(WIRE_COLORS)); color.setCurrentText(w.color)
            color.currentTextChanged.connect(lambda v: (setattr(w, "color", v), self._refresh_styles()))
            form.addRow("Color", color)
            length = QDoubleSpinBox(); length.setRange(0, 100000); length.setSuffix(" mm")
            length.setValue(w.length_mm)
            length.valueChanged.connect(lambda v: (setattr(w, "length_mm", v), self._repaint()))
            form.addRow("Longitud", length)

            # ----- puenteo / cable de origen -----
            jumper = QCheckBox("Es puenteo (se saca y vuelve)")
            jumper.setChecked(w.is_jumper)
            form.addRow("Puenteo", jumper)
            extra = QDoubleSpinBox(); extra.setRange(0, 100000); extra.setSuffix(" mm")
            extra.setValue(w.extra_length_mm)
            extra.setToolTip("Cable extra para enrutar el puenteo (se suma al BOM/corte)")
            extra.valueChanged.connect(lambda v: (setattr(w, "extra_length_mm", v), self._repaint()))
            form.addRow("Longitud extra", extra)
            jumper.toggled.connect(
                lambda on: (setattr(w, "is_jumper", on),
                            extra.setEnabled(on), self._repaint()))
            extra.setEnabled(w.is_jumper)

            source = QComboBox()
            source.addItem("— suelto (sin origen) —", "")
            for pn, label in self._stock_cables():
                source.addItem(label, pn)
            if w.source_cable and source.findData(w.source_cable) < 0:
                source.addItem(w.source_cable, w.source_cable)
            source.setCurrentIndex(max(0, source.findData(w.source_cable)))
            source.setToolTip("Cable de stock del que se corta este hilo (BOM lo acumula)")
            source.currentIndexChanged.connect(
                lambda: self._set_wire_source(w, source))
            form.addRow("Sacar de cable", source)

            cut = QLineEdit(w.cut_group)
            cut.setPlaceholderText("vacío = mismo corte que el resto de ese cable")
            cut.setToolTip(
                "Conductores del mismo cable de origen y mismo grupo de corte "
                "cuentan como UN corte (el máximo). Deja vacío si todo sale del "
                "mismo corte; usa etiquetas (1, 2…) para cortes separados.")
            cut.editingFinished.connect(
                lambda: (setattr(w, "cut_group", cut.text().strip()),
                         self.refresh_reports()))
            form.addRow("Grupo de corte", cut)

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
    def refresh_reports(self):
        self._fill_bom(self.bom_table, reports.bill_of_materials(self.harness))
        self._fill(self.cut_table,
                   ["Cable", "Señal", "AWG", "Color", "mm", "Desde", "Hasta"],
                   [[r.cable, r.signal, r.gauge, r.color, str(r.length_mm),
                     r.from_end, r.to_end] for r in reports.cut_list(self.harness)])
        self._fill(self.net_table, ["Net", "Pines"],
                   [[name, " , ".join(labels)]
                    for name, labels in reports.netlist(self.harness)])
        n, w, cab = (len(self.harness.connectors), len(self.harness.wires),
                     len(self.harness.cables))
        title_parts = [f"{n} conectores", f"{cab} cables", f"{w} hilos"]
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
        headers = ["Categoría", "SKU", "Item", "Descripción", "Cant.", "Ud"]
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
        self.project = Project("Proyecto sin titulo")
        self.project.add_assembly(Harness("Ensamblaje 1"))
        self._active = 0
        self.harness = self.project.assemblies[0]
        self.current_path = None
        set_project_dir("")
        self._load_all_libraries()   # descarta la tabla por-proyecto anterior
        self._refresh_assembly_list()
        self._reload_scene()
        self._mark_clean()
        self._clear_recovery()

    def open_file(self):
        flt = (f"Proyecto ({'*' + PROJECT_EXT});;"
               f"Ensamblaje ({'*' + ASSEMBLY_EXT});;"
               "Proyecto / Arnés JSON (*.json);;Todos (*)")
        path, _ = QFileDialog.getOpenFileName(
            self, "Abrir proyecto o ensamblaje", "", flt)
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
                self.project = Project(h.name or "Proyecto")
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
            self._mark_clean()
            self._clear_recovery()
            if missing:
                faltan = ", ".join(sorted(missing)[:6])
                extra = "…" if len(missing) > 6 else ""
                self.statusBar().showMessage(
                    f"Sin librería para {len(missing)} part number(s): "
                    f"{faltan}{extra} — importa la librería y pulsa F5", 9000)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo abrir:\n{exc}")

    def _save_to(self, path: str) -> None:
        """Guarda según la extensión: formato carpeta (PROJECT_EXT) o JSON."""
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            self.project.save_project(path)
        else:
            self.project.save(path)

    def save_file(self):
        if self.current_path:
            self._save_to(self.current_path)
            self.statusBar().showMessage(f"Guardado en {self.current_path}", 4000)
            self._mark_clean()
            self._clear_recovery()
            self.refresh_reports()
        else:
            self.save_file_as()

    def save_file_as(self):
        if not self.project.name or self.project.name == "Proyecto sin titulo":
            suggested = "Proyecto"
        else:
            suggested = self.project.name
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar proyecto (se creará una carpeta con su nombre)",
            f"{suggested}{PROJECT_EXT}",
            f"Proyecto ({'*' + PROJECT_EXT});;Proyecto JSON (*.json)")
        if not path:
            return
        # extensión por defecto si el usuario no la escribió
        if not os.path.splitext(path)[1]:
            path += PROJECT_EXT
        # si el proyecto sigue sin nombre propio, toma el del archivo
        if not self.project.name or self.project.name == "Proyecto sin titulo":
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
            QMessageBox.critical(self, "Error", f"No se pudo guardar:\n{exc}")
            return
        self.current_path = path
        set_project_dir(os.path.dirname(path))
        self._mark_clean()
        self._clear_recovery()
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            self.statusBar().showMessage(
                f"Proyecto guardado en la carpeta: {os.path.dirname(path)}", 6000)
        else:
            self.statusBar().showMessage(f"Guardado en {path}", 4000)
        self.refresh_reports()

    def save_current_assembly(self):
        """Guarda SOLO el ensamblaje activo en su propio archivo."""
        default = f"{self.harness.name}{ASSEMBLY_EXT}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar ensamblaje", default,
            f"Ensamblaje ({'*' + ASSEMBLY_EXT});;JSON (*.json)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ASSEMBLY_EXT
        try:
            self.harness.save(path)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo guardar:\n{exc}")
            return
        self.harness.filename = os.path.basename(path)
        self.statusBar().showMessage(f"Ensamblaje guardado: {path}", 4000)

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
            self.statusBar().showMessage("Copia de recuperación guardada", 2000)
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
        detail = f"\nGuardado: {when}" if when else ""
        if orig:
            detail += f"\nProyecto: {orig}"
        ret = QMessageBox.question(
            self, "Recuperar progreso",
            "Se encontró una copia de autoguardado de una sesión anterior que no "
            "se cerró correctamente." + detail +
            "\n\n¿Quieres recuperar ese progreso?",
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
            self.statusBar().showMessage("Progreso recuperado sin guardar", 6000)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo recuperar:\n{exc}")
            self._clear_recovery()

    def closeEvent(self, event):
        if self._dirty:
            ret = QMessageBox.question(
                self, "Salir",
                "Hay cambios sin guardar. ¿Guardar antes de salir?",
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
        nodes: list[tuple] = []
        node_ids: set[str] = set()
        for it in self.scene.selectedItems():
            if isinstance(it, ConnectorItem):
                nodes.append(("conn", it.connector.to_dict()))
                node_ids.add(it.connector.id)
            elif isinstance(it, CableItem):
                nodes.append(("cable", it.cable.to_dict()))
                node_ids.add(it.cable.id)
        if not nodes:
            return False
        # incluye los hilos cuyos dos extremos estén dentro de la selección
        wires = [w.to_dict() for w in self.harness.wires
                 if w.a.node in node_ids and w.b.node in node_ids]
        self._clipboard = {"nodes": nodes, "wires": wires}
        self.statusBar().showMessage(
            f"Copiado: {len(nodes)} elemento(s)", 3000)
        return True

    def cut_selection(self) -> None:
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
            f"Pegado: {len(new_ids)} elemento(s)", 3000)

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
        path, _ = QFileDialog.getSaveFileName(self, "Exportar CSV",
                                              f"{default_name}.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(func(self.harness))
            self.statusBar().showMessage(f"Exportado a {path}", 4000)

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
            self, "Exportar a SVG", suggested_name, "SVG (*.svg)")
        if not path:
            return
        try:
            files = pdfexport.export_svg(
                harnesses, path, self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(self, "Error",
                                 f"No se pudo exportar el SVG:\n{exc}")
            return
        self.statusBar().showMessage(
            f"SVG exportado ({len(files)} hoja/s): {files[0]}", 6000)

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
                QMessageBox.critical(self, "Error",
                                     f"No se pudo leer la plantilla SVG:\n{exc}")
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
            self, "Exportar a PDF", suggested_name, "PDF (*.pdf)")
        if not path:
            return
        try:
            pdfexport.export_pdf(
                harnesses, path, self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"No se pudo exportar el PDF:\n{exc}")
            return
        self.statusBar().showMessage(
            f"PDF exportado ({len(harnesses)} ensamblaje/s): {path}", 6000)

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
            QMessageBox.critical(self, "Error",
                                 f"No se pudo previsualizar:\n{exc}")

    def _reload_scene(self):
        self._make_scene()
        self.scene.default_gauge = self.gauge_combo.currentText()
        self.scene.default_color = self.color_combo.currentText()
        self.view.setScene(self.scene)
        self._apply_page_to_scene()
        self.view.request_fit()
        self.show_properties(None)
        self.refresh_reports()
        # al cambiar de ensamblaje/proyecto se empieza un historial nuevo; durante
        # un deshacer/rehacer NO se resetea (se está restaurando un estado).
        if not self._restoring:
            self._reset_history()
