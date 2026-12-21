"""Widget del modo Instalación (gabinete / tablero).

Reúne el lienzo de la plancha con:

- barra de herramientas: plancha activa, herramientas (seleccionar / hilo),
  rieles, rotar, borrar, valores por defecto del hilo nuevo y encajar;
- panel izquierdo de **pasos** (vista general + paso 1..N, agrupar por
  conexiones, alta/baja/orden, asignar la selección al paso) y de
  **elementos del proyecto** (cables y conectores de los ensamblajes para
  *jalarlos* a la plancha);
- panel derecho de **propiedades** del objeto seleccionado (o de la plancha).

Mantiene su propio historial deshacer/rehacer por plancha (instantáneas).
"""

from __future__ import annotations

import copy

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model import install_ops
from ..model.library import BUILTIN_PANEL_DEVICES
from ..model.history import SnapshotHistory
from ..model.harness import AWG_SIZES
from ..model.install import (
    PadRef,
    Panel,
    PanelCable,
    PanelDevice,
    PanelJumper,
    PanelWire,
    Rail,
    apply_part_to_device,
    cable_from_part,
    device_from_part,
    panel_preset,
    pull_cable,
    sync_cable_ends,
)
from . import icons
from . import theme
from .installscene import InstallScene, InstallView
from .install_props import InstallPropsMixin
from .install_steps import InstallStepsMixin
from .install_widgets import (ITEM_ROLE, StepDelegate, combo_value,
                              fill_color_combo, term_value)


def _awg_num(v) -> float | None:
    """AWG como número para comparar: 1/0 = 0, 2/0 = -1…; None si no
    se entiende."""
    s = str(v or "").strip().upper().replace("AWG", "").strip()
    if not s:
        return None
    if s.endswith("/0"):
        try:
            return 1.0 - float(s[:-2])
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def fits_gauge(term, awg: str) -> bool:
    """¿El terminal admite ese calibre? Sin calibre o sin rango, sí."""
    g = _awg_num(awg)
    a, b = _awg_num(term.awg_from), _awg_num(term.awg_to)
    if g is None or (a is None and b is None):
        return True
    ends = [x for x in (a, b) if x is not None]
    return min(ends) - 1e-6 <= g <= max(ends) + 1e-6


class _TermCombo(QComboBox):
    """Se puede escribir el número de parte, pero la flecha abre el
    selector visual de terminales (con buscador) en vez de la lista."""

    def __init__(self, owner, gauge=None) -> None:
        super().__init__()
        self._owner = owner
        self._gauge = gauge or (lambda: "")

    def showPopup(self) -> None:
        from .backshellpicker import BackshellPickerDialog
        lister = getattr(self._owner, "list_terminals", None)
        parts = sorted(lister() if lister else [],
                       key=lambda t: t.part_number)
        try:
            awg = str(self._gauge() or "").strip()
        except Exception:
            awg = ""
        fit = [t for t in parts if fits_gauge(t, awg)]
        rest = [t for t in parts if not fits_gauge(t, awg)]
        dlg = BackshellPickerDialog(
            fit, term_value(self), self, kind="terminal", others=rest,
            title=self.tr("Choose terminal for {0} AWG").format(awg)
            if awg else "")
        if dlg.exec() != QDialog.Accepted:
            return
        pn = dlg.choice()
        if pn == term_value(self):
            return
        i = self.findData(pn)
        if i >= 0:
            self.setCurrentIndex(i)
        else:
            self.setEditText(pn)
        self.activated.emit(self.currentIndex())

