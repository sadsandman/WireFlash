"""Panel de propiedades del modo Instalación.

Una página por tipo de selección: plancha (gabinete, medidas, color,
fondo, holgura y revisión), hilo, equipo, riel o canaleta, cable jalado
del diagrama (extremos, aterrizado y latiguillo) y puente.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ..model.harness import AWG_SIZES
from ..model.install import (
    panel_presets,
    RAIL_KINDS,
    PadRef,
    PanelCable,
    PanelDevice,
    PanelJumper,
    PanelWire,
    Rail,
    panel_preset,
)
from ..model.library import find_device, project_dir
from ..model.configs import display_name
from ..model.revisions import current as revision_current
from .revisionsdialog import RevisionsDialog
from . import installdraw as D
from .install_widgets import (PageStack, color_swatch_icon, combo_value,
                              fill_color_combo, set_combo, term_value)


class InstallPropsMixin:
    """Panel de propiedades del modo Instalación (InstallModeWidget).

    Solo se usa mezclada en InstallModeWidget, cuyo estado usa. Los textos se
    traducen en el contexto "InstallModeWidget" para que valgan las traducciones
    existentes."""

    def _build_props(self) -> QWidget:
        self.props = PageStack()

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
        self.p_color_btn.setToolTip(QCoreApplication.translate("InstallModeWidget", "Choose the plate color"))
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
        b_noimg.setToolTip(QCoreApplication.translate("InstallModeWidget", "Remove the background image"))
        b_noimg.clicked.connect(self._clear_panel_image)
        img_row.addWidget(self.p_image, 1)
        img_row.addWidget(b_img)
        img_row.addWidget(b_noimg)
        f.addRow(QLabel("<b>" + QCoreApplication.translate("InstallModeWidget", "Panel") + "</b>"))
        self.p_encl = QComboBox()
        self._fill_enclosures(self.p_encl)
        self.p_encl.setToolTip(QCoreApplication.translate("InstallModeWidget", 
            "Enclosure size: sets the mounting plate to typical dimensions "
            "(approximate; adjust width/height to your supplier's data)"))
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Name"), self.p_name)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Enclosure"), self.p_encl)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Width"), self.p_w)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Height"), self.p_h)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Plate color"), color_row)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Background"), img_row)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Wire slack"), self.p_slack)
        self.p_rev = QPushButton()
        self.p_rev.setToolTip(QCoreApplication.translate("InstallModeWidget", 
            "Revisions A, B, C… of this panel: the current one goes in the "
            "title block of the installation PDF."))
        self.p_rev.clicked.connect(self.edit_revisions)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Revision"), self.p_rev)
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
        fill_color_combo(self.w_color)
        self.w_gauge = QComboBox()
        self.w_gauge.addItems(AWG_SIZES)
        self.w_term_a = self._term_combo(lambda: self.w_gauge.currentText())
        self.w_term_b = self._term_combo(lambda: self.w_gauge.currentText())
        self.w_term_hint = QLabel()
        self.w_term_hint.setWordWrap(True)
        self.w_signal = QLineEdit()
        self.w_len = self._cm_spin(0, 10000)
        self.w_len.setSpecialValueText(QCoreApplication.translate("InstallModeWidget", "Auto"))
        self.w_measured = QLabel()
        self.w_step = QComboBox()
        f.addRow(QLabel("<b>" + QCoreApplication.translate("InstallModeWidget", "Wire") + "</b>"))
        f.addRow(self.w_label)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Color"), self.w_color)
        f.addRow("AWG", self.w_gauge)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Terminal A"), self.w_term_a)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Terminal B"), self.w_term_b)
        f.addRow(self.w_term_hint)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Signal"), self.w_signal)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Cut length"), self.w_len)
        f.addRow(self.w_measured)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Step"), self.w_step)
        hint = QLabel(QCoreApplication.translate("InstallModeWidget", "Double-click the wire to add a bend; "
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
        self.d_link.setToolTip(QCoreApplication.translate("InstallModeWidget", 
            "Diagram connector this device represents: pulled cables land "
            "their conductors on it by pin number"))
        self.d_rot = QComboBox()
        for r in (0, 90, 180, 270):
            self.d_rot.addItem(f"{r}°", r)
        self.d_x = self._mm_spin(-5000, 5000)
        self.d_y = self._mm_spin(-5000, 5000)
        # medidas del cuerpo de un equipo de campo (sin orientar)
        self.d_w = self._mm_spin(10, 3000)
        self.d_h = self._mm_spin(10, 3000)
        b_sync = QPushButton(QCoreApplication.translate("InstallModeWidget", "Update from library"))
        b_sync.clicked.connect(self._sync_device_from_library)
        f.addRow(QLabel("<b>" + QCoreApplication.translate("InstallModeWidget", "Device") + "</b>"))
        f.addRow(self.d_info)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Reference"), self.d_ref)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Diagram link"), self.d_link)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Rotation"), self.d_rot)
        f.addRow("X", self.d_x)
        f.addRow("Y", self.d_y)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Body width"), self.d_w)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Body height"), self.d_h)
        f.addRow(b_sync)
        self.d_form, self.d_sync = f, b_sync
        self.d_ref.editingFinished.connect(self._apply_device_props)
        self.d_link.lineEdit().editingFinished.connect(self._apply_device_props)
        self.d_link.activated.connect(lambda *_: self._apply_device_props())
        self.d_rot.currentIndexChanged.connect(self._apply_device_props)
        self.d_x.editingFinished.connect(self._apply_device_props)
        self.d_y.editingFinished.connect(self._apply_device_props)
        self.d_w.editingFinished.connect(self._apply_device_props)
        self.d_h.editingFinished.connect(self._apply_device_props)
        self.props.addWidget(dg)

        # --- riel ----------------------------------------------------------
        rg = QWidget()
        f = QFormLayout(rg)
        self.r_kind = QComboBox()
        for k in RAIL_KINDS:
            self.r_kind.addItem({"din": QCoreApplication.translate("InstallModeWidget", "DIN rail 35 mm"),
                                 "duct": QCoreApplication.translate("InstallModeWidget", "Wiring duct")}.get(k, k), k)
        self.r_len = self._mm_spin(10, 5000)
        self.r_vert = QComboBox()
        self.r_vert.addItem(QCoreApplication.translate("InstallModeWidget", "Horizontal"), False)
        self.r_vert.addItem(QCoreApplication.translate("InstallModeWidget", "Vertical"), True)
        self.r_height = self._mm_spin(0, 5000)
        self.r_height.setToolTip(QCoreApplication.translate("InstallModeWidget", 
            "Mounting height: distance from the reference edge of the plate "
            "to the rail axis. Mounted devices move with the rail."))
        self.r_ref = QComboBox()
        self.r_start = self._mm_spin(-5000, 5000)
        self.r_start.setToolTip(QCoreApplication.translate("InstallModeWidget", "Where the rail starts, from the "
                                         "left (or top) edge of the plate"))
        self.r_dim = QCheckBox(QCoreApplication.translate("InstallModeWidget", "Show dimension on the plate"))
        f.addRow(QLabel("<b>" + QCoreApplication.translate("InstallModeWidget", "Rail") + "</b>"))
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Type"), self.r_kind)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Orientation"), self.r_vert)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Length"), self.r_len)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Height (axis)"), self.r_height)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Measured from"), self.r_ref)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Start"), self.r_start)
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
        self.c_len.setSpecialValueText(QCoreApplication.translate("InstallModeWidget", "Auto"))
        self.c_term = self._term_combo(
            lambda: getattr(getattr(self, "_sel", None), "gauge", ""))
        self.c_term.setToolTip(QCoreApplication.translate("InstallModeWidget", "Terminal of the conductors landed on "
                                       "the panel"))
        cf.addRow(QCoreApplication.translate("InstallModeWidget", "Step"), self.c_step)
        cf.addRow(QCoreApplication.translate("InstallModeWidget", "Length"), self.c_len)
        cf.addRow(QCoreApplication.translate("InstallModeWidget", "Terminal"), self.c_term)
        v.addLayout(cf)
        v.addWidget(QLabel(QCoreApplication.translate("InstallModeWidget", "Conductor ends (terminal per side):")))
        self.c_ends = QTableWidget(0, 3)
        self.c_ends.setHorizontalHeaderLabels(
            [QCoreApplication.translate("InstallModeWidget", "Color"), QCoreApplication.translate("InstallModeWidget", "End A"), QCoreApplication.translate("InstallModeWidget", "End B")])
        self.c_ends.verticalHeader().setVisible(False)
        self.c_ends.horizontalHeader().setStretchLastSection(True)
        v.addWidget(self.c_ends, 1)
        click_row = QHBoxLayout()
        self.c_land_side = QComboBox()
        self.c_land_side.addItem(QCoreApplication.translate("InstallModeWidget", "End A"), "A")
        self.c_land_side.addItem(QCoreApplication.translate("InstallModeWidget", "End B"), "B")
        self.c_land_btn = QPushButton(QCoreApplication.translate("InstallModeWidget", "Land by clicking terminals"))
        self.c_land_btn.setCheckable(True)
        self.c_land_btn.setToolTip(QCoreApplication.translate("InstallModeWidget", 
            "Click the terminals on the panel in conductor order (from the "
            "row selected in the table); Esc or right click ends"))
        self.c_land_btn.clicked.connect(self._toggle_landing)
        click_row.addWidget(self.c_land_side)
        click_row.addWidget(self.c_land_btn, 1)
        v.addLayout(click_row)
        b_route = QPushButton(QCoreApplication.translate("InstallModeWidget", "Auto route conductors"))
        b_route.setToolTip(QCoreApplication.translate("InstallModeWidget", "Fan the conductors out of the jacket "
                                   "and route them at right angles (drops "
                                   "the bends edited by hand)"))
        b_route.clicked.connect(self.reroute_selected)
        v.addWidget(b_route)
        # punta de adentro de un cable que entra por un prensaestopas (con
        # su conector crimpado): posición exacta en la plancha
        self.c_tip_box = QGroupBox(QCoreApplication.translate(
            "InstallModeWidget", "End inside the enclosure (mm)"))
        tf = QFormLayout(self.c_tip_box)
        self.c_tip_x = QDoubleSpinBox()
        self.c_tip_y = QDoubleSpinBox()
        for sp in (self.c_tip_x, self.c_tip_y):
            sp.setRange(-5000.0, 5000.0)
            sp.setDecimals(1)
            sp.setSuffix(" mm")
            sp.setToolTip(QCoreApplication.translate(
                "InstallModeWidget",
                "Position of the end of the jacket (where the crimped "
                "connector starts), from the top left corner of the plate"))
            sp.editingFinished.connect(self._apply_cable_tip)
        tf.addRow("X", self.c_tip_x)
        tf.addRow("Y", self.c_tip_y)
        v.addWidget(self.c_tip_box)
        # latiguillo: cada extremo enchufado en una toma (RJ45…)
        plug_box = QGroupBox(QCoreApplication.translate("InstallModeWidget", "Patch cord: plug each end into"))
        pf = QFormLayout(plug_box)
        self.c_plug = {}
        for side in ("A", "B"):
            cb = QComboBox()
            cb.setToolTip(QCoreApplication.translate("InstallModeWidget", 
                "All conductors go pin to pin into the socket (1→1 … 8→8). "
                "You can also drag the jacket end onto the socket."))
            cb.activated.connect(lambda _=0, side=side: self._set_plug(side))
            self.c_plug[side] = cb
            pf.addRow(QCoreApplication.translate("InstallModeWidget", "End {0}").format(side), cb)
        v.addWidget(plug_box)
        self.c_reland = QPushButton(QCoreApplication.translate("InstallModeWidget", "Land ends from the diagram"))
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
        self.j_pn.setPlaceholderText(QCoreApplication.translate("InstallModeWidget", "e.g. JMP-4P (automatic if empty)"))
        self.j_step = QComboBox()
        f.addRow(QLabel("<b>" + QCoreApplication.translate("InstallModeWidget", "Jumper") + "</b>"))
        f.addRow(self.j_info)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Part number"), self.j_pn)
        f.addRow(QCoreApplication.translate("InstallModeWidget", "Step"), self.j_step)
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
            self.p_summary.setText(QCoreApplication.translate("InstallModeWidget", "No panel. Create one with "
                                           "'New enclosure'."))
            return
        total = sum(p.wire_length(w) for w in p.wires)
        self.p_summary.setText(QCoreApplication.translate("InstallModeWidget", 
            "{0} devices · {1} wires ({2:.1f} m) · {3} cables · {4} steps")
            .format(len(p.devices), len(p.wires), total / 1000,
                    len(p.cables), len(p.steps)))

    def _apply_panel_props(self) -> None:
        p = self.panel
        if self._loading or p is None:
            return
        old = p.name
        p.name = self.p_name.text().strip() or p.name
        if p.name != old and self.project is not None:
            from ..model.system import rename_from_panel
            rename_from_panel(self.project.system, p)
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
                                  QCoreApplication.translate("InstallModeWidget", "Plate color"))
        if c.isValid():
            self.p_color.setText(c.name())
            self._apply_panel_props()
            self.p_color_btn.setStyleSheet(f"background: {c.name()}")

    def _fill_enclosures(self, combo: QComboBox) -> None:
        combo.addItem(QCoreApplication.translate("InstallModeWidget", "Custom size"), "")
        for key, label, w, h in panel_presets():
            plate = QCoreApplication.translate("InstallModeWidget", "plate {0}×{1} mm").format(f"{w:g}", f"{h:g}")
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
        self.p_rev.setText(QCoreApplication.translate("InstallModeWidget", "Rev. {0} — edit…").format(rev) if rev
                           else QCoreApplication.translate("InstallModeWidget", "No revisions — add…"))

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
            self, QCoreApplication.translate("InstallModeWidget", "Panel background image"), "",
            QCoreApplication.translate("InstallModeWidget", "Images (*.png *.jpg *.jpeg *.bmp *.svg)"))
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
        set_combo(self.w_color, w.color)
        self.w_gauge.setCurrentText(w.gauge)
        self._set_term(self.w_term_a, w.terminal_a)
        self._set_term(self.w_term_b, w.terminal_b)
        self.w_term_hint.setText(self._term_hint(w))
        self.w_signal.setText(w.signal)
        self.w_len.setValue(w.length_mm / 10.0)
        self.w_measured.setText(QCoreApplication.translate("InstallModeWidget", "Measured {0} + slack → {1}").format(
            D.fmt_length(p.measured_length(w)), D.fmt_length(p.wire_length(w))))
        self._refresh_step_combos()
        self.w_step.setCurrentIndex(max(0, self.w_step.findData(w.step)))

    def _apply_wire_props(self, *_) -> None:
        w = getattr(self, "_sel", None)
        if self._loading or not isinstance(w, PanelWire):
            return
        w.color = combo_value(self.w_color) or w.color
        w.gauge = self.w_gauge.currentText()
        w.terminal_a = term_value(self.w_term_a)
        w.terminal_b = term_value(self.w_term_b)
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
                lines.append("<span style='color:#c62828'>⚠ " + QCoreApplication.translate("InstallModeWidget", 
                    "{0} is for {1} AWG, the wire is {2} AWG").format(
                    pn, rng, w.gauge) + "</span>")
            else:
                lines.append(f"<span style='color:gray'>{txt}</span>")
        return "<br>".join(lines)

    def _load_device(self, d: PanelDevice) -> None:
        self.d_info.setText(f"<b>{d.part_number or '—'}</b><br>"
                            f"{d.description}<br>"
                            + QCoreApplication.translate("InstallModeWidget", "{0} terminals · {1} × {2} mm").format(
                                len(d.pins), *[f"{v:g}" for v in d.size()]))
        self.d_ref.setText(d.ref)
        self.d_link.setEditText(d.link_ref)
        self.d_rot.setCurrentIndex(max(0, self.d_rot.findData(d.rotation)))
        self.d_x.setValue(d.x)
        self.d_y.setValue(d.y)
        self.d_w.setValue(d.footprint.width)
        self.d_h.setValue(d.footprint.height)
        for row in (self.d_w, self.d_h):
            self.d_form.setRowVisible(row, bool(d.face))
            row.setEnabled(find_device(d.part_number) is None)
        self.d_form.setRowVisible(self.d_sync, not d.face)

    def _apply_device_props(self, *_) -> None:
        d = getattr(self, "_sel", None)
        if self._loading or not isinstance(d, PanelDevice):
            return
        d.ref = self.d_ref.text().strip() or d.ref
        d.link_ref = self.d_link.currentText().strip()
        d.rotation = int(self.d_rot.currentData() or 0)
        d.x, d.y = self.d_x.value(), self.d_y.value()
        size = (self.d_w.value(), self.d_h.value())
        if d.face and size != (d.footprint.width, d.footprint.height):
            blk = self.project.system.port_by_tag(d.sys_port)[0]
            if blk is not None:        # la medida es del equipo: en los dos
                blk.w, blk.h = size
                self.system_changed.emit()
            self.sync_crimped()        # sus conectores siguen en el borde
            self.scene.select_object(d.id)
        self.scene.refresh_object(d)
        self._on_scene_changed()
        self.refresh_sources()

    def _fill_rail_refs(self, vertical: bool) -> None:
        self.r_ref.blockSignals(True)
        self.r_ref.clear()
        if vertical:
            self.r_ref.addItem(QCoreApplication.translate("InstallModeWidget", "left edge"), "top")
            self.r_ref.addItem(QCoreApplication.translate("InstallModeWidget", "right edge"), "bottom")
        else:
            self.r_ref.addItem(QCoreApplication.translate("InstallModeWidget", "top edge"), "top")
            self.r_ref.addItem(QCoreApplication.translate("InstallModeWidget", "bottom edge"), "bottom")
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
            origin = QCoreApplication.translate("InstallModeWidget", "From assembly '{0}' · {1}").format(
                c.assembly, D.fmt_length(p.cable_length(c)))
        else:
            origin = QCoreApplication.translate("InstallModeWidget", "From library ({0}) · {1}").format(
                c.part_number or "—", D.fmt_length(p.cable_length(c)))
        self.c_info.setText(f"<b>{c.ref}</b> · {c.cable_type}<br>" + origin)
        self.c_reland.setEnabled(bool(c.assembly))
        self._load_cable_tip(c)
        self.c_land_btn.setChecked(self.scene.is_landing())
        self._refresh_step_combos()
        self.c_step.setCurrentIndex(max(0, self.c_step.findData(c.step)))
        self.c_len.setValue(c.length_mm / 10.0)
        self._set_term(self.c_term, c.terminal)
        choices = self._pad_choices()
        self.c_ends.setRowCount(0)          # suelta los combos anteriores
        self.c_ends.setRowCount(len(c.conductor_colors))
        for i, code in enumerate(c.conductor_colors):
            it = QTableWidgetItem(color_swatch_icon(code), code)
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
            cb.addItem(QCoreApplication.translate("InstallModeWidget", "(not plugged)"), None)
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

    def _cable_tip_index(self, c):
        """Índice de la punta de adentro que se puede ubicar a mano (cable
        que entra por la pared y no está enchufado ahí), o None."""
        out = self.panel.outer_side(c)
        if not out or len(c.points) < 2:
            return None
        inner = "B" if out == "A" else "A"
        if inner in c.plugs:
            return None
        return 0 if inner == "A" else len(c.points) - 1

    def _load_cable_tip(self, c) -> None:
        i = self._cable_tip_index(c)
        self.c_tip_box.setVisible(i is not None)
        if i is None:
            return
        for sp, v in zip((self.c_tip_x, self.c_tip_y), c.points[i]):
            sp.blockSignals(True)
            sp.setValue(float(v))
            sp.blockSignals(False)

    def _apply_cable_tip(self) -> None:
        c = getattr(self, "_sel", None)
        if self._loading or not isinstance(c, PanelCable):
            return
        i = self._cable_tip_index(c)
        if i is None:
            return
        x, y = self.c_tip_x.value(), self.c_tip_y.value()
        if [round(x, 2), round(y, 2)] == [round(v, 2) for v in c.points[i]]:
            return
        self.panel.reroute_inner(c, (x, y))
        self.scene.refresh_object(c)
        self._loading = True
        self._load_cable_tip(c)
        self._loading = False
        self._on_scene_changed()

    def _set_plug(self, side: str) -> None:
        c = getattr(self, "_sel", None)
        if not isinstance(c, PanelCable):
            return
        data = self.c_plug[side].currentData()
        if data is None:
            self.panel.unplug_cable(c, side)
            self.status.emit(QCoreApplication.translate("InstallModeWidget", "{0} end {1} unplugged").format(
                c.ref, side))
        else:
            dev = self.panel.device(data[0])
            if dev is None:
                return
            n = self.panel.plug_cable(c, side, dev, data[1])
            self.status.emit(QCoreApplication.translate("InstallModeWidget", 
                "{0} end {1} plugged into {2} {3}: {4} conductors pin to "
                "pin").format(c.ref, side, dev.ref, data[1], n))
        self.on_plug_changed(c)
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
        old = c.terminal
        c.terminal = term_value(self.c_term)
        if c.terminal != old:
            n = len({k.split(":")[0] for k in c.ends})
            self.status.emit(QCoreApplication.translate(
                "InstallModeWidget",
                "{0}: terminal {1} on its conductors ({2} landed)").format(
                    c.ref, c.terminal or "—", n))
        self.scene.refresh_object(c)
        self._on_scene_changed()

    def _load_jumper(self, j: PanelJumper) -> None:
        p = self.panel
        labels = [p.pad_label(pr) for pr in j.pads]
        self.j_info.setText(QCoreApplication.translate("InstallModeWidget", "{0} poles: {1}").format(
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
