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
import os

from PySide6.QtCore import QCoreApplication, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QGroupBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QStackedWidget,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model.harness import AWG_SIZES, WIRE_COLOR_CODES
from ..model.install import (
    panel_presets,
    RAIL_KINDS,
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
from ..model.library import project_dir
from ..model.configs import display_name
from ..model.revisions import current as revision_current
from .revisionsdialog import RevisionsDialog
from . import icons
from . import installdraw as D
from .installscene import InstallScene, InstallView

_ROLE = Qt.UserRole
_TITLE_ROLE = Qt.UserRole + 1     # título del paso sin el prefijo "N. "


class _StepDelegate(QStyledItemDelegate):
    """Edita solo el título del paso (la lista muestra "N. título")."""

    def setEditorData(self, editor, index):
        title = index.data(_TITLE_ROLE)
        if title is not None and hasattr(editor, "setText"):
            editor.setText(title)
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if hasattr(editor, "text"):
            model.setData(index, editor.text().strip(), _TITLE_ROLE)
        super().setModelData(editor, model, index)


def _term_value(cb: QComboBox) -> str:
    """PN elegido en un combo de terminales (o el texto libre escrito)."""
    text = cb.currentText().strip()
    i = cb.findText(text)
    if i >= 0 and cb.itemData(i) is not None:
        return str(cb.itemData(i))
    return text


def _color_swatch_icon(code: str):
    from PySide6.QtGui import QIcon
    from .wirecolor import swatch_pixmap
    return QIcon(swatch_pixmap(code))


def _fill_color_combo(cb: QComboBox) -> None:
    for code in WIRE_COLOR_CODES:
        cb.addItem(_color_swatch_icon(code), code, code)
    cb.setEditable(True)        # admite códigos propios (p.ej. "GN/YE")


def _set_combo(cb: QComboBox, value: str) -> None:
    i = cb.findData(value)
    if i < 0:
        i = cb.findText(value)
    if i >= 0:
        cb.setCurrentIndex(i)
    elif cb.isEditable():
        cb.setEditText(value)


def _combo_value(cb: QComboBox) -> str:
    if cb.isEditable():
        txt = cb.currentText().strip()
        i = cb.findText(txt)
        if i >= 0 and cb.itemData(i):
            return str(cb.itemData(i))
        return txt
    return str(cb.currentData() if cb.currentData() is not None
               else cb.currentText())


def _free_slot(t: float, taken: list, gap: float = 0.09) -> float:
    """Posición libre (0…1) más cercana a ``t`` que quede a ``gap`` de las
    ocupadas."""
    for k in range(0, 23):
        for cand in ((t,) if k == 0 else (t + k * gap / 2, t - k * gap / 2)):
            if 0.04 <= cand <= 0.96 and all(abs(cand - o) >= gap
                                            for o in taken):
                return cand
    return t


class InstallModeWidget(QWidget):
    """Modo Instalación. El proyecto lo fija ``set_project``; las búsquedas
    en librerías se inyectan con ``find_component`` (spec del árbol) y
    ``find_part`` (nickname, part number)."""

    changed = Signal()          # el proyecto cambió (marcar sucio)
    status = Signal(str)        # mensajes para la barra de estado
    edit_part_requested = Signal(str, str)   # (librería, part number)
    drc_requested = Signal()
    system_changed = Signal()   # se agregó algo al esquema del Sistema

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.panel: Panel | None = None
        self.find_component = None     # callable(spec) -> Part | None
        self.find_part = None          # callable(library, pn) -> Part | None
        self.list_terminals = None     # callable() -> [TerminalPart]
        self._clip: dict | None = None  # portapapeles interno de la plancha
        self._undo: dict[int, list] = {}
        self._redo: dict[int, list] = {}
        self._last: dict | None = None
        self._loading = False
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self._commit_snapshot)

        self.scene = InstallScene(Panel())
        # salidas del gabinete (prensaestopas, conectores de panel) que el
        # esquema del sistema le dio a esta plancha, en su borde
        self.scene.exits_provider = self._panel_exits
        self.view = InstallView(self.scene)
        self.view.part_dropped.connect(self._on_drop)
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
        root.addWidget(self._build_toolbar())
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
        tb = QToolBar()
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(22, 22))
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

    def _term_combo(self) -> QComboBox:
        cb = QComboBox()
        cb.setEditable(True)
        cb.setInsertPolicy(QComboBox.NoInsert)
        self._fill_terms(cb)
        return cb

    def _fill_terms(self, cb: QComboBox) -> None:
        cur = _term_value(cb) if cb.count() else ""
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
        _fill_color_combo(self.def_color)
        self.def_color.setToolTip(self.tr("Color of new wires"))
        tb.addWidget(self.def_color)
        self.def_gauge = QComboBox()
        self.def_gauge.addItems(AWG_SIZES)
        self.def_gauge.setCurrentText("14")
        self.def_gauge.setToolTip(self.tr("AWG of new wires"))
        tb.addWidget(self.def_gauge)
        tb.addWidget(QLabel(" " + self.tr("Terminal:") + " "))
        self.def_term = self._term_combo()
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
        from ..model.configs import DEVICE_PART_KEYS, _snap, all_items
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
        return _snap(new, DEVICE_PART_KEYS)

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
        self.step_list.setItemDelegate(_StepDelegate(self.step_list))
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

    def _build_props(self) -> QWidget:
        self.props = _PageStack()

        # --- plancha -------------------------------------------------------
        pg = QWidget()
        f = QFormLayout(pg)
        self.p_name = QLineEdit()
        self.p_w = self._mm_spin(50, 3000)
        self.p_h = self._mm_spin(50, 3000)
        self.p_slack = self._mm_spin(0, 500)
        self.p_color = QLineEdit()
        self.p_color.setPlaceholderText("#b5651d")
        self.p_color_btn = QPushButton()
        self.p_color_btn.setFixedWidth(30)
        self.p_color_btn.setToolTip(self.tr("Choose the plate color"))
        self.p_color_btn.clicked.connect(self._pick_plate_color)
        color_row = QHBoxLayout()
        color_row.addWidget(self.p_color, 1)
        color_row.addWidget(self.p_color_btn)
        img_row = QHBoxLayout()
        self.p_image = QLineEdit()
        self.p_image.setReadOnly(True)
        b_img = QPushButton("…")
        b_img.setFixedWidth(30)
        b_img.clicked.connect(self._pick_panel_image)
        b_noimg = QPushButton("×")
        b_noimg.setFixedWidth(30)
        b_noimg.setToolTip(self.tr("Remove the background image"))
        b_noimg.clicked.connect(self._clear_panel_image)
        img_row.addWidget(self.p_image, 1)
        img_row.addWidget(b_img)
        img_row.addWidget(b_noimg)
        f.addRow(QLabel("<b>" + self.tr("Panel") + "</b>"))
        self.p_encl = QComboBox()
        self._fill_enclosures(self.p_encl)
        self.p_encl.setToolTip(self.tr(
            "Enclosure size: sets the mounting plate to typical dimensions "
            "(approximate; adjust width/height to your supplier's data)"))
        f.addRow(self.tr("Name"), self.p_name)
        f.addRow(self.tr("Enclosure"), self.p_encl)
        f.addRow(self.tr("Width"), self.p_w)
        f.addRow(self.tr("Height"), self.p_h)
        f.addRow(self.tr("Plate color"), color_row)
        f.addRow(self.tr("Background"), img_row)
        f.addRow(self.tr("Wire slack"), self.p_slack)
        self.p_rev = QPushButton()
        self.p_rev.setToolTip(self.tr(
            "Revisions A, B, C… of this panel: the current one goes in the "
            "title block of the installation PDF."))
        self.p_rev.clicked.connect(self.edit_revisions)
        f.addRow(self.tr("Revision"), self.p_rev)
        self.p_summary = QLabel()
        self.p_summary.setWordWrap(True)
        f.addRow(self.p_summary)
        self.p_name.editingFinished.connect(self._apply_panel_props)
        self.p_color.editingFinished.connect(self._apply_panel_props)
        self.p_encl.currentIndexChanged.connect(self._on_enclosure_chosen)
        for s in (self.p_w, self.p_h, self.p_slack):
            s.editingFinished.connect(self._apply_panel_props)
        self.props.addWidget(pg)

        # --- hilo ----------------------------------------------------------
        wg = QWidget()
        f = QFormLayout(wg)
        self.w_label = QLabel()
        self.w_color = QComboBox()
        _fill_color_combo(self.w_color)
        self.w_gauge = QComboBox()
        self.w_gauge.addItems(AWG_SIZES)
        self.w_term_a = self._term_combo()
        self.w_term_b = self._term_combo()
        self.w_term_hint = QLabel()
        self.w_term_hint.setWordWrap(True)
        self.w_signal = QLineEdit()
        self.w_len = self._cm_spin(0, 10000)
        self.w_len.setSpecialValueText(self.tr("Auto"))
        self.w_measured = QLabel()
        self.w_step = QComboBox()
        f.addRow(QLabel("<b>" + self.tr("Wire") + "</b>"))
        f.addRow(self.w_label)
        f.addRow(self.tr("Color"), self.w_color)
        f.addRow("AWG", self.w_gauge)
        f.addRow(self.tr("Terminal A"), self.w_term_a)
        f.addRow(self.tr("Terminal B"), self.w_term_b)
        f.addRow(self.w_term_hint)
        f.addRow(self.tr("Signal"), self.w_signal)
        f.addRow(self.tr("Cut length"), self.w_len)
        f.addRow(self.w_measured)
        f.addRow(self.tr("Step"), self.w_step)
        hint = QLabel(self.tr("Double-click the wire to add a bend; "
                              "double-click a bend to remove it."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")
        f.addRow(hint)
        self.w_color.currentIndexChanged.connect(self._apply_wire_props)
        self.w_color.lineEdit().editingFinished.connect(self._apply_wire_props)
        self.w_gauge.currentIndexChanged.connect(self._apply_wire_props)
        self.w_step.currentIndexChanged.connect(self._apply_wire_props)
        for cb in (self.w_term_a, self.w_term_b):
            cb.activated.connect(self._apply_wire_props)
            cb.lineEdit().editingFinished.connect(self._apply_wire_props)
        self.w_signal.editingFinished.connect(self._apply_wire_props)
        self.w_len.editingFinished.connect(self._apply_wire_props)
        self.props.addWidget(wg)

        # --- equipo --------------------------------------------------------
        dg = QWidget()
        f = QFormLayout(dg)
        self.d_info = QLabel()
        self.d_info.setWordWrap(True)
        self.d_ref = QLineEdit()
        self.d_link = QComboBox()
        self.d_link.setEditable(True)
        self.d_link.setToolTip(self.tr(
            "Diagram connector this device represents: pulled cables land "
            "their conductors on it by pin number"))
        self.d_rot = QComboBox()
        for r in (0, 90, 180, 270):
            self.d_rot.addItem(f"{r}°", r)
        self.d_x = self._mm_spin(-5000, 5000)
        self.d_y = self._mm_spin(-5000, 5000)
        b_sync = QPushButton(self.tr("Update from library"))
        b_sync.clicked.connect(self._sync_device_from_library)
        f.addRow(QLabel("<b>" + self.tr("Device") + "</b>"))
        f.addRow(self.d_info)
        f.addRow(self.tr("Reference"), self.d_ref)
        f.addRow(self.tr("Diagram link"), self.d_link)
        f.addRow(self.tr("Rotation"), self.d_rot)
        f.addRow("X", self.d_x)
        f.addRow("Y", self.d_y)
        f.addRow(b_sync)
        self.d_ref.editingFinished.connect(self._apply_device_props)
        self.d_link.lineEdit().editingFinished.connect(self._apply_device_props)
        self.d_link.activated.connect(lambda *_: self._apply_device_props())
        self.d_rot.currentIndexChanged.connect(self._apply_device_props)
        self.d_x.editingFinished.connect(self._apply_device_props)
        self.d_y.editingFinished.connect(self._apply_device_props)
        self.props.addWidget(dg)

        # --- riel ----------------------------------------------------------
        rg = QWidget()
        f = QFormLayout(rg)
        self.r_kind = QComboBox()
        for k in RAIL_KINDS:
            self.r_kind.addItem({"din": self.tr("DIN rail 35 mm"),
                                 "duct": self.tr("Wiring duct")}.get(k, k), k)
        self.r_len = self._mm_spin(10, 5000)
        self.r_vert = QComboBox()
        self.r_vert.addItem(self.tr("Horizontal"), False)
        self.r_vert.addItem(self.tr("Vertical"), True)
        self.r_height = self._mm_spin(0, 5000)
        self.r_height.setToolTip(self.tr(
            "Mounting height: distance from the reference edge of the plate "
            "to the rail axis. Mounted devices move with the rail."))
        self.r_ref = QComboBox()
        self.r_start = self._mm_spin(-5000, 5000)
        self.r_start.setToolTip(self.tr("Where the rail starts, from the "
                                         "left (or top) edge of the plate"))
        self.r_dim = QCheckBox(self.tr("Show dimension on the plate"))
        f.addRow(QLabel("<b>" + self.tr("Rail") + "</b>"))
        f.addRow(self.tr("Type"), self.r_kind)
        f.addRow(self.tr("Orientation"), self.r_vert)
        f.addRow(self.tr("Length"), self.r_len)
        f.addRow(self.tr("Height (axis)"), self.r_height)
        f.addRow(self.tr("Measured from"), self.r_ref)
        f.addRow(self.tr("Start"), self.r_start)
        f.addRow(self.r_dim)
        self.r_kind.currentIndexChanged.connect(self._apply_rail_props)
        self.r_vert.currentIndexChanged.connect(self._apply_rail_props)
        self.r_ref.currentIndexChanged.connect(self._apply_rail_props)
        self.r_dim.toggled.connect(self._apply_rail_props)
        for s in (self.r_len, self.r_height, self.r_start):
            s.editingFinished.connect(self._apply_rail_props)
        self.props.addWidget(rg)

        # --- cable jalado --------------------------------------------------
        cg = QWidget()
        v = QVBoxLayout(cg)
        self.c_info = QLabel()
        self.c_info.setWordWrap(True)
        v.addWidget(self.c_info)
        cf = QFormLayout()
        self.c_step = QComboBox()
        self.c_len = self._cm_spin(0, 10000)
        self.c_len.setSpecialValueText(self.tr("Auto"))
        self.c_term = self._term_combo()
        self.c_term.setToolTip(self.tr("Terminal of the conductors landed on "
                                       "the panel"))
        cf.addRow(self.tr("Step"), self.c_step)
        cf.addRow(self.tr("Length"), self.c_len)
        cf.addRow(self.tr("Terminal"), self.c_term)
        v.addLayout(cf)
        v.addWidget(QLabel(self.tr("Conductor ends (terminal per side):")))
        self.c_ends = QTableWidget(0, 3)
        self.c_ends.setHorizontalHeaderLabels(
            [self.tr("Color"), self.tr("End A"), self.tr("End B")])
        self.c_ends.verticalHeader().setVisible(False)
        self.c_ends.horizontalHeader().setStretchLastSection(True)
        v.addWidget(self.c_ends, 1)
        click_row = QHBoxLayout()
        self.c_land_side = QComboBox()
        self.c_land_side.addItem(self.tr("End A"), "A")
        self.c_land_side.addItem(self.tr("End B"), "B")
        self.c_land_btn = QPushButton(self.tr("Land by clicking terminals"))
        self.c_land_btn.setCheckable(True)
        self.c_land_btn.setToolTip(self.tr(
            "Click the terminals on the panel in conductor order (from the "
            "row selected in the table); Esc or right click ends"))
        self.c_land_btn.clicked.connect(self._toggle_landing)
        click_row.addWidget(self.c_land_side)
        click_row.addWidget(self.c_land_btn, 1)
        v.addLayout(click_row)
        b_route = QPushButton(self.tr("Auto route conductors"))
        b_route.setToolTip(self.tr("Fan the conductors out of the jacket "
                                   "and route them at right angles (drops "
                                   "the bends edited by hand)"))
        b_route.clicked.connect(self.reroute_selected)
        v.addWidget(b_route)
        # latiguillo: cada extremo enchufado en una toma (RJ45…)
        plug_box = QGroupBox(self.tr("Patch cord: plug each end into"))
        pf = QFormLayout(plug_box)
        self.c_plug = {}
        for side in ("A", "B"):
            cb = QComboBox()
            cb.setToolTip(self.tr(
                "All conductors go pin to pin into the socket (1→1 … 8→8). "
                "You can also drag the jacket end onto the socket."))
            cb.activated.connect(lambda _=0, side=side: self._set_plug(side))
            self.c_plug[side] = cb
            pf.addRow(self.tr("End {0}").format(side), cb)
        v.addWidget(plug_box)
        self.c_reland = QPushButton(self.tr("Land ends from the diagram"))
        self.c_reland.clicked.connect(self._reland_cable)
        v.addWidget(self.c_reland)
        self.c_step.currentIndexChanged.connect(self._apply_cable_props)
        self.c_len.editingFinished.connect(self._apply_cable_props)
        self.c_term.activated.connect(self._apply_cable_props)
        self.c_term.lineEdit().editingFinished.connect(self._apply_cable_props)
        self.props.addWidget(cg)

        # --- puente enchufable ---------------------------------------------
        jg = QWidget()
        f = QFormLayout(jg)
        self.j_info = QLabel()
        self.j_info.setWordWrap(True)
        self.j_pn = QLineEdit()
        self.j_pn.setPlaceholderText(self.tr("e.g. JMP-4P (automatic if empty)"))
        self.j_step = QComboBox()
        f.addRow(QLabel("<b>" + self.tr("Jumper") + "</b>"))
        f.addRow(self.j_info)
        f.addRow(self.tr("Part number"), self.j_pn)
        f.addRow(self.tr("Step"), self.j_step)
        self.j_pn.editingFinished.connect(self._apply_jumper_props)
        self.j_step.currentIndexChanged.connect(self._apply_jumper_props)
        self.props.addWidget(jg)

        # combos con textos largos (gabinetes, terminales) no deben ensanchar
        # el panel: se adaptan al ancho disponible
        for cb in self.props.findChildren(QComboBox):
            cb.setSizeAdjustPolicy(
                QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(6)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(self.props)
        sc.setMinimumWidth(280)
        self.props.currentChanged.connect(
            lambda _i: sc.setMinimumWidth(max(
                280, self.props.minimumSizeHint().width()
                + sc.verticalScrollBar().sizeHint().width() + 4)))
        return sc

    @staticmethod
    def _cm_spin(lo: float, hi: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(0)
        s.setSuffix(" cm")
        s.setSingleStep(1)
        return s

    @staticmethod
    def _mm_spin(lo: float, hi: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setSuffix(" mm")
        s.setSingleStep(5)
        return s

    # ===============================================================
    #  Proyecto / plancha
    # ===============================================================
    def set_project(self, project) -> None:
        """Fija el proyecto (al abrir/nuevo). Reinicia historiales."""
        self.project = project
        self._undo.clear()
        self._redo.clear()
        self._reload_panels(0)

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
                it.setData(0, _ROLE, ("cable", h, cab))
                it.setIcon(0, icons.build_icon())
                top.addChild(it)
            for con in h.connectors:
                linked = self.panel and any(
                    d.link_ref == con.ref or d.ref == con.ref
                    for d in self.panel.devices)
                mark = "✓ " if linked else ""
                it = QTreeWidgetItem(
                    [f"{mark}{con.ref}  ·  {con.part_number or con.description}"])
                it.setData(0, _ROLE, ("conn", h, con))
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

    def _reload_panels(self, index: int) -> None:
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
        self._update_empty_state()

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

    def _show_panel(self, panel: Panel | None) -> None:
        # confirma el cambio pendiente en la plancha que se deja
        if self._snap_timer.isActive():
            self._snap_timer.stop()
            self._commit_snapshot()
        self.panel = panel
        self.scene.panel = panel if panel is not None else Panel()
        self.scene.current_step = None
        self.scene.rebuild()
        self._last = panel.to_dict() if panel else None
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
        self._reload_panels(len(self.project.panels) - 1)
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
        self._reload_panels(i - 1)
        self.changed.emit()

    def ensure_panel(self) -> Panel | None:
        """Crea una plancha por defecto si el proyecto no tiene ninguna."""
        if self.project is None:
            return None
        if not self.project.panels:
            self.new_panel()          # pide nombre y tamaño de gabinete
        return self.panel if self.project.panels else None

    def _update_empty_state(self) -> None:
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
        self._update_empty_state()

    def showEvent(self, e):
        super().showEvent(e)
        self._update_empty_state()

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
            "color": _combo_value(self.def_color) or "BK",
            "gauge": self.def_gauge.currentText() or "14",
            "terminal": _term_value(self.def_term),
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
        self.scene.delete_selected()

    def _on_drop(self, spec: str, pos: QPointF) -> None:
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

    def pull_selected(self) -> None:
        it = self.src_tree.currentItem()
        data = it.data(0, _ROLE) if it else None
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
        from ..model.install import enclosure_frame
        from ..model.system import (BLOCK_ENCLOSURE, PORT_BULKHEAD,
                                    sync_panel_connectors)
        design = getattr(self.project, "system", None)
        block = next((b for b in (design.blocks if design else [])
                      if b.kind == BLOCK_ENCLOSURE
                      and b.panel_id == self.panel.id), None)
        if block is None:
            return False
        fp = getattr(part, "footprint", None) or {}
        wall = (fp.get("mount") if isinstance(fp, dict) else "") == "wall"
        x, y = pos.x(), pos.y()
        on_plate = 0 <= x <= self.panel.width and 0 <= y <= self.panel.height
        if not wall and on_plate:
            return False
        x0, y0, x1, y1 = enclosure_frame(self.panel)
        dist = {"left": abs(x - x0), "right": abs(x1 - x),
                "top": abs(y - y0), "bottom": abs(y1 - y)}
        side = min(dist, key=dist.get)
        if side in ("top", "bottom"):
            frac = (x - x0) / (x1 - x0)
        else:
            frac = (y - y0) / (y1 - y0)
        # las demás salidas de ese lado quedan fijas donde están y la nueva
        # se corre al hueco libre más cercano (no se tapan)
        from ..model.system import port_fraction
        taken = []
        for p in block.ports:
            if p.side == side:
                p.pos = round(port_fraction(block, p), 3)
                taken.append(p.pos)
        frac = _free_slot(max(0.04, min(0.96, frac)), taken)
        port = block.add_port(PORT_BULKHEAD, part.part_number, side)
        port.pos = round(frac, 3)
        mates = list(getattr(part, "mating", []) or [])
        port.mate = mates[0] if mates else ""
        sync_panel_connectors(self.project, self.find_part)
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
        dev.x, dev.y = round(center.x() - w / 2), round(center.y() - hh / 2)
        dev.y = self.scene.rail_snap_y(dev, dev.x, dev.y)
        self.scene.add_device(dev)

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

    # ===============================================================
    #  Pasos
    # ===============================================================
    def refresh_steps(self, keep_row: bool = False) -> None:
        row = self.step_list.currentRow() if keep_row else 0
        self.step_list.blockSignals(True)
        self.step_list.clear()
        overview = QListWidgetItem(self.tr("Overview (all steps)"))
        overview.setData(_ROLE, None)
        self.step_list.addItem(overview)
        if self.panel is not None:
            for i, s in enumerate(self.panel.steps):
                ws, cs = self.panel.items_in_step(s.id)
                it = QListWidgetItem(s.title or self.tr("Step {0}").format(i + 1))
                it.setData(_ROLE, s.id)
                it.setFlags(it.flags() | Qt.ItemIsEditable)
                it.setToolTip(self.tr("Step {0} of {1} · {2} wires · {3} cables")
                              .format(i + 1, len(self.panel.steps),
                                      len(ws), len(cs)))
                it.setText(f"{i + 1}. {s.title}" if s.title
                           else self.tr("Step {0}").format(i + 1))
                it.setData(_TITLE_ROLE, s.title)
                self.step_list.addItem(it)
            uw, uc = self.panel.unassigned()
            uj = self.panel.unassigned_jumpers()
            if uw or uc or uj:
                un = QListWidgetItem(self.tr("⚠ {0} without step").format(
                    len(uw) + len(uc) + len(uj)))
                un.setToolTip(self.tr("Click to select them on the panel"))
                un.setData(_ROLE, "__unassigned__")
                un.setFlags(Qt.ItemIsEnabled)
                un.setForeground(QColor("#e65100"))
                self.step_list.addItem(un)
        row = max(0, min(row, self.step_list.count() - 1))
        self.step_list.setCurrentRow(row)
        self.step_list.blockSignals(False)
        self._on_step_row(row)
        self._refresh_step_combos()

    def _current_step_id(self) -> str:
        it = self.step_list.currentItem()
        sid = it.data(_ROLE) if it is not None else None
        return sid if sid and sid != "__unassigned__" else ""

    def _on_step_clicked(self, it: QListWidgetItem) -> None:
        if it.data(_ROLE) != "__unassigned__" or self.panel is None:
            return
        # vista general + selección de todo lo que no tiene paso
        self.step_list.setCurrentRow(0)
        uw, uc = self.panel.unassigned()
        ids = {x.id for x in (*uw, *uc, *self.panel.unassigned_jumpers())}
        self.scene.clearSelection()
        for i in ids:
            item = self.scene.item_for(i)
            if item is not None:
                item.setSelected(True)
        self.status.emit(self.tr("{0} items without step selected: choose a "
                                 "step and use 'Assign selection', or "
                                 "right-click ▸ Move to step").format(len(ids)))

    def _on_step_row(self, row: int) -> None:
        sid = self._current_step_id()
        idx = self.panel.step_index(sid) if (self.panel and sid) else -1
        self.scene.set_step(idx if idx >= 0 else None)
        self.scene.default_step = sid
        self.step_note.blockSignals(True)
        step = self.panel.step(sid) if (self.panel and sid) else None
        self.step_note.setPlainText(step.note if step else "")
        self.step_note.setEnabled(step is not None)
        self.step_note.blockSignals(False)

    def _on_step_renamed(self, it: QListWidgetItem) -> None:
        sid = it.data(_ROLE)
        if sid == "__unassigned__":
            return
        step = self.panel.step(sid) if (self.panel and sid) else None
        if step is None:
            return
        # el delegado guarda el título limpio; si no (edición por código) se
        # quita SOLO el prefijo "N. " que pone la lista
        prefix = f"{self.panel.step_index(sid) + 1}. "
        title = it.data(_TITLE_ROLE)
        text = it.text().strip()
        if title is None or text.removeprefix(prefix) != title:
            title = text.removeprefix(prefix)
        step.title = title.strip()
        self._on_scene_changed()

    def _on_step_note(self) -> None:
        sid = self._current_step_id()
        step = self.panel.step(sid) if (self.panel and sid) else None
        if step is not None:
            step.note = self.step_note.toPlainText()
            self._schedule_snapshot()
            self.changed.emit()

    def auto_steps(self) -> None:
        if self.panel is None:
            return
        if self.panel.steps and QMessageBox.question(
                self, self.tr("Group by connections"),
                self.tr("Regroup all wires and cables into steps by their "
                        "connections? Titles and notes stay with the step "
                        "that keeps most of their wires.")
        ) != QMessageBox.Yes:
            return
        self.panel.auto_steps()
        self.scene.apply_step()
        self.refresh_steps()
        self.step_list.setCurrentRow(1 if self.panel.steps else 0)
        self._on_scene_changed()
        self.status.emit(self.tr("{0} steps proposed").format(
            len(self.panel.steps)))

    def add_step(self) -> None:
        if self.ensure_panel() is None:
            return
        self.panel.add_step(self.tr("Step {0}").format(len(self.panel.steps) + 1))
        self.refresh_steps()
        self.step_list.setCurrentRow(len(self.panel.steps))
        self._on_scene_changed()

    def remove_step(self) -> None:
        sid = self._current_step_id()
        if not sid:
            return
        self.panel.remove_step(sid)
        self.scene.apply_step()
        self._on_scene_changed()

    def move_step(self, delta: int) -> None:
        sid = self._current_step_id()
        if not sid:
            return
        self.panel.move_step(sid, delta)
        self.refresh_steps()
        self.step_list.setCurrentRow(self.panel.step_index(sid) + 1)
        self.scene.apply_step()
        self._on_scene_changed()

    def assign_selection(self) -> None:
        sid = self._current_step_id()
        if not sid:
            self.status.emit(self.tr("Select a step first"))
            return
        n = self._move_to_step(self.scene.selected_objects(), sid)
        self.scene.apply_step()
        self._on_scene_changed()
        self.status.emit(self.tr("{0} items assigned to the step").format(n))

    def _move_to_step(self, objs, sid: str) -> int:
        n = 0
        for obj in objs:
            if isinstance(obj, (PanelWire, PanelCable, PanelJumper)):
                obj.step = sid
                n += 1
        return n

    def _refresh_step_combos(self) -> None:
        for cb in (self.w_step, self.c_step, self.j_step):
            cur = cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(self.tr("(none)"), "")
            for i, s in enumerate(self.panel.steps if self.panel else []):
                cb.addItem(f"{i + 1}. {s.title}", s.id)
            j = cb.findData(cur)
            cb.setCurrentIndex(max(0, j))
            cb.blockSignals(False)

    # ===============================================================
    #  Propiedades
    # ===============================================================
    def _show_props(self, obj) -> None:
        self._loading = True
        try:
            if isinstance(obj, PanelWire):
                self._load_wire(obj)
                self.props.setCurrentIndex(1)
            elif isinstance(obj, PanelDevice):
                self._load_device(obj)
                self.props.setCurrentIndex(2)
            elif isinstance(obj, Rail):
                self._load_rail(obj)
                self.props.setCurrentIndex(3)
            elif isinstance(obj, PanelCable):
                self._load_cable(obj)
                self.props.setCurrentIndex(4)
            elif isinstance(obj, PanelJumper):
                self._load_jumper(obj)
                self.props.setCurrentIndex(5)
            else:
                self._load_panel()
                self.props.setCurrentIndex(0)
        finally:
            self._loading = False
        self._sel = obj

    def _load_panel(self) -> None:
        p = self.panel
        for wdg in (self.p_name, self.p_encl, self.p_w, self.p_h,
                    self.p_slack, self.p_color):
            wdg.setEnabled(p is not None)
        if p is None:
            return
        self.p_name.setText(p.name)
        self.p_encl.blockSignals(True)
        self._show_revision(p)
        # los gabinetes de librerías nuevas también tienen que estar
        self.p_encl.blockSignals(True)
        self.p_encl.clear()
        self._fill_enclosures(self.p_encl)
        self.p_encl.setCurrentIndex(max(0, self.p_encl.findData(p.enclosure)))
        self.p_encl.blockSignals(False)
        self.p_w.setValue(p.width)
        self.p_h.setValue(p.height)
        self.p_slack.setValue(p.slack_mm)
        self.p_color.setText(p.color)
        self.p_color_btn.setStyleSheet(f"background: {p.color}")
        self.p_image.setText(p.image)
        self._update_summary()

    def _update_summary(self) -> None:
        p = self.panel
        if p is None:
            self.p_summary.setText(self.tr("No panel. Create one with "
                                           "'New enclosure'."))
            return
        total = sum(p.wire_length(w) for w in p.wires)
        self.p_summary.setText(self.tr(
            "{0} devices · {1} wires ({2:.1f} m) · {3} cables · {4} steps")
            .format(len(p.devices), len(p.wires), total / 1000,
                    len(p.cables), len(p.steps)))

    def _apply_panel_props(self) -> None:
        p = self.panel
        if self._loading or p is None:
            return
        p.name = self.p_name.text().strip() or p.name
        if (p.width, p.height) != (self.p_w.value(), self.p_h.value()):
            pre = panel_preset(p.enclosure)
            if pre and (pre[2], pre[3]) != (self.p_w.value(), self.p_h.value()):
                p.enclosure = ""          # medidas a mano: ya no es el estándar
            p.width, p.height = self.p_w.value(), self.p_h.value()
        p.slack_mm = self.p_slack.value()
        col = self.p_color.text().strip()
        if QColor(col).isValid():
            p.color = col
        i = self.panel_combo.currentIndex()
        self.panel_combo.setItemText(i, p.name)
        self.scene.rebuild()
        self._on_scene_changed()

    def _pick_plate_color(self) -> None:
        if self.panel is None:
            return
        c = QColorDialog.getColor(QColor(self.panel.color), self,
                                  self.tr("Plate color"))
        if c.isValid():
            self.p_color.setText(c.name())
            self._apply_panel_props()
            self.p_color_btn.setStyleSheet(f"background: {c.name()}")

    def _fill_enclosures(self, combo: QComboBox) -> None:
        combo.addItem(self.tr("Custom size"), "")
        for key, label, w, h in panel_presets():
            plate = self.tr("plate {0}×{1} mm").format(f"{w:g}", f"{h:g}")
            label = QCoreApplication.translate("presets", label)
            combo.addItem(f"{label}  —  {plate}", key)

    def _on_enclosure_chosen(self, *_) -> None:
        p = self.panel
        if self._loading or p is None:
            return
        key = self.p_encl.currentData() or ""
        p.enclosure = key
        pre = panel_preset(key)
        if pre:
            p.width, p.height = pre[2], pre[3]
            self._loading = True
            self.p_w.setValue(p.width)
            self.p_h.setValue(p.height)
            self._loading = False
        self.scene.rebuild()
        self._on_scene_changed()
        self.view.fit()

    def _show_revision(self, p) -> None:
        rev = revision_current(p)
        self.p_rev.setText(self.tr("Rev. {0} — edit…").format(rev) if rev
                           else self.tr("No revisions — add…"))

    def edit_revisions(self) -> None:
        p = self.panel
        if p is None:
            return
        author = getattr(self.project, "author", "") if self.project else ""
        if RevisionsDialog(p, display_name(p), author, self).exec():
            self._show_revision(p)
            self.changed.emit()

    def _pick_panel_image(self) -> None:
        if self.panel is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Panel background image"), "",
            self.tr("Images (*.png *.jpg *.jpeg *.bmp *.svg)"))
        if not path:
            return              # cancelar no borra la imagen actual
        # dentro de la carpeta del proyecto se guarda relativa (portátil)
        proj = project_dir()
        if proj:
            rel = os.path.relpath(path, proj)
            if not rel.startswith(".."):
                path = rel
        self.panel.image = path
        self.p_image.setText(self.panel.image)
        self.scene.rebuild()
        self._on_scene_changed()

    def _clear_panel_image(self) -> None:
        if self.panel is None or not self.panel.image:
            return
        self.panel.image = ""
        self.p_image.setText("")
        self.scene.rebuild()
        self._on_scene_changed()

    def _load_wire(self, w: PanelWire) -> None:
        p = self.panel
        self.w_label.setText(f"<b>{p.pad_label(w.a)}</b> → "
                             f"<b>{p.pad_label(w.b)}</b>")
        _set_combo(self.w_color, w.color)
        self.w_gauge.setCurrentText(w.gauge)
        self._set_term(self.w_term_a, w.terminal_a)
        self._set_term(self.w_term_b, w.terminal_b)
        self.w_term_hint.setText(self._term_hint(w))
        self.w_signal.setText(w.signal)
        self.w_len.setValue(w.length_mm / 10.0)
        self.w_measured.setText(self.tr("Measured {0} + slack → {1}").format(
            D.fmt_length(p.measured_length(w)), D.fmt_length(p.wire_length(w))))
        self._refresh_step_combos()
        self.w_step.setCurrentIndex(max(0, self.w_step.findData(w.step)))

    def _apply_wire_props(self, *_) -> None:
        w = getattr(self, "_sel", None)
        if self._loading or not isinstance(w, PanelWire):
            return
        w.color = _combo_value(self.w_color) or w.color
        w.gauge = self.w_gauge.currentText()
        w.terminal_a = _term_value(self.w_term_a)
        w.terminal_b = _term_value(self.w_term_b)
        w.signal = self.w_signal.text().strip()
        w.length_mm = self.w_len.value() * 10.0
        w.step = self.w_step.currentData() or ""
        self.scene.refresh_object(w)
        self._loading = True
        self._load_wire(w)
        self._loading = False
        self._on_scene_changed()

    def _term_hint(self, w: PanelWire) -> str:
        """Resumen de los terminales del hilo con aviso si no cuadran con el
        calibre (el detalle completo está en el DRC)."""
        from ..model.terminals import awg_in_range, fmt_awg_range
        lines = []
        for side, pn in (("A", w.terminal_a), ("B", w.terminal_b)):
            t = D.terminal_spec(pn)
            if t is None:
                continue
            rng = fmt_awg_range(t.awg_from, t.awg_to)
            txt = f"{side}: {t.description or pn}"
            if awg_in_range(w.gauge, t.range) is False:
                lines.append("<span style='color:#c62828'>⚠ " + self.tr(
                    "{0} is for {1} AWG, the wire is {2} AWG").format(
                    pn, rng, w.gauge) + "</span>")
            else:
                lines.append(f"<span style='color:gray'>{txt}</span>")
        return "<br>".join(lines)

    def _load_device(self, d: PanelDevice) -> None:
        self.d_info.setText(f"<b>{d.part_number or '—'}</b><br>"
                            f"{d.description}<br>"
                            + self.tr("{0} terminals · {1} × {2} mm").format(
                                len(d.pins), *[f"{v:g}" for v in d.size()]))
        self.d_ref.setText(d.ref)
        self.d_link.setEditText(d.link_ref)
        self.d_rot.setCurrentIndex(max(0, self.d_rot.findData(d.rotation)))
        self.d_x.setValue(d.x)
        self.d_y.setValue(d.y)

    def _apply_device_props(self, *_) -> None:
        d = getattr(self, "_sel", None)
        if self._loading or not isinstance(d, PanelDevice):
            return
        d.ref = self.d_ref.text().strip() or d.ref
        d.link_ref = self.d_link.currentText().strip()
        d.rotation = int(self.d_rot.currentData() or 0)
        d.x, d.y = self.d_x.value(), self.d_y.value()
        self.scene.refresh_object(d)
        self._on_scene_changed()
        self.refresh_sources()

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

    def _fill_rail_refs(self, vertical: bool) -> None:
        self.r_ref.blockSignals(True)
        self.r_ref.clear()
        if vertical:
            self.r_ref.addItem(self.tr("left edge"), "top")
            self.r_ref.addItem(self.tr("right edge"), "bottom")
        else:
            self.r_ref.addItem(self.tr("top edge"), "top")
            self.r_ref.addItem(self.tr("bottom edge"), "bottom")
        self.r_ref.blockSignals(False)

    def _load_rail(self, r: Rail) -> None:
        self.r_kind.setCurrentIndex(max(0, self.r_kind.findData(r.kind)))
        self.r_len.setValue(r.length)
        self.r_vert.setCurrentIndex(1 if r.vertical else 0)
        self._fill_rail_refs(r.vertical)
        self.r_ref.setCurrentIndex(max(0, self.r_ref.findData(r.dim_ref)))
        self.r_height.setValue(r.height(self.panel))
        self.r_start.setValue(r.y if r.vertical else r.x)
        self.r_dim.setChecked(r.show_dim)

    def _apply_rail_props(self, *_) -> None:
        r = getattr(self, "_sel", None)
        if self._loading or not isinstance(r, Rail):
            return
        p = self.panel
        mounted = r.mounted(p.devices)
        old_x, old_y = r.x, r.y
        r.kind = self.r_kind.currentData()
        r.length = self.r_len.value()
        vertical = bool(self.r_vert.currentData())
        new_ref = self.r_ref.currentData() or "top"
        r.show_dim = self.r_dim.isChecked()
        if vertical != r.vertical:
            # al girar el riel la referencia cambia de sentido: se recarga
            r.vertical = vertical
            mounted = []
        elif new_ref != r.dim_ref:
            # cambiar la referencia no mueve el riel: solo cambia la cota
            r.dim_ref = new_ref
        else:
            if r.vertical:
                r.y = self.r_start.value()
            else:
                r.x = self.r_start.value()
            r.set_height(self.r_height.value(), p)
        self.scene.carry_devices(mounted, r.x - old_x, r.y - old_y)
        self.scene.refresh_object(r)
        self._loading = True
        self._load_rail(r)
        self._loading = False
        self._on_scene_changed()

    def _pad_choices(self) -> list[tuple[str, PadRef | None]]:
        out: list[tuple[str, PadRef | None]] = [("—", None)]
        for d in self.panel.devices:
            for pin in d.pins:
                out.append((f"{d.ref}:{pin}", PadRef(d.id, pin)))
        return out

    def _load_cable(self, c: PanelCable) -> None:
        p = self.panel
        if c.assembly:
            origin = self.tr("From assembly '{0}' · {1}").format(
                c.assembly, D.fmt_length(p.cable_length(c)))
        else:
            origin = self.tr("From library ({0}) · {1}").format(
                c.part_number or "—", D.fmt_length(p.cable_length(c)))
        self.c_info.setText(f"<b>{c.ref}</b> · {c.cable_type}<br>" + origin)
        self.c_reland.setEnabled(bool(c.assembly))
        self.c_land_btn.setChecked(self.scene.is_landing())
        self._refresh_step_combos()
        self.c_step.setCurrentIndex(max(0, self.c_step.findData(c.step)))
        self.c_len.setValue(c.length_mm / 10.0)
        self._set_term(self.c_term, c.terminal)
        choices = self._pad_choices()
        self.c_ends.setRowCount(0)          # suelta los combos anteriores
        self.c_ends.setRowCount(len(c.conductor_colors))
        for i, code in enumerate(c.conductor_colors):
            it = QTableWidgetItem(_color_swatch_icon(code), code)
            it.setFlags(Qt.ItemIsEnabled)
            self.c_ends.setItem(i, 0, it)
            for col, side in ((1, "A"), (2, "B")):
                cb = QComboBox()
                for label, pr in choices:
                    cb.addItem(label, pr)
                cur = c.end(i, side)
                if cur is not None:
                    j = cb.findText(p.pad_label(cur))
                    cb.setCurrentIndex(max(0, j))
                cb.currentIndexChanged.connect(
                    lambda _=0, i=i, side=side, cb=cb:
                    self._set_cable_end(i, side, cb.currentData()))
                self.c_ends.setCellWidget(i, col, cb)
        self.c_ends.resizeColumnToContents(0)
        free = p.free_sockets(exclude=c)
        for side, cb in self.c_plug.items():
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(self.tr("(not plugged)"), None)
            cur = c.plugs.get(side)
            if cur:
                d = p.device(cur.get("device", ""))
                if d is not None:
                    cb.addItem(f"{d.ref} · {cur.get('socket', '')}",
                               (d.id, cur.get("socket", "")))
                    cb.setCurrentIndex(1)
            other = c.plugs.get("B" if side == "A" else "A") or {}
            for d, name in free:
                if (d.id, name) == (other.get("device"), other.get("socket")):
                    continue
                cb.addItem(f"{d.ref} · {name}", (d.id, name))
            cb.setEnabled(cb.count() > 1)
            cb.blockSignals(False)

    def _set_plug(self, side: str) -> None:
        c = getattr(self, "_sel", None)
        if not isinstance(c, PanelCable):
            return
        data = self.c_plug[side].currentData()
        if data is None:
            self.panel.unplug_cable(c, side)
            self.status.emit(self.tr("{0} end {1} unplugged").format(
                c.ref, side))
        else:
            dev = self.panel.device(data[0])
            if dev is None:
                return
            n = self.panel.plug_cable(c, side, dev, data[1])
            self.status.emit(self.tr(
                "{0} end {1} plugged into {2} {3}: {4} conductors pin to "
                "pin").format(c.ref, side, dev.ref, data[1], n))
        self.scene.refresh_object(c)
        self._show_props(c)
        self._on_scene_changed()

    def _toggle_landing(self, on: bool) -> None:
        c = getattr(self, "_sel", None)
        if not on or not isinstance(c, PanelCable):
            self.scene.stop_landing()
            self.c_land_btn.setChecked(False)
            return
        side = self.c_land_side.currentData() or "A"
        row = self.c_ends.currentRow()
        if row < 0:
            # primer conductor libre de ese lado
            row = next((i for i in range(len(c.conductor_colors))
                        if c.end(i, side) is None), 0)
        self.set_tool("select")
        self.scene.start_landing(c, side, row)
        self.view.setFocus()

    def _on_landing_changed(self, on: bool) -> None:
        self.c_land_btn.setChecked(on)
        if not on:
            self.c_ends.clearSelection()

    def reroute_selected(self) -> None:
        n = self.scene.reroute_selected()
        if n:
            self._on_scene_changed()
            self.status.emit(self.tr("{0} routed automatically").format(n))

    def straighten_selected(self) -> None:
        if self.scene.straighten_selected():
            self._on_scene_changed()

    def _set_cable_end(self, idx: int, side: str, pr) -> None:
        c = getattr(self, "_sel", None)
        if self._loading or not isinstance(c, PanelCable):
            return
        key = f"{idx}:{side}"
        if pr is None:
            c.ends.pop(key, None)
        else:
            c.ends[key] = PadRef(pr.device, pr.pin)
        # elegido a mano: ya no lo gobierna el diagrama al re-aterrizar
        c.auto_ends = [k for k in c.auto_ends if k != key]
        self.scene.refresh_object(c)
        self._on_scene_changed()

    def _apply_cable_props(self, *_) -> None:
        c = getattr(self, "_sel", None)
        if self._loading or not isinstance(c, PanelCable):
            return
        c.step = self.c_step.currentData() or ""
        c.length_mm = self.c_len.value() * 10.0
        c.terminal = _term_value(self.c_term)
        self.scene.refresh_object(c)
        self._on_scene_changed()

    def _load_jumper(self, j: PanelJumper) -> None:
        p = self.panel
        labels = [p.pad_label(pr) for pr in j.pads]
        self.j_info.setText(self.tr("{0} poles: {1}").format(
            j.poles, ", ".join(labels)))
        self.j_pn.setText(j.part_number)
        self._refresh_step_combos()
        self.j_step.setCurrentIndex(max(0, self.j_step.findData(j.step)))

    def _apply_jumper_props(self, *_) -> None:
        j = getattr(self, "_sel", None)
        if self._loading or not isinstance(j, PanelJumper):
            return
        j.part_number = self.j_pn.text().strip()
        j.step = self.j_step.currentData() or ""
        self.scene.refresh_object(j)
        self._on_scene_changed()

    # ===============================================================
    #  Menú contextual del lienzo
    # ===============================================================
    def _context_menu(self, screen_pos) -> None:
        if self.panel is None:
            return
        objs = self.scene.selected_objects()
        m = QMenu(self)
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
        if devs:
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
        objs = self.scene.selected_objects()
        devs = [o for o in objs if isinstance(o, PanelDevice)]
        ids = {d.id for d in devs}
        # hilos/puentes cuyos dos extremos están en equipos copiados
        wires = [w for w in self.panel.wires
                 if w.a.device in ids and w.b.device in ids]
        jumpers = [j for j in self.panel.jumpers
                   if all(pr.device in ids for pr in j.pads)]
        rails = [o for o in objs if isinstance(o, Rail)]
        if not (devs or rails):
            return 0
        self._clip = {"devices": [d.to_dict() for d in devs],
                      "wires": [w.to_dict() for w in wires],
                      "jumpers": [j.to_dict() for j in jumpers],
                      "rails": [r.to_dict() for r in rails]}
        n = len(devs) + len(rails)
        self.status.emit(self.tr("{0} items copied").format(n))
        return n

    def cut_selection(self) -> None:
        if self.copy_selection():
            self.scene.delete_selected()

    def paste(self) -> None:
        if not self._clip or self.ensure_panel() is None:
            return
        import uuid
        p = self.panel
        off = 20.0
        idmap: dict = {}
        new_ids: list[str] = []
        for dd in self._clip["devices"]:
            d = PanelDevice.from_dict(copy.deepcopy(dd))
            old = d.id
            d.id = uuid.uuid4().hex[:12]
            idmap[old] = d.id
            d.x += off
            d.y += off
            d.ref = p.next_device_ref(_ref_prefix_text(d.ref))
            d.link_ref = ""
            p.add_device(d)
            new_ids.append(d.id)
        for rd in self._clip["rails"]:
            r = Rail.from_dict(copy.deepcopy(rd))
            r.id = uuid.uuid4().hex[:12]
            r.y += off
            p.add_rail(r)
            new_ids.append(r.id)
        for wd in self._clip["wires"]:
            w = PanelWire.from_dict(copy.deepcopy(wd))
            if w is None:
                continue
            w.id = uuid.uuid4().hex[:12]
            w.a.device, w.b.device = idmap[w.a.device], idmap[w.b.device]
            w.points = [[x + off, y + off] for x, y in w.points]
            w.step = ""
            p.add_wire(w)
            new_ids.append(w.id)
        for jd in self._clip["jumpers"]:
            j = PanelJumper.from_dict(copy.deepcopy(jd))
            if j is None:
                continue
            j.id = uuid.uuid4().hex[:12]
            for pr in j.pads:
                pr.device = idmap[pr.device]
            j.step = ""
            p.add_jumper(j)
            new_ids.append(j.id)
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
    def _key(self) -> int:
        return id(self.panel)

    def _schedule_snapshot(self) -> None:
        self._snap_timer.start(300)

    def _commit_snapshot(self) -> None:
        if self.panel is None:
            return
        state = self.panel.to_dict()
        if self._last is not None and state != self._last:
            self._undo.setdefault(self._key(), []).append(self._last)
            del self._undo[self._key()][:-100]
            self._redo[self._key()] = []
        self._last = state

    def _restore(self, state: dict) -> None:
        fresh = Panel.from_dict(copy.deepcopy(state))
        self.panel.__dict__.update(fresh.__dict__)
        self._last = state
        self.config_tree.refresh()
        self.scene.rebuild()          # informa la selección restaurada
        self.refresh_steps(keep_row=True)
        self.changed.emit()

    def undo(self) -> bool:
        self._snap_timer.stop()
        self._commit_snapshot()
        stack = self._undo.get(self._key(), [])
        if self.panel is None or not stack:
            return False
        self._redo.setdefault(self._key(), []).append(self.panel.to_dict())
        self._restore(stack.pop())
        return True

    def redo(self) -> bool:
        # un cambio pendiente invalida el rehacer (se confirma primero)
        self._snap_timer.stop()
        self._commit_snapshot()
        stack = self._redo.get(self._key(), [])
        if self.panel is None or not stack:
            return False
        self._undo.setdefault(self._key(), []).append(self.panel.to_dict())
        self._restore(stack.pop())
        return True


class _PageStack(QStackedWidget):
    """Páginas de propiedades: el ancho lo pide la página visible, no la
    más ancha de todas (si no, el panel recorta los campos)."""

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self):
        w = self.currentWidget()
        return (w.minimumSizeHint() if w is not None
                else super().minimumSizeHint())


def _ref_prefix_text(ref: str) -> str:
    """Prefijo de letras de una referencia: "X12" -> "X"."""
    out = ""
    for ch in ref:
        if ch.isdigit():
            break
        out += ch
    return out or "A"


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