class InstallModeWidget(InstallPropsMixin, InstallStepsMixin, QWidget):
    """Modo Instalación. El proyecto lo fija ``set_project``; las búsquedas
    en librerías se inyectan con ``find_component`` (spec del árbol) y
    ``find_part`` (nickname, part number)."""

    changed = Signal()          # el proyecto cambió (marcar sucio)
    status = Signal(str)        # mensajes para la barra de estado
    edit_part_requested = Signal(str, str)   # (librería, part number)
    drc_requested = Signal()
    system_changed = Signal()   # se agregó algo al esquema del Sistema
    sync_requested = Signal()   # regenerar ensamblajes desde el Sistema

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.panel: Panel | None = None
        self.find_component = None     # callable(spec) -> Part | None
        self.find_part = None          # callable(library, pn) -> Part | None
        # callable(título, pn actual) -> pn elegido ("" = sueltos) o None
        self.pick_connector = None
        self.pick_device_connector = None
        self.find_mates = None       # parejas de un conector
        self.list_terminals = None     # callable() -> [TerminalPart]
        self._clip: dict | None = None  # portapapeles interno de la plancha
        # un historial por plancha (se conserva al cambiar de plancha)
        self._histories: dict[int, SnapshotHistory] = {}
        self._loading = False
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self._commit_snapshot)

        self.scene = InstallScene(Panel())
        # salidas del gabinete (prensaestopas, conectores de panel) que el
        # esquema del sistema le dio a esta plancha, en su borde
        self.scene.exits_provider = self._panel_exits
        self.scene.exit_activated.connect(self.pull_exit)
        self.scene.plug_changed.connect(self.on_plug_changed)
        self.view = InstallView(self.scene)
        self.view.part_dropped.connect(self.on_drop)
        # estado vacío: sin planchas, un botón grande para crear la primera
        self.empty_btn = QPushButton(self.tr("Create panel / enclosure…"),
                                     self.view.viewport())
        self.empty_btn.setMinimumSize(260, 48)
        self.empty_btn.setStyleSheet("font-size: 12pt")
        self.empty_btn.clicked.connect(self.new_panel)
        self.empty_btn.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # la ventana la sube a su fila de barras (ancho completo)
        self.toolbar = self._build_toolbar()
        root.addWidget(self.toolbar)
        root.addWidget(self._build_wire_bar())

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self._build_left())
        split.addWidget(self.view)
        split.addWidget(self._build_props())
        split.setStretchFactor(1, 1)
        split.setSizes([300, 900, 300])
        root.addWidget(split, 1)

        self._connect_scene()

    # ===============================================================
    #  Construcción de la interfaz
    # ===============================================================
    def _build_toolbar(self) -> QToolBar:
        from . import icons
        tb = QToolBar(self.tr("Installation"))
        tb.setObjectName("install_toolbar")
        theme.style_mode_toolbar(tb)
        tb.addWidget(QLabel(" " + self.tr("Panel:") + " "))
        self.panel_combo = QComboBox()
        self.panel_combo.setMinimumWidth(160)
        self.panel_combo.currentIndexChanged.connect(self._on_panel_changed)
        tb.addWidget(self.panel_combo)
        self.act_new_panel = self._act(
            tb, self.tr("New enclosure"), self.new_panel,
            self.tr("Add a new enclosure (with its plate) to the project; it "
                    "also appears in System to connect its cables"),
            icon=icons.enclosure_icon())
        self.act_del_panel = self._act(
            tb, self.tr("Delete panel"), self.delete_panel,
            self.tr("Delete the current panel"), icon=icons.delete_icon())
        tb.addSeparator()
        self.act_select = self._act(tb, self.tr("Select"),
                                    lambda: self.set_tool("select"),
                                    self.tr("Select and move (S)"), "S",
                                    icons.select_icon())
        self.act_wire = self._act(tb, self.tr("Wire"),
                                  lambda: self.set_tool("wire"),
                                  self.tr("Draw a wire from terminal to "
                                          "terminal (W)"), "W",
                                  icons.wire_icon())
        self.act_jumper = self._act(tb, self.tr("Jumper"),
                                    lambda: self.set_tool("jumper"),
                                    self.tr("Plug-in jumper (comb) across "
                                            "neighbouring terminals (J)"), "J",
                                    icons.jumper_icon())
        for a in (self.act_select, self.act_wire, self.act_jumper):
            a.setCheckable(True)
        self.act_select.setChecked(True)
        tb.addSeparator()
        self.act_rail = self._act(tb, self.tr("DIN rail"),
                                  lambda: self.add_rail("din"),
                                  self.tr("Add a 35 mm DIN rail"),
                                  icon=icons.rail_icon())
        self.act_duct = self._act(tb, self.tr("Duct"),
                                  lambda: self.add_rail("duct"),
                                  self.tr("Add a wiring duct"),
                                  icon=icons.duct_icon())
        self.act_add_device = self._act(
            tb, self.tr("Field device"), self.add_field_device,
            self.tr("Add a device inside this enclosure (also in System): "
                    "drag the connector of a cable onto it to plug it"),
            icon=icons.device_icon())
        self.act_rotate = self._act(tb, self.tr("Rotate"),
                                    self.rotate_selected,
                                    self.tr("Rotate selected devices 90° (R)"),
                                    "R", icons.rotate_icon())
        # Supr lo despacha la ventana (acción global de Edición) según el modo
        self.act_delete = self._act(tb, self.tr("Delete"),
                                    self.delete_selected,
                                    self.tr("Delete selection (Del)"),
                                    icon=icons.delete_icon())
        tb.addSeparator()
        self.act_fit = self._act(tb, self.tr("Fit"), lambda: self.view.fit(),
                                 self.tr("Fit the panel in the view"),
                                 icon=icons.fit_icon())
        tb.addWidget(theme.toolbar_spacer())
        self.act_drc = self._act(
            tb, self.tr("DRC"), lambda: self.drc_requested.emit(),
            self.tr("Design Rules Checker: terminals vs wire gauge, "
                    "terminal types, studs, wires per terminal… "
                    "(Ctrl+Shift+D)"), icon=icons.drc_icon())
        return tb

    def tool_actions(self) -> list:
        """Acciones de la barra, para el menú Colocar de la ventana."""
        return [self.act_rail, self.act_duct, None, self.act_select,
                self.act_wire, self.act_jumper, None, self.act_rotate,
                self.act_delete, self.act_fit, None, self.act_new_panel,
                self.act_del_panel, None, self.act_drc]

    def _term_combo(self, gauge=None) -> QComboBox:
        """``gauge``: da el calibre (AWG) del hilo, para ofrecer primero
        los terminales que le calzan."""
        cb = _TermCombo(self, gauge)
        cb.setEditable(True)
        cb.setInsertPolicy(QComboBox.NoInsert)
        self._fill_terms(cb)
        return cb

    def _fill_terms(self, cb: QComboBox) -> None:
        cur = term_value(cb) if cb.count() else ""
        cb.blockSignals(True)
        cb.clear()
        cb.addItem("", "")
        parts = self.list_terminals() if self.list_terminals else []
        for t in sorted(parts, key=lambda t: t.part_number):
            cb.addItem(t.part_number, t.part_number)
            cb.setItemData(cb.count() - 1, t.description, Qt.ToolTipRole)
        self._set_term(cb, cur)
        cb.blockSignals(False)

    @staticmethod
    def _set_term(cb: QComboBox, pn: str) -> None:
        i = cb.findData(pn)
        if i >= 0:
            cb.setCurrentIndex(i)
        else:
            cb.setEditText(pn)

    def refresh_terminals(self) -> None:
        """Recarga los combos de terminales (tras cambiar librerías)."""
        for cb in (self.def_term, self.w_term_a, self.w_term_b, self.c_term):
            self._fill_terms(cb)

    def _build_wire_bar(self) -> QToolBar:
        """Segunda fila: valores de los hilos nuevos."""
        tb = QToolBar()
        tb.addWidget(QLabel(" " + self.tr("New wire:") + " "))
        self.def_color = QComboBox()
        fill_color_combo(self.def_color)
        self.def_color.setToolTip(self.tr("Color of new wires"))
        tb.addWidget(self.def_color)
        self.def_gauge = QComboBox()
        self.def_gauge.addItems(AWG_SIZES)
        self.def_gauge.setCurrentText("14")
        self.def_gauge.setToolTip(self.tr("AWG of new wires"))
        tb.addWidget(self.def_gauge)
        tb.addWidget(QLabel(" " + self.tr("Terminal:") + " "))
        self.def_term = self._term_combo(
            lambda: self.def_gauge.currentText())
        self.def_term.setMinimumWidth(150)
        self.def_term.setToolTip(self.tr("Terminal crimped on both ends of "
                                         "new wires (from the libraries or "
                                         "free text)"))
        tb.addWidget(self.def_term)
        self.auto_route = QCheckBox(self.tr("Auto route"))
        self.auto_route.setChecked(True)
        self.auto_route.setToolTip(self.tr(
            "Wires finished without bends are routed at right angles, "
            "through the duct when there is one. Bends can then be dragged, "
            "added (double click on the wire) or removed (double click on "
            "a bend)"))
        self.auto_route.toggled.connect(
            lambda on: setattr(self.scene, "auto_route", on))
        tb.addWidget(self.auto_route)
        for w in (self.def_color, self.def_gauge):
            w.currentIndexChanged.connect(self._sync_wire_defaults)
        self.def_color.editTextChanged.connect(self._sync_wire_defaults)
        self.def_term.currentIndexChanged.connect(self._sync_wire_defaults)
        self.def_term.editTextChanged.connect(self._sync_wire_defaults)
        hint = QLabel("   " + self.tr("Wire tool: click a terminal, bends on "
                                      "the plate, another terminal to finish "
                                      "· Shift = free angle · Esc cancels"))
        hint.setStyleSheet("color: gray")
        tb.addWidget(hint)
        return tb

    # ----- configuraciones -------------------------------------------
    def _resolve_device(self, dev, pn: str) -> dict:
        """Campos del equipo ``pn`` de la librería para reemplazar a
        ``dev`` en una configuración."""
        from ..model.configs import DEVICE_PART_KEYS, snapshot_fields, all_items
        part = self.find_part("", pn) if self.find_part else None
        if part is None:
            raise ValueError(self.tr("{0} is not in the libraries").format(pn))
        new = device_from_part(part, dev.ref)
        used = {pr.pin for w in all_items(self.panel, "wires")
                for pr in (w.a, w.b) if pr.device == dev.id}
        used |= {pr.pin for c in all_items(self.panel, "cables")
                 for pr in c.ends.values() if pr.device == dev.id}
        missing = sorted(used - set(new.pins))
        if missing:
            raise ValueError(self.tr(
                "{0} has no terminal {1} (wired on {2})").format(
                    pn, ", ".join(missing), dev.ref))
        return snapshot_fields(new, DEVICE_PART_KEYS)

    def _on_config_changed(self) -> None:
        if self.panel is None:
            return
        self.scene.rebuild()
        self.refresh_steps(keep_row=True)
        self._show_props(None)
        self._load_panel()
        self.config_tree.refresh()
        self._schedule_snapshot()
        self.changed.emit()

    def _act(self, tb, text, slot, tip="", shortcut=None,
             icon=None) -> QAction:
        a = QAction(text, self)
        if icon is not None:
            a.setIcon(icon)
        a.setToolTip(tip or text)
        a.triggered.connect(lambda _=False: slot())
        if shortcut is not None:
            a.setShortcut(QKeySequence(shortcut))
            # el atajo solo vale con el modo Instalación visible
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        tb.addAction(a)
        self.addAction(a)
        return a

    def _build_left(self) -> QWidget:
        box = QSplitter(Qt.Vertical)

        steps = QWidget()
        lay = QVBoxLayout(steps)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(QLabel("<b>" + self.tr("Wiring steps") + "</b>"))
        self.step_list = QListWidget()
        self.step_list.setEditTriggers(QAbstractItemView.DoubleClicked
                                       | QAbstractItemView.EditKeyPressed)
        self.step_list.setItemDelegate(StepDelegate(self.step_list))
        self.step_list.currentRowChanged.connect(self._on_step_row)
        self.step_list.itemChanged.connect(self._on_step_renamed)
        self.step_list.itemClicked.connect(self._on_step_clicked)
        lay.addWidget(self.step_list, 1)
        b_auto = QPushButton(self.tr("Group by connections"))
        b_auto.setToolTip(self.tr(
            "Propose one step per group of wires joined by shared terminals "
            "(and internal bridges), plus one step per pulled cable"))
        b_auto.clicked.connect(self.auto_steps)
        lay.addWidget(b_auto)
        row = QHBoxLayout()
        for text, tip, slot in (
                ("+", self.tr("New empty step"), self.add_step),
                ("−", self.tr("Delete step (its wires stay unassigned)"),
                 self.remove_step),
                ("▲", self.tr("Move step up"), lambda: self.move_step(-1)),
                ("▼", self.tr("Move step down"), lambda: self.move_step(+1))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(34)
            b.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        b_assign = QPushButton(self.tr("Assign selection to this step"))
        b_assign.clicked.connect(self.assign_selection)
        lay.addWidget(b_assign)
        self.step_note = QPlainTextEdit()
        self.step_note.setPlaceholderText(
            self.tr("Instructions for this step (printed in the manual)"))
        self.step_note.setMaximumHeight(80)
        self.step_note.textChanged.connect(self._on_step_note)
        lay.addWidget(self.step_note)
        box.addWidget(steps)

        proj = QWidget()
        lay2 = QVBoxLayout(proj)
        lay2.setContentsMargins(4, 4, 4, 4)
        lay2.addWidget(QLabel("<b>" + self.tr("From the diagram") + "</b>"))
        self.src_tree = QTreeWidget()
        self.src_tree.setHeaderHidden(True)
        self.src_tree.itemDoubleClicked.connect(lambda *_: self.pull_selected())
        lay2.addWidget(self.src_tree, 1)
        b_pull = QPushButton(self.tr("Pull into panel"))
        b_pull.setToolTip(self.tr(
            "Cables: brought in with their conductors landed on the devices "
            "linked to their connectors. Connectors: placed as linked "
            "devices."))
        b_pull.clicked.connect(self.pull_selected)
        lay2.addWidget(b_pull)
        box.addWidget(proj)
        box.setSizes([420, 300])
        # pestañas como en un CAD: cableado / configuraciones
        from .configtree import ConfigTree
        self.config_tree = ConfigTree(
            lambda: self.panel,
            lambda: [getattr(o, "id", "")
                     for o in self.scene.selected_objects()],
            self._resolve_device)
        self.config_tree.changed.connect(self._on_config_changed)
        self.config_tree.status.connect(self.status.emit)
        self.config_tree.select_requested.connect(self.scene_select)
        self.changed.connect(self.config_tree.refresh)
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        tabs.addTab(box, self.tr("Wiring"))
        tabs.addTab(self.config_tree, self.tr("Configurations"))
        self.left_tabs = tabs
        return tabs

    def scene_select(self, oid: str) -> None:
        self.scene.select_object(oid)

    # ===============================================================
    #  Proyecto / plancha
    # ===============================================================
    def set_project(self, project) -> None:
        """Fija el proyecto (al abrir/nuevo). Reinicia historiales."""
        self.project = project
        self._histories.clear()
        self.reload_panels(0)

    def refresh_sources(self) -> None:
        """Repuebla la lista de cables/conectores de los ensamblajes."""
        self.src_tree.clear()
        if self.project is None:
            return
        pulled = {(c.assembly, c.source_id)
                  for c in (self.panel.cables if self.panel else [])}
        for h in self.project.assemblies:
            top = QTreeWidgetItem([h.name])
            top.setFlags(Qt.ItemIsEnabled)
            for cab in h.cables:
                mark = "✓ " if (h.name, cab.id) in pulled else ""
                it = QTreeWidgetItem([f"{mark}{cab.ref}  ·  {cab.type_label()}"])
                it.setData(0, ITEM_ROLE, ("cable", h, cab))
                it.setIcon(0, icons.build_icon())
                top.addChild(it)
            for con in h.connectors:
                linked = self.panel and (any(
                    d.link_ref == con.ref or d.ref == con.ref
                    for d in self.panel.devices)
                    or self._crimped_on_cable(con))
                mark = "✓ " if linked else ""
                it = QTreeWidgetItem(
                    [f"{mark}{con.ref}  ·  {con.part_number or con.description}"])
                it.setData(0, ITEM_ROLE, ("conn", h, con))
                top.addChild(it)
            self.src_tree.addTopLevelItem(top)
            top.setExpanded(True)
        # referencias de conectores para el combo de enlace
        refs = sorted({c.ref for h in self.project.assemblies
                       for c in h.connectors})
        cur = self.d_link.currentText()
        self.d_link.blockSignals(True)
        self.d_link.clear()
        self.d_link.addItem("")
        self.d_link.addItems(refs)
        self.d_link.setEditText(cur)
        self.d_link.blockSignals(False)

    def reload_panels(self, index: int) -> None:
        self._loading = True
        self.panel_combo.blockSignals(True)
        self.panel_combo.clear()
        panels = self.project.panels if self.project else []
        for p in panels:
            self.panel_combo.addItem(p.name)
        self.panel_combo.blockSignals(False)
        self._loading = False
        if panels:
            index = max(0, min(index, len(panels) - 1))
            self.panel_combo.setCurrentIndex(index)
            self._show_panel(panels[index])
        else:
            self._show_panel(None)
        self.update_empty_state()

    def _panel_exits(self) -> list:
        from ..model.system import panel_exits
        if self.project is None or self.panel is None:
            return []
        return panel_exits(getattr(self.project, "system", None),
                           self.panel.id)

    def _on_panel_changed(self, index: int) -> None:
        if self._loading or self.project is None:
            return
        if 0 <= index < len(self.project.panels):
            self._show_panel(self.project.panels[index])

    def _fix_face_devices(self) -> None:
        """Conectores puestos en la plancha antes de que se dibujaran de
        frente: toman el tamaño de su cara y sus pines en su lugar."""
        if self.panel is None or self.find_component is None:
            return
        for dev in self.panel.devices:
            fp = dev.footprint
            if fp.width > 0 or list(fp.sockets) != ["J1"] \
                    or set(fp.sockets["J1"]) != set(dev.pins):
                continue
            part = self.find_component(f"connector|{dev.part_number}")
            if part is not None and getattr(part, "kind", "") == "connector":
                _face_footprint(part, dev)

    def _show_panel(self, panel: Panel | None) -> None:
        # confirma el cambio pendiente en la plancha que se deja
        if self._snap_timer.isActive():
            self._snap_timer.stop()
            self._commit_snapshot()
        self.panel = panel
        self.scene.panel = panel if panel is not None else Panel()
        self.scene.current_step = None
        if self.sync_crimped(rebuild=False):
            self.changed.emit()
        self._fix_face_devices()
        self.scene.rebuild()
        if panel is not None:
            self._history().rebase(panel.to_dict())
        self.config_tree.refresh()
        self.refresh_steps()
        self.refresh_sources()
        self._show_props(None)
        self.view.setEnabled(panel is not None)
        QTimer.singleShot(0, self.view.fit)

    def new_panel(self) -> None:
        if self.project is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(self.tr("New enclosure"))
        form = QFormLayout(dlg)
        e_name = QLineEdit(self.tr("Enclosure {0}").format(
            len(self.project.panels) + 1))
        e_encl = QComboBox()
        self._fill_enclosures(e_encl)
        e_encl.setCurrentIndex(max(0, e_encl.findData("nema-24x20")))
        form.addRow(self.tr("Name of the panel / enclosure:"), e_name)
        form.addRow(self.tr("Enclosure"), e_encl)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted or not e_name.text().strip():
            return
        p = Panel(e_name.text().strip())
        pre = panel_preset(e_encl.currentData() or "")
        if pre:
            p.enclosure = pre[0]
            p.width, p.height = pre[2], pre[3]
        self.project.panels.append(p)
        # también en Sistema, para poder conectarle cables
        from ..model.system import adopt_panels
        from .systemmode import enclosure_block_size
        adopt_panels(self.project, enclosure_block_size)
        self.reload_panels(len(self.project.panels) - 1)
        self.changed.emit()

    def delete_panel(self) -> None:
        if self.project is None or self.panel is None:
            return
        if QMessageBox.question(
                self, self.tr("Delete panel"),
                self.tr("Delete panel '{0}' and all its wiring?").format(
                    self.panel.name)) != QMessageBox.Yes:
            return
        i = self.project.panels.index(self.panel)
        self.project.panels.pop(i)
        self.reload_panels(i - 1)
        self.changed.emit()

    def ensure_panel(self) -> Panel | None:
        """Crea una plancha por defecto si el proyecto no tiene ninguna."""
        if self.project is None:
            return None
        if not self.project.panels:
            self.new_panel()          # pide nombre y tamaño de gabinete
        return self.panel if self.project.panels else None

    def update_empty_state(self) -> None:
        empty = self.project is not None and not self.project.panels
        self.empty_btn.setVisible(empty)
        if empty:
            vp = self.view.viewport().rect()
            self.empty_btn.adjustSize()
            self.empty_btn.move(vp.center().x() - self.empty_btn.width() // 2,
                                vp.center().y() - self.empty_btn.height() // 2)
            self.empty_btn.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.update_empty_state()

    def showEvent(self, e):
        super().showEvent(e)
        self.update_empty_state()

    # ===============================================================
    #  Escena
    # ===============================================================
    def _connect_scene(self) -> None:
        self.scene.changed.connect(self._on_scene_changed)
        self.scene.selection_info.connect(self._show_props)
        self.scene.status.connect(self.status.emit)
        self.scene.context_requested.connect(self._context_menu)
        self.scene.landing_changed.connect(self._on_landing_changed)
        if hasattr(self, "auto_route"):
            self.scene.auto_route = self.auto_route.isChecked()
        self._sync_wire_defaults()

    def _on_scene_changed(self) -> None:
        # el gabinete pudo cambiar de tamaño: los cables siguen entrando por
        # su prensaestopas
        self.sync_crimped()
        self._schedule_snapshot()
        self.refresh_steps(keep_row=True)
        self._update_summary()
        self.changed.emit()

    def set_tool(self, tool: str) -> None:
        self.scene.set_tool(tool)
        self.act_select.setChecked(tool == "select")
        self.act_wire.setChecked(tool == "wire")
        self.act_jumper.setChecked(tool == "jumper")
        if tool in ("wire", "jumper"):
            self.view.setDragMode(self.view.DragMode.NoDrag)
        else:
            self.view.setDragMode(self.view.DragMode.RubberBandDrag)

    def _sync_wire_defaults(self, *_):
        self.scene.wire_defaults = {
            "color": combo_value(self.def_color) or "BK",
            "gauge": self.def_gauge.currentText() or "14",
            "terminal": term_value(self.def_term),
        }

    def add_rail(self, kind: str) -> None:
        if self.ensure_panel() is None:
            return
        p = self.panel
        # debajo del último riel (o arriba del todo), siempre dentro de la
        # plancha y con 20 mm de margen a los lados
        below = max((r.y + r.thickness for r in p.rails if not r.vertical),
                    default=40.0)
        y = min(below + 100.0, p.height - 60.0) if p.rails else 120.0
        r = Rail(kind=kind, x=20.0, y=round(y / 5) * 5,
                 length=max(50.0, p.width - 40.0))
        self.scene.add_rail(r)

    def rotate_selected(self) -> None:
        self.scene.rotate_selected()

    def delete_selected(self) -> None:
        from ..model.system import drop_inside_device
        tags = [o.sys_port for o in self.scene.selected_objects()
                if isinstance(o, PanelDevice) and o.sys_port]
        self.scene.delete_selected()
        design = getattr(self.project, "system", None)
        if any([drop_inside_device(design, t) for t in tags]):
            # el equipo de adentro de la caja sale también del Sistema
            self.system_changed.emit()
            self.sync_crimped()

    def _panel_block(self):
        """Caja del esquema que corresponde a esta plancha."""
        from ..model.system import BLOCK_ENCLOSURE, adopt_panels
        design = getattr(self.project, "system", None)
        if design is None or self.panel is None:
            return None

        def find():
            return next((b for b in design.blocks
                         if b.kind == BLOCK_ENCLOSURE
                         and b.panel_id == self.panel.id), None)
        if find() is None:
            adopt_panels(self.project)
        return find()

    def drop_field_device(self, part, pos: QPointF):
        """Equipo de campo de la librería soltado en la plancha: entra en la
        caja del Sistema, en ese lugar, con sus conectores."""
        from ..model.install import enclosure_frame
        from ..model.system import apply_device, new_inside_block
        box = self._panel_block()
        if box is None:
            return None
        blk = new_inside_block(self.project.system, box,
                               name=part.description or part.part_number)
        apply_device(self.project.system, blk, part, self.find_mates)
        x0, y0, x1, y1 = enclosure_frame(self.panel)
        blk.x = box.x + (pos.x() - x0) / (x1 - x0) * box.w - blk.w / 2
        blk.y = box.y + (pos.y() - y0) / (y1 - y0) * box.h - blk.h / 2
        self.sync_crimped()                # justo donde se soltó…
        self.system_changed.emit()         # …y el esquema, en su cuadrícula
        dev = next((d for d in self.panel.devices
                    if d.sys_port.startswith(f"port:{blk.id}:")), None)
        if dev is None:
            self.status.emit(self.tr(
                "{0} has no connectors: add them in the library so it can go "
                "on the plate").format(part.part_number))
            return None
        self.scene.select_object(dev.id)
        self.status.emit(self.tr("{0}: {1}").format(blk.ref,
                                                    part.part_number))
        return dev

    def add_field_device(self):
        """Equipo nuevo adentro de la caja, sin conector definido: lo toma
        del cable que se le enchufe (o se elige con clic derecho)."""
        from ..model.system import (PLACEHOLDER_PN, PORT_CONNECTOR,
                                    new_inside_block, port_tag)
        if self.ensure_panel() is None:
            return None
        box = self._panel_block()
        if box is None:
            return None
        blk = new_inside_block(self.project.system, box,
                               name=self.tr("Device"))
        port = blk.add_port(PORT_CONNECTOR, PLACEHOLDER_PN, "bottom")
        self.system_changed.emit()
        self.sync_crimped()
        dev = next((d for d in self.panel.devices
                    if d.sys_port == port_tag(blk.id, port.id)), None)
        if dev is not None:
            self.scene.select_object(dev.id)
        self.status.emit(self.tr(
            "{0} added inside {1} (also in System): drag the connector of a "
            "cable onto it to plug it, or right click to choose its "
            "connector").format(blk.ref, box.ref))
        return dev

    def _inside_ports(self, dev) -> list:
        """Conectores en el esquema de un equipo de campo de adentro (no un
        componente de la librería con huella propia)."""
        design = getattr(self.project, "system", None)
        if design is None or not dev.sys_port or not dev.face:
            return []
        blk = design.port_by_tag(dev.sys_port)[0]
        return [p for p in blk.ports if p.name in dev.face] if blk else []

    def edit_device_connector(self, dev, port=None) -> None:
        """Elige con el selector visual un conector del equipo de adentro."""
        from ..model.system import suggest_mate
        port = port or next(iter(self._inside_ports(dev)), None)
        if port is None or self.pick_device_connector is None:
            return
        plugged = any(pl == {"device": dev.id, "socket": port.name}
                      for c in self.panel.cables for pl in c.plugs.values())
        pn = self.pick_device_connector(
            self.tr("Connector of {0}").format(dev.ref), port.part_number,
            port.mate if plugged else "")
        if not pn or pn == port.part_number:
            return
        port.part_number = pn
        if not plugged:
            port.mate = suggest_mate(pn, self.find_mates)
        self.system_changed.emit()
        self.sync_crimped()
        self.scene.select_object(dev.id)
        self.status.emit(self.tr("{0}: {1}").format(dev.ref, pn))

    def on_drop(self, spec: str, pos: QPointF) -> None:
        if self.find_component is None or self.ensure_panel() is None:
            return
        part = self.find_component(spec)
        if part is not None and getattr(part, "kind", "") == "cable":
            pc = cable_from_part(self.panel, part, (pos.x(), pos.y()))
            if self.scene.current_step is not None and self.panel.steps:
                pc.step = self.panel.steps[self.scene.current_step].id
            self.scene.add_cable(pc)
            self.status.emit(self.tr(
                "Cable {0} placed: drag the jacket ends, then 'Land by "
                "clicking terminals' in its properties").format(pc.ref))
            return
        if part is not None and getattr(part, "kind", "") == "fielddevice":
            self.drop_field_device(part, pos)
            return
        if part is None or getattr(part, "kind", "") != "connector":
            return
        if self._drop_on_wall(part, pos):
            return
        count = 1
        if QApplication.keyboardModifiers() & Qt.ShiftModifier:
            count, ok = QInputDialog.getInt(
                self, self.tr("Place several"),
                self.tr("How many {0} side by side?").format(part.part_number),
                10, 1, 200)
            if not ok:
                return
        x = pos.x()
        for _ in range(count):
            ref = self.panel.next_device_ref(_ref_prefix(part))
            dev = device_from_part(part, ref)
            if getattr(part, "library", "") != BUILTIN_PANEL_DEVICES \
                    and not dev.footprint.sockets and dev.pins:
                # conector de campo puesto en la plancha (receptáculo de un
                # equipo de adentro): toda su cara es una toma donde se
                # enchufa el conector crimpado de un cable
                dev.footprint.sockets = {"J1": list(dev.pins)}
                _face_footprint(part, dev)
            w, h = dev.size()
            dev.x, dev.y = round(x - w / 2, 2), round(pos.y() - h / 2)
            dev.y = self.scene.rail_snap_y(dev, dev.x, dev.y)
            dev.x = self.scene.neighbor_snap_x(dev, dev.x, dev.y)
            self.scene.add_device(dev)
            x = dev.x + w + w / 2          # el siguiente, pegado a la derecha
        self.refresh_sources()
        if count > 1:
            self.status.emit(self.tr("{0} × {1} placed").format(
                count, part.part_number))

    def pull_exit(self, port_id: str) -> None:
        """Jala a la plancha el cable que el esquema del Sistema hace salir
        por esa salida del gabinete (prensaestopas o conector de panel)."""
        design = getattr(self.project, "system", None)
        if design is None or self.panel is None or not port_id:
            return
        block = next((b for b in design.blocks
                      if b.panel_id == self.panel.id
                      and any(p.id == port_id for p in b.ports)), None)
        if block is None:
            return
        link_ids = {ln.id for ln in design.links_at(block.id, port_id)}
        for i in range(self.src_tree.topLevelItemCount()):
            top = self.src_tree.topLevelItem(i)
            for j in range(top.childCount()):
                it = top.child(j)
                data = it.data(0, ITEM_ROLE)
                if (data and data[0] == "cable"
                        and getattr(data[2], "origin", "") in link_ids):
                    self.src_tree.setCurrentItem(it)
                    self.pull_selected()
                    return
        self.status.emit(self.tr("No assembly cable for this exit yet"))

    def pull_selected(self) -> None:
        it = self.src_tree.currentItem()
        data = it.data(0, ITEM_ROLE) if it else None
        if not data or self.ensure_panel() is None:
            return
        kind, h, obj = data
        center = self.view.mapToScene(self.view.viewport().rect().center())
        if kind == "cable":
            existing = next((c for c in self.panel.cables
                             if c.assembly == h.name and c.source_id == obj.id),
                            None)
            if existing is not None:
                n = sync_cable_ends(self.panel, h, obj, existing)
                self.scene.refresh_object(existing)
                self.scene.select_object(existing.id)
                self.status.emit(self.tr("{0} was already in the panel: {1} "
                                         "ends re-landed").format(obj.ref, n))
                self._on_scene_changed()
                return
            pc = pull_cable(self.panel, h, obj, (center.x(), center.y()))
            port = self._enter_through_port(pc, h)
            if self.scene.current_step is not None and self.panel.steps:
                pc.step = self.panel.steps[self.scene.current_step].id
            self.scene.add_cable(pc)
            if self.sync_crimped(rebuild=False):
                # su conector va enchufado en un equipo de adentro
                self.scene.rebuild()
                self.scene.select_object(pc.id)
            landed = len(pc.ends)
            total = 2 * len(pc.conductor_colors)
            missing = self._unlinked_connectors(h, obj)
            if port is not None:
                msg = self.tr("Cable {0} enters through {1}: select it and "
                              "drag the tip of each conductor onto its "
                              "terminal").format(pc.ref, port)
            elif landed < total and missing:
                msg = self.tr("Cable {0} pulled: {1} of {2} ends landed. Not "
                              "on the panel: {3} — pull those connectors or "
                              "set 'Diagram link' on a device, then press "
                              "'Land ends from the diagram'.").format(
                    pc.ref, landed, total, ", ".join(missing))
            else:
                msg = self.tr("Cable {0} pulled: {1} of {2} conductor ends "
                              "landed").format(pc.ref, landed, total)
            self.status.emit(msg)
        else:
            self._place_linked_connector(h, obj, center)
        self.refresh_sources()

    def _drop_on_wall(self, part, pos: QPointF) -> bool:
        """Un conector de pared (o uno soltado fuera de la plancha, en el
        hueco hasta la pared) es un conector de panel: se agrega como
        salida del gabinete en el modo Sistema, en la pared más cercana y a
        esa altura, y su parte trasera queda en la pared a escala."""
        placed = install_ops.place_wall_port(
            self.project, self.panel, part, pos.x(), pos.y(), self.find_part)
        if placed is None:
            return False
        block, port = placed
        self.scene.rebuild()
        self.changed.emit()
        self.system_changed.emit()
        self.status.emit(self.tr(
            "{0} {1} added to the wall of {2} (also in System)").format(
                port.name, part.part_number, block.ref))
        return True

    def _enter_through_port(self, pc: PanelCable, h):
        """Si el cable viene del modo Sistema y uno de sus extremos entra a
        esta caja, la chaqueta entra por el borde de la plancha del lado de
        su prensaestopas (el extremo interior queda listo para aterrizar)."""
        design = getattr(self.project, "system", None)
        if design is None:
            return None
        from ..model.system import (entry_points, link_side_in_panel,
                                    port_fraction)
        # cable del sistema de este cable del ensamblaje (un arnés puede
        # traer varios)
        cab = h.cable_by_id(pc.source_id)
        ln = design.link(cab.origin) if cab is not None and cab.origin \
            else None
        if ln is None:
            return None
        side = link_side_in_panel(design, ln, self.panel.id)
        if not side:
            return None
        block, port = design.endpoint(ln, side)
        pts = entry_points(self.panel, port,
                           frac=port_fraction(block, port))
        # extremo A del cable = lado "a" del sistema (L del ensamblaje)
        pc.points = pts if side == "a" else list(reversed(pts))
        return f"{port.name} {port.part_number}".strip()

    def _place_linked_connector(self, h, con, center) -> None:
        if self._crimped_on_cable(con):
            self.status.emit(self.tr(
                "{0} is crimped on the cable inside the enclosure: it is "
                "drawn on the end of the cable").format(con.ref))
            return
        if any(d.link_ref == con.ref or d.ref == con.ref
               for d in self.panel.devices):
            self.status.emit(self.tr("{0} is already on the panel").format(
                con.ref))
            return
        part = None
        if self.find_part is not None and con.part_number:
            part = self.find_part(con.library, con.part_number)
        if part is not None:
            dev = device_from_part(part, con.ref)
        else:
            dev = PanelDevice(ref=con.ref, part_number=con.part_number,
                              library=con.library,
                              description=con.description,
                              pins=[str(p.number) for p in con.pins])
        dev.link_ref = con.ref
        w, hh = dev.size()
        dev.x = round(center.x() - w / 2)
        dev.y = round(center.y() - hh / 2)
        dev.y = self.scene.rail_snap_y(dev, dev.x, dev.y)
        self.scene.add_device(dev)
        # los cables ya jalados aterrizan en él según el diagrama
        landed = 0
        for pc in self.panel.cables:
            cab = h.cable_by_id(pc.source_id) if pc.assembly == h.name \
                else None
            if cab is not None:
                landed += sync_cable_ends(self.panel, h, cab, pc)
                self.scene.refresh_object(pc)
        if landed:
            self.status.emit(self.tr(
                "{0} placed: {1} conductor ends landed on it").format(
                    con.ref, landed))
        self._on_scene_changed()

    def _crimped_on_cable(self, con) -> bool:
        """El conector del ensamblaje es el que se crimpa al cable adentro
        de un prensaestopas de esta caja (va en la punta del cable)."""
        from ..model.system import PORT_GLAND, port_tag
        design = getattr(self.project, "system", None)
        if design is None or self.panel is None or not con.origin:
            return False
        return any(port_tag(b.id, p.id) == con.origin
                   and p.kind == PORT_GLAND and (p.mate or "").strip()
                   for b in design.blocks if b.panel_id == self.panel.id
                   for p in b.ports)

    def sync_crimped(self, rebuild: bool = True) -> bool:
        """Ancla a su prensaestopas los cables que entran por él y les pone
        en la punta el conector crimpado que les toca según el Sistema."""
        from ..model.system import sync_crimped
        if self.project is None or self.panel is None:
            return False
        changed = sync_crimped(getattr(self.project, "system", None),
                               self.project.assemblies, self.panel,
                               find_part=self.find_part)
        if changed and rebuild:
            self.scene.rebuild()
            self._schedule_snapshot()
            self._update_summary()
            self.changed.emit()
        return changed

    def on_plug_changed(self, pc) -> None:
        """Se enchufó o desenchufó a mano la punta de un cable: si es el
        conector de adentro de un prensaestopas, el Sistema lo refleja (el
        equipo de adentro de la caja se crea si hace falta)."""
        from ..model.system import inner_from_panel
        if self.project is None or self.panel is None:
            return
        if inner_from_panel(getattr(self.project, "system", None),
                            self.project.assemblies, self.panel, pc,
                            self.find_mates):
            self.system_changed.emit()
            self.sync_crimped()

    def _unlinked_connectors(self, h, cable) -> list[str]:
        """Conectores del diagrama unidos al cable que no están en la plancha."""
        refs: list[str] = []
        for w in h.wires:
            for ep, other in ((w.a, w.b), (w.b, w.a)):
                if ep.kind == "cable" and ep.node == cable.id \
                        and other.kind == "conn":
                    con = h.connector_by_id(other.node)
                    if con and con.ref not in refs:
                        refs.append(con.ref)
        on_panel = {d.link_ref or d.ref for d in self.panel.devices}
        return [r for r in refs if r not in on_panel]

    def _sync_device_from_library(self) -> None:
        d = getattr(self, "_sel", None)
        if not isinstance(d, PanelDevice) or self.find_part is None:
            return
        part = self.find_part(d.library, d.part_number)
        if part is None:
            self.status.emit(self.tr("{0} not found in the loaded libraries")
                             .format(d.part_number))
            return
        apply_part_to_device(part, d)
        self._drop_orphans()
        self.scene.rebuild()
        self.scene.select_object(d.id)
        self._on_scene_changed()

    def sync_all_from_libraries(self) -> int:
        """Re-aplica huellas/pines de librería a todos los equipos de todas
        las planchas (lo llama F5 en la ventana)."""
        if self.project is None or self.find_part is None:
            return 0
        n = 0
        for p in self.project.panels:
            for d in p.devices:
                if d.face:
                    continue           # sale del esquema, no de la librería
                part = self.find_part(d.library, d.part_number)
                if part is not None:
                    apply_part_to_device(part, d)
                    n += 1
        self._drop_orphans()
        self.scene.rebuild()
        if n:
            self._on_scene_changed()      # sucio + punto de deshacer
        return n

    def _drop_orphans(self) -> None:
        """Quita hilos/extremos que apunten a bornes que ya no existen."""
        for p in (self.project.panels if self.project else []):
            def ok(pr: PadRef) -> bool:
                d = p.device(pr.device)
                return d is not None and str(pr.pin) in d.pins
            p.wires = [w for w in p.wires if ok(w.a) and ok(w.b)]
            for c in p.cables:
                c.ends = {k: v for k, v in c.ends.items() if ok(v)}

    def reroute_selected(self) -> None:
        n = self.scene.reroute_selected()
        if n:
            self._on_scene_changed()
            self.status.emit(self.tr("{0} routed automatically").format(n))

    def straighten_selected(self) -> None:
        if self.scene.straighten_selected():
            self._on_scene_changed()

    # ===============================================================
    #  Menú contextual del lienzo
    # ===============================================================
    def _context_menu(self, screen_pos) -> None:
        if self.panel is None:
            return
        objs = self.scene.selected_objects()
        m = QMenu(self)
        gland = self._gland_for_menu(objs, screen_pos)
        if gland is not None:
            block, port = gland
            label = self.tr("Connector inside the enclosure…")
            if port.mate:
                label = self.tr("Connector inside the enclosure: {0}…").format(
                    port.mate)
            m.addAction(label, lambda p=port.id: self.edit_inner_connector(p))
            m.addSeparator()
        devs = [o for o in objs if isinstance(o, PanelDevice)]
        routable = [o for o in objs
                    if isinstance(o, (PanelWire, PanelCable, PanelJumper))]
        if routable:
            sub = m.addMenu(self.tr("Move to step"))
            for i, s in enumerate(self.panel.steps):
                a = sub.addAction(f"{i + 1}. {s.title}" if s.title
                                  else self.tr("Step {0}").format(i + 1))
                a.triggered.connect(
                    lambda _=False, sid=s.id: self._ctx_move(routable, sid))
            if self.panel.steps:
                sub.addSeparator()
            sub.addAction(self.tr("New step"),
                          lambda: self._ctx_move(routable, None))
            sub.addAction(self.tr("No step"),
                          lambda: self._ctx_move(routable, ""))
        if any(isinstance(o, (PanelWire, PanelCable)) for o in objs):
            m.addAction(self.tr("Auto route"), self.reroute_selected)
            m.addAction(self.tr("Straight (no bends)"),
                        self.straighten_selected)
        if devs or any(isinstance(o, Rail) for o in objs):
            m.addAction(self.tr("Rotate 90°") + "\tR", self.rotate_selected)
        ports = self._inside_ports(devs[0]) if len(devs) == 1 else []
        for q in ports:
            txt = self.tr("Choose its connector…")
            if len(ports) > 1:
                txt = self.tr("Choose connector {0}…").format(q.name)
            m.addAction(txt, lambda q=q: self.edit_device_connector(
                devs[0], q))
        if devs and not ports:
            if len(devs) == 1:
                m.addAction(self.tr("Edit component…"),
                            lambda: self.edit_part_requested.emit(
                                devs[0].library, devs[0].part_number))
            m.addAction(self.tr("Update from library"),
                        self._sync_device_from_library)
        if objs:
            m.addSeparator()
            m.addAction(self.tr("Copy") + "\tCtrl+C", self.copy_selection)
            m.addAction(self.tr("Cut") + "\tCtrl+X", self.cut_selection)
        if self._clip:
            m.addAction(self.tr("Paste") + "\tCtrl+V", self.paste)
        if objs:
            m.addSeparator()
            m.addAction(self.tr("Delete") + "\tDel", self.delete_selected)
        if m.isEmpty():
            m.addAction(self.tr("Add DIN rail"), lambda: self.add_rail("din"))
            m.addAction(self.tr("Add duct"), lambda: self.add_rail("duct"))
        m.exec(screen_pos if screen_pos is not None else QCursor.pos())

    def _gland_for_menu(self, objs, screen_pos):
        """Prensaestopas de esta caja al que apunta el menú: el del cable
        seleccionado que entra por él, o la salida bajo el cursor."""
        from ..model.system import PORT_GLAND, link_side_in_panel
        from .installscene import ExitItem
        design = getattr(self.project, "system", None)
        if design is None or self.panel is None:
            return None
        found = None
        cabs = [o for o in objs if isinstance(o, PanelCable)]
        if len(cabs) == 1:
            h = next((a for a in self.project.assemblies
                      if a.name == cabs[0].assembly), None)
            cab = h.cable_by_id(cabs[0].source_id) if h else None
            ln = design.link(cab.origin) if cab is not None and cab.origin \
                else None
            side = link_side_in_panel(design, ln, self.panel.id) if ln \
                else ""
            if side:
                found = design.endpoint(ln, side)
        if found is None and screen_pos is not None:
            pos = self.view.mapToScene(
                self.view.viewport().mapFromGlobal(screen_pos))
            for it in self.scene.items(pos):
                if isinstance(it, ExitItem) and it.hit(pos):
                    pid = it.exit.get("port", "")
                    found = next(((b, p) for b in design.blocks
                                  if b.panel_id == self.panel.id
                                  for p in b.ports if p.id == pid),
                                 None)
                    break
        if found is None or found[1] is None \
                or found[1].kind != PORT_GLAND:
            return None
        return found

    def edit_inner_connector(self, port_id: str) -> None:
        """Elige el conector que se le crimpa al cable adentro de la caja en
        ese prensaestopas (lo mismo que en el modo Sistema), regenera el
        ensamblaje y lo dibuja en la punta del cable; vacío = conductores
        sueltos para aterrizar."""
        design = getattr(self.project, "system", None)
        if design is None or self.panel is None or self.pick_connector is None:
            return
        found = next(((b, p) for b in design.blocks
                      if b.panel_id == self.panel.id
                      for p in b.ports if p.id == port_id), None)
        if found is None:
            return
        _, port = found
        # si ya va enchufado a un equipo de adentro, primero los que encajan
        inside = design.port_by_tag(port.inner)[1] if port.inner else None
        pn = self.pick_connector(
            self.tr("{0}: connector crimped on the cable inside").format(
                port.name), port.mate,
            *([inside.part_number] if inside is not None else []))
        if pn is None or pn == port.mate:
            return
        port.mate = pn
        self.system_changed.emit()
        self.sync_requested.emit()
        self.sync_crimped()
        self.refresh_sources()
        if pn:
            self.status.emit(self.tr(
                "{0}: {1} crimped on the cable inside the enclosure").format(
                    port.name, pn))
        else:
            self.status.emit(self.tr(
                "{0}: loose conductors inside the enclosure").format(
                    port.name))

    def _ctx_move(self, objs, sid) -> None:
        if sid is None:
            sid = self.panel.add_step().id
        n = self._move_to_step(objs, sid)
        self.refresh_steps(keep_row=True)
        self.scene.apply_step()
        self._on_scene_changed()
        self.status.emit(self.tr("{0} items moved").format(n))

    # ===============================================================
    #  Copiar / cortar / pegar (dentro de las planchas)
    # ===============================================================
    def has_selection(self) -> bool:
        return bool(self.scene.selected_objects())

    def copy_selection(self) -> int:
        clip = install_ops.copy_items(self.panel, self.scene.selected_objects())
        if clip is None:
            return 0
        self._clip = clip
        n = install_ops.clip_count(clip)
        self.status.emit(self.tr("{0} items copied").format(n))
        return n

    def cut_selection(self) -> None:
        if self.copy_selection():
            self.scene.delete_selected()

    def paste(self) -> None:
        if not self._clip or self.ensure_panel() is None:
            return
        new_ids = install_ops.paste_items(self.panel, self._clip)
        self.scene.rebuild()
        self.scene.clearSelection()
        for i in new_ids:
            it = self.scene.item_for(i)
            if it is not None:
                it.setSelected(True)
        self._on_scene_changed()
        self.status.emit(self.tr("{0} items pasted").format(len(new_ids)))

    def _reland_cable(self) -> None:
        c = getattr(self, "_sel", None)
        if not isinstance(c, PanelCable) or self.project is None:
            return
        h = next((a for a in self.project.assemblies if a.name == c.assembly),
                 None)
        cab = h.cable_by_id(c.source_id) if h else None
        if cab is None:
            self.status.emit(self.tr("The source cable no longer exists in "
                                     "the diagram"))
            return
        n = sync_cable_ends(self.panel, h, cab, c)
        c.conductor_colors = list(cab.conductor_colors)
        c.shield, c.twist = cab.shield, cab.twist
        self.scene.refresh_object(c)
        self._show_props(c)
        self._on_scene_changed()
        self.status.emit(self.tr("{0} ends landed").format(n))

    # ===============================================================
    #  Deshacer / rehacer (por plancha)
    # ===============================================================
    def _history(self) -> SnapshotHistory:
        return self._histories.setdefault(id(self.panel), SnapshotHistory())

    def _schedule_snapshot(self) -> None:
        self._snap_timer.start(300)

    def _commit_snapshot(self) -> None:
        if self.panel is not None:
            self._history().commit(self.panel.to_dict())

    def _restore(self, state: dict) -> None:
        fresh = Panel.from_dict(copy.deepcopy(state))
        self.panel.__dict__.update(fresh.__dict__)
        self.config_tree.refresh()
        self.scene.rebuild()          # informa la selección restaurada
        self.refresh_steps(keep_row=True)
        self.changed.emit()

    def undo(self) -> bool:
        self._snap_timer.stop()
        if self.panel is None:
            return False
        state = self._history().undo(self.panel.to_dict())
        if state is not None:
            self._restore(state)
        return state is not None

    def redo(self) -> bool:
        self._snap_timer.stop()
        if self.panel is None:
            return False
        state = self._history().redo(self.panel.to_dict())
        if state is not None:
            self._restore(state)
        return state is not None


def _face_footprint(part, dev) -> None:
    """Huella de un conector visto de frente: el ancho y el alto del cuerpo
    según su plano (o, sin medidas, la proporción de su cara), con todos los
    pines al centro, donde se enchufa el cable."""
    fp = dev.footprint
    if fp.width > 0 and fp.height > 0:
        return
    from .connface import face_of, face_rect, pin_points
    spec = face_of(part)
    body = part.body_mm() if hasattr(part, "body_mm") else None
    if body:
        w, h = body[1], body[2]
    else:
        rect = face_rect(spec, 8.0)            # ≈ M12 de 16 mm
        w, h = rect.width(), rect.height()
    fp.width, fp.height = round(w, 1), round(h, 1)
    pts = pin_points(spec, w, h)
    # cada pin en su lugar de la cara: se enchufa el cable entero o se
    # aterriza pin por pin
    fp.pads = {str(p): list(pts[i]) if i < len(pts)
               else [round(w / 2, 2), round(h / 2, 2)]
               for i, p in enumerate(dev.pins)}


def _ref_prefix(part) -> str:
    """Prefijo de referencia según la categoría del componente (estilo IEC):
    borneras X, protecciones Q, fuentes G, relés K; por defecto A."""
    import re
    words = set(re.findall(r"\w+", f"{getattr(part, 'category', '')} "
                                    f"{part.description}".lower()))
    for keys, pre in ((("bornera", "borne", "borna"), "X"),
                      (("breaker", "interruptor", "termico", "térmico",
                        "termomagnetico", "diferencial", "fuse", "fusible"), "Q"),
                      (("fuente", "psu"), "G"),
                      (("relé", "rele", "relay", "contactor"), "K"),
                      (("led", "piloto", "lamp", "lampara"), "H")):
        if words & set(keys):
            return pre
    full = f"{getattr(part, 'category', '')} {part.description}".lower()
    if "terminal block" in full:
        return "X"
    if "power supply" in full:
        return "G"
    return "A"
