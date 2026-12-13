"""Editor de la huella física de un componente (modo Instalación).

La huella (``model.install.Footprint``) describe el equipo sobre la plancha
en milímetros: ancho/alto, imagen frontal opcional (ruta relativa a la
librería, igual que ``Part.image``), posición de cada borne y los puentes
internos entre bornes. Con valores en cero se usa la huella genérica.

``FootprintEditorWidget`` reúne los controles y un lienzo de vista previa a
escala donde se colocan y arrastran los bornes (con ajuste a 0.5 mm).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..model.harness import AWG_SIZES
from ..model.install import Footprint
from ..model.library import resolve_image
from ..model.terminals import (PAD_ANY, PAD_SCREW, PAD_SPRING, PAD_STUD,
                               PAD_TAB, PadSpec)

# medidas de perno habituales (combo editable)
STUD_SIZES = ["", "M2.5", "M3", "M3.5", "M4", "M5", "M6", "M8", "M10",
              "#6", "#8", "#10"]

SNAP_MM = 0.5          # paso de ajuste al colocar/arrastrar bornes
MAX_SIZE_MM = 2000.0   # límite de los campos de tamaño


def _snap(v: float, step: float = SNAP_MM) -> float:
    return round(v / step) * step


def pick_image_file(parent: QWidget | None = None) -> str:
    """Diálogo común para elegir una imagen de componente. Devuelve la ruta
    absoluta elegida ("" si se cancela); la copia dentro de la librería la
    hace ``ComponentLibrary.import_image`` al guardar."""
    path, _ = QFileDialog.getOpenFileName(
        parent, QCoreApplication.translate("footprint_editor", "Select image"),
        "", QCoreApplication.translate(
            "footprint_editor", "Images (*.png *.jpg *.jpeg *.bmp *.svg)"))
    return path


def parse_pin_group(text: str) -> list[str]:
    """Convierte "1, 2 3" en ["1", "2", "3"] sin repetidos."""
    out: list[str] = []
    for tok in text.replace(";", ",").replace(",", " ").split():
        if tok not in out:
            out.append(tok)
    return out


# ===================================================================
#  Lienzo de vista previa
# ===================================================================
class FootprintCanvas(QWidget):
    """Dibuja el equipo a escala (manteniendo proporción) con sus bornes.

    - clic sobre un borne: lo selecciona (``padSelected``) y permite
      arrastrarlo;
    - clic en zona libre con un pin activo: coloca ese borne ahí
      (``padPlaced``).
    Las coordenadas emitidas están en mm, ajustadas a ``SNAP_MM`` y
    limitadas al contorno del equipo.
    """

    padSelected = Signal(str)
    padPlaced = Signal(str, float, float)      # pin, x mm, y mm (clic)
    padMoved = Signal(str, float, float)       # pin, x mm, y mm (arrastre)
    cursorMoved = Signal(float, float)

    MARGIN = 16
    PAD_R_MM = 2.5

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(260, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._fp = Footprint(width=18.0, height=90.0)
        self._pixmap: QPixmap | None = None
        self._active = ""          # pin seleccionado / a colocar
        self._drag = ""            # pin que se está arrastrando
        self._order: list[str] = []

    # ----- datos ----------------------------------------------------
    def set_footprint(self, fp: Footprint, order: list[str]) -> None:
        self._fp = fp
        self._order = list(order)
        self.update()

    def set_pixmap(self, pm: QPixmap | None) -> None:
        self._pixmap = pm if pm is not None and not pm.isNull() else None
        self.update()

    def set_active(self, pin: str) -> None:
        self._active = pin or ""
        self.update()

    # ----- transformación mm <-> px ---------------------------------
    def _geom(self) -> tuple[float, float, float]:
        w, h = max(self._fp.width, 1.0), max(self._fp.height, 1.0)
        avail_w = max(self.width() - 2 * self.MARGIN, 10)
        avail_h = max(self.height() - 2 * self.MARGIN, 10)
        s = min(avail_w / w, avail_h / h)
        ox = (self.width() - w * s) / 2
        oy = (self.height() - h * s) / 2
        return s, ox, oy

    def _to_px(self, x: float, y: float) -> QPointF:
        s, ox, oy = self._geom()
        return QPointF(ox + x * s, oy + y * s)

    def _to_mm(self, p: QPointF) -> tuple[float, float]:
        s, ox, oy = self._geom()
        x = (p.x() - ox) / s
        y = (p.y() - oy) / s
        x = min(max(_snap(x), 0.0), self._fp.width)
        y = min(max(_snap(y), 0.0), self._fp.height)
        return x, y

    def _pad_radius_px(self) -> float:
        s, _, _ = self._geom()
        return max(7.0, min(14.0, self.PAD_R_MM * s))

    def pad_at(self, p: QPointF) -> str:
        r = self._pad_radius_px()
        best, best_d = "", r * r
        for pin, (x, y) in self._fp.pads.items():
            c = self._to_px(x, y)
            d = (c.x() - p.x()) ** 2 + (c.y() - p.y()) ** 2
            if d <= best_d:
                best, best_d = pin, d
        return best

    # ----- dibujo ---------------------------------------------------
    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        p.fillRect(self.rect(), pal.base())
        s, ox, oy = self._geom()
        body = QRectF(ox, oy, self._fp.width * s, self._fp.height * s)

        if self._pixmap is not None:
            p.drawPixmap(body, self._pixmap, QRectF(self._pixmap.rect()))
        else:
            p.fillRect(body, QColor("#eceff1"))
            # rejilla tenue cada 5 mm (solo si se distingue)
            if 5 * s >= 8:
                p.setPen(QPen(QColor("#cfd8dc"), 1))
                x = 5.0
                while x < self._fp.width:
                    px = ox + x * s
                    p.drawLine(QPointF(px, body.top()), QPointF(px, body.bottom()))
                    x += 5.0
                y = 5.0
                while y < self._fp.height:
                    py = oy + y * s
                    p.drawLine(QPointF(body.left(), py), QPointF(body.right(), py))
                    y += 5.0
        p.setPen(QPen(QColor("#546e7a"), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawRect(body)

        # eje del riel DIN (35 mm de ancho) donde encaja el clip
        if self._fp.mount in ("", "din") and self._fp.height > 0:
            ry = oy + self._fp.rail_y() * s
            band = QRectF(body.left() - 6, ry - 17.5 * s,
                          body.width() + 12, 35.0 * s)
            p.fillRect(band, QColor(120, 144, 156, 40))
            p.setPen(QPen(QColor("#00897b"), 1.2, Qt.DashDotLine))
            p.drawLine(QPointF(body.left() - 10, ry),
                       QPointF(body.right() + 10, ry))

        # puentes internos: línea discontinua entre bornes del grupo
        pen = QPen(QColor("#e53935"), 2, Qt.DashLine)
        p.setPen(pen)
        for group in self._fp.bridges:
            pts = [self._to_px(*self._fp.pads[g]) for g in group
                   if g in self._fp.pads]
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)

        # bornes numerados
        r = self._pad_radius_px()
        f = QFont(self.font())
        f.setPointSizeF(max(6.0, r * 0.8))
        f.setBold(True)
        p.setFont(f)
        for pin in self._order or list(self._fp.pads):
            if pin not in self._fp.pads:
                continue
            c = self._to_px(*self._fp.pads[pin])
            active = pin == self._active
            p.setPen(QPen(QColor("#0277bd" if active else "#5d4037"),
                          2.5 if active else 1.2))
            p.setBrush(QColor("#4fc3f7" if active else "#ffca28"))
            p.drawEllipse(c, r, r)
            p.setPen(QColor("#102027"))
            p.drawText(QRectF(c.x() - r * 2, c.y() - r, r * 4, r * 2),
                       Qt.AlignCenter, pin)

        # cota del tamaño
        p.setPen(pal.text().color())
        p.setFont(self.font())
        p.drawText(QRectF(0, 0, self.width(), self.MARGIN), Qt.AlignCenter,
                   f"{self._fp.width:g} × {self._fp.height:g} mm")
        p.end()

    # ----- ratón ----------------------------------------------------
    def mousePressEvent(self, ev) -> None:
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position()
        hit = self.pad_at(pos)
        if hit:
            self._drag = hit
            self.set_active(hit)
            self.padSelected.emit(hit)
        elif self._active:
            x, y = self._to_mm(pos)
            self.padPlaced.emit(self._active, x, y)

    def mouseMoveEvent(self, ev) -> None:
        x, y = self._to_mm(ev.position())
        self.cursorMoved.emit(x, y)
        if self._drag and ev.buttons() & Qt.LeftButton:
            self.padMoved.emit(self._drag, x, y)
            self.setCursor(Qt.ClosedHandCursor)
        else:
            self.setCursor(Qt.PointingHandCursor if self.pad_at(ev.position())
                           else (Qt.CrossCursor if self._active
                                 else Qt.ArrowCursor))

    def mouseReleaseEvent(self, ev) -> None:
        self._drag = ""
        self.unsetCursor()


# ===================================================================
#  Widget editor
# ===================================================================
class FootprintEditorWidget(QWidget):
    """Edición completa de la huella: tamaño, imagen, bornes y puentes.

    API:
      - ``set_footprint(d, pins, image_base_dir)``: carga un dict de huella;
      - ``set_pins(pins)``: actualiza la lista de pines (en vivo);
      - ``set_image_base_dir(d)``: carpeta para resolver imágenes relativas;
      - ``footprint() -> dict``: dict listo para ``Part.footprint`` (``{}``
        si todo es genérico). La imagen se devuelve tal cual (relativa a la
        librería o absoluta si se acaba de elegir); quien guarda la importa
        con ``ComponentLibrary.import_image``.
    """

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pins: list[str] = []
        self._pads: dict[str, list[float]] = {}   # vacío = distribución genérica
        self._base_dir = ""
        self._loading = False
        # especificación de bornes: por defecto + excepciones por pin
        self._spec: dict = {}
        self._pad_specs: dict[str, dict] = {}
        self._spec_pin = ""        # pin cuya excepción se edita ("" = todos)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        form = QFormLayout()
        size_row = QHBoxLayout()
        self.width_spin = self._size_spin()
        self.height_spin = self._size_spin()
        size_row.addWidget(self.width_spin)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_spin)
        self.generic_btn = QPushButton(self.tr("Use generic"))
        self.generic_btn.setToolTip(
            self.tr("Reset width and height to the generic size "
                    "computed from the pin count."))
        self.generic_btn.clicked.connect(self._use_generic)
        size_row.addWidget(self.generic_btn)
        size_row.addStretch(1)
        form.addRow(self.tr("Size (W × H)"), self._wrap(size_row))

        img_row = QHBoxLayout()
        self.image = QLineEdit()
        self.image.setPlaceholderText(
            self.tr("front image PNG/JPG (optional)"))
        self.image.textChanged.connect(self._on_image_changed)
        ibtn = QPushButton(self.tr("Browse…"))
        ibtn.clicked.connect(self._pick_image)
        cbtn = QPushButton(self.tr("Clear"))
        cbtn.clicked.connect(self.image.clear)
        img_row.addWidget(self.image)
        img_row.addWidget(ibtn)
        img_row.addWidget(cbtn)
        form.addRow(self.tr("Front image"), self._wrap(img_row))
        lay.addLayout(form)

        # --- panel lateral (pines + puentes) | lienzo ---
        split = QSplitter(Qt.Horizontal)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(QLabel(self.tr("Pins")))
        self.pin_list = QListWidget()
        self.pin_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.pin_list.setToolTip(
            self.tr("Select a pin and click on the preview to place its pad.\n"
                    "Pads can be dragged. Select several pins to create a "
                    "bridge."))
        self.pin_list.currentItemChanged.connect(self._on_pin_current)
        sl.addWidget(self.pin_list, 2)
        self.auto_btn = QPushButton(self.tr("Auto layout"))
        self.auto_btn.setToolTip(
            self.tr("Discard the custom pad positions and use the generic "
                    "layout (half the pins on top, half at the bottom)."))
        self.auto_btn.clicked.connect(self._auto_layout)
        sl.addWidget(self.auto_btn)

        sl.addWidget(QLabel(self.tr("Internal bridges")))
        self.bridge_list = QListWidget()
        self.bridge_list.setToolTip(
            self.tr('Each row is a group of internally connected pins, '
                    'e.g. "1, 2". Double-click to edit.'))
        self.bridge_list.itemChanged.connect(self._on_bridge_edited)
        sl.addWidget(self.bridge_list, 1)
        brow = QHBoxLayout()
        add_b = QPushButton(self.tr("+ Bridge"))
        add_b.setToolTip(
            self.tr("New bridge with the selected pins (or an empty row to "
                    "type)."))
        add_b.clicked.connect(self._add_bridge)
        del_b = QPushButton(self.tr("Remove"))
        del_b.clicked.connect(self._remove_bridge)
        brow.addWidget(add_b)
        brow.addWidget(del_b)
        sl.addLayout(brow)
        split.addWidget(side)

        cw = QWidget()
        cl = QVBoxLayout(cw)
        cl.setContentsMargins(0, 0, 0, 0)
        self.canvas = FootprintCanvas()
        self.canvas.padSelected.connect(self._select_pin)
        self.canvas.padPlaced.connect(self._on_pad_placed)
        self.canvas.padMoved.connect(self._on_pad_moved)
        self.canvas.cursorMoved.connect(self._on_cursor)
        cl.addWidget(self.canvas, 1)
        self.status = QLabel()
        self.status.setStyleSheet("color:#90a4ae;")
        cl.addWidget(self.status)
        split.addWidget(cw)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([150, 350])
        lay.addWidget(split, 1)

        lay.addWidget(self._build_spec_group())

        self._refresh()

    # ----- helpers de construcción ----------------------------------
    @staticmethod
    def _wrap(layout) -> QWidget:
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    def _build_spec_group(self) -> QGroupBox:
        """Grupo «conexión del borne» (tipo, calibre, perno, entradas)."""
        box = QGroupBox(self.tr("Terminal connection (for DRC)"))
        g = QGridLayout(box)
        g.setContentsMargins(8, 6, 8, 6)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(4)

        self.conn_combo = QComboBox()
        for label, val in ((self.tr("Not specified"), PAD_ANY),
                           (self.tr("Screw"), PAD_SCREW),
                           (self.tr("Spring - push-in"), PAD_SPRING),
                           (self.tr("Stud"), PAD_STUD),
                           (self.tr("Tab (faston)"), PAD_TAB)):
            self.conn_combo.addItem(label, val)
        self.conn_combo.setToolTip(
            self.tr("How wires are connected to the terminals. The DRC "
                    "checks that the wire terminations are compatible."))

        self.awg_from = self._awg_combo()
        self.awg_to = self._awg_combo()
        awg_row = QHBoxLayout()
        awg_row.addWidget(self.awg_from, 1)
        awg_row.addWidget(QLabel("–"))
        awg_row.addWidget(self.awg_to, 1)

        self.stud_combo = QComboBox()
        self.stud_combo.setEditable(True)
        self.stud_combo.addItems(STUD_SIZES)
        self.stud_combo.setToolTip(
            self.tr("Stud size, e.g. M4. Ring and fork terminals must match."))

        self.max_spin = QSpinBox()
        self.max_spin.setRange(0, 6)
        self.max_spin.setSpecialValueText(self.tr("no limit"))
        self.max_spin.setToolTip(
            self.tr("Maximum wires/terminals per terminal. A twin or triple "
                    "ferrule counts as one."))

        g.addWidget(QLabel(self.tr("Connection")), 0, 0)
        g.addWidget(self.conn_combo, 0, 1)
        g.addWidget(QLabel(self.tr("Max. wires/terminals per terminal")), 0, 2)
        g.addWidget(self.max_spin, 0, 3)
        g.addWidget(QLabel(self.tr("Wire range (AWG)")), 1, 0)
        g.addWidget(self._wrap(awg_row), 1, 1)
        g.addWidget(QLabel(self.tr("Stud")), 1, 2)
        g.addWidget(self.stud_combo, 1, 3)
        self.override_chk = QCheckBox(self.tr("Override for selected pin"))
        self.override_chk.setToolTip(
            self.tr("When checked, the fields above apply only to the "
                    "selected pin (exception). Otherwise they apply to all "
                    "terminals."))
        self.override_chk.toggled.connect(self._on_override_toggled)
        self.spec_scope = QLabel()
        self.spec_scope.setStyleSheet("color:#90a4ae;")
        g.addWidget(self.override_chk, 2, 0, 1, 2)
        g.addWidget(self.spec_scope, 2, 2, 1, 2)
        self.mount_combo = QComboBox()
        for label, val in ((self.tr("Automatic"), ""),
                           (self.tr("DIN rail"), "din"),
                           (self.tr("Screwed to the plate"), "plate"),
                           (self.tr("Enclosure wall (gland, bulkhead)"),
                            "wall"),
                           (self.tr("Surface, own housing (fixed socket)"),
                            "surface")):
            self.mount_combo.addItem(label, val)
        self.mount_combo.setToolTip(self.tr(
            "How the device is mounted. Only DIN rail devices snap onto a "
            "rail. Automatic: DIN rail if the component has its own "
            "footprint, otherwise free (harness connectors)."))
        g.addWidget(QLabel(self.tr("Mounting")), 3, 0)
        g.addWidget(self.mount_combo, 3, 1)
        self.rail_spin = QDoubleSpinBox()
        self.rail_spin.setRange(0.0, MAX_SIZE_MM)
        self.rail_spin.setDecimals(1)
        self.rail_spin.setSingleStep(0.5)
        self.rail_spin.setSuffix(" mm")
        self.rail_spin.setSpecialValueText(self.tr("Centered"))
        self.rail_spin.setToolTip(self.tr(
            "Distance from the top edge of the device to the axis of the DIN "
            "rail. Many devices are not centered on the rail (24 V power "
            "supplies, for example). 0 = centered."))
        self.rail_spin.valueChanged.connect(self._on_rail_changed)
        self.mount_combo.currentIndexChanged.connect(self._on_rail_changed)
        g.addWidget(QLabel(self.tr("DIN rail axis from top")), 3, 2)
        g.addWidget(self.rail_spin, 3, 3)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)

        self.conn_combo.currentIndexChanged.connect(self._on_spec_edited)
        self.awg_from.currentTextChanged.connect(self._on_spec_edited)
        self.awg_to.currentTextChanged.connect(self._on_spec_edited)
        self.stud_combo.currentTextChanged.connect(self._on_spec_edited)
        self.max_spin.valueChanged.connect(self._on_spec_edited)
        return box

    @staticmethod
    def _awg_combo() -> QComboBox:
        cb = QComboBox()
        cb.setEditable(True)
        cb.addItems([""] + list(AWG_SIZES))
        cb.setMinimumWidth(60)
        return cb

    def _size_spin(self) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(0.0, MAX_SIZE_MM)
        sp.setDecimals(1)
        sp.setSingleStep(SNAP_MM)
        sp.setSuffix(" mm")
        sp.setMinimumWidth(110)
        sp.valueChanged.connect(self._on_size_changed)
        return sp

    # ----- API pública ----------------------------------------------
    def set_footprint(self, d: dict, pins: list[str],
                      image_base_dir: str = "") -> None:
        fp = Footprint.from_dict(d)
        self._loading = True
        self._base_dir = image_base_dir or ""
        self._pins = [str(p) for p in pins]
        self._pads = {k: list(v) for k, v in fp.pads.items()}
        self.width_spin.setValue(max(fp.width, 0.0))
        self.height_spin.setValue(max(fp.height, 0.0))
        self.image.setText(fp.image)
        self.bridge_list.blockSignals(True)
        self.bridge_list.clear()
        for g in fp.bridges:
            self._append_bridge_item(g)
        self.bridge_list.blockSignals(False)
        self._spec = PadSpec.from_dict(fp.spec).to_dict()
        self._pad_specs = {k: PadSpec.from_dict(v).to_dict()
                           for k, v in fp.pad_specs.items()}
        self.mount_combo.setCurrentIndex(
            max(0, self.mount_combo.findData(fp.mount)))
        self.rail_spin.setValue(fp.rail_offset)
        self._loading = False
        self._reload_pin_list()
        self._validate_bridges()
        self._load_pixmap()
        self._refresh()

    def set_pins(self, pins: list[str]) -> None:
        pins = [str(p) for p in pins]
        if pins == self._pins:
            return
        self._pins = pins
        self._reload_pin_list()
        self._validate_bridges()
        self._refresh()

    def set_image_base_dir(self, d: str) -> None:
        self._base_dir = d or ""
        self._load_pixmap()

    def footprint(self) -> dict:
        w, h = self.width_spin.value(), self.height_spin.value()
        if w <= 0 or h <= 0:
            w = h = 0.0
        pins = set(self._pins)
        pads = {k: [float(v[0]), float(v[1])] for k, v in self._pads.items()
                if k in pins}
        bridges = self._bridges(valid_only=True)
        image = self.image.text().strip()
        spec, pad_specs = self._specs_for_pins()
        mount = self.mount_combo.currentData() or ""
        rail = self.rail_spin.value()
        if not (w or image or pads or bridges or spec or pad_specs or mount
                or rail):
            return {}
        return Footprint(width=w, height=h, image=image, pads=pads,
                         bridges=bridges, spec=spec, pad_specs=pad_specs,
                         mount=mount, rail_offset=rail).to_dict()

    def resolved(self) -> Footprint:
        """Huella efectiva (con tamaño y bornes genéricos donde falten)."""
        w, h = self.width_spin.value(), self.height_spin.value()
        if w <= 0 or h <= 0:
            w = h = 0.0
        pins = set(self._pins)
        fp = Footprint(width=w, height=h, image=self.image.text().strip(),
                       pads={k: v for k, v in self._pads.items() if k in pins},
                       bridges=self._bridges(valid_only=True),
                       mount=self.mount_combo.currentData() or "",
                       rail_offset=self.rail_spin.value())
        fp.spec, fp.pad_specs = self._specs_for_pins()
        return fp.resolved(self._pins)

    def _specs_for_pins(self) -> tuple[dict, dict]:
        """Spec por defecto y excepciones (solo de pines existentes y no
        vacías)."""
        pins = set(self._pins)
        ps = {k: dict(v) for k, v in self._pad_specs.items()
              if k in pins and v}
        return dict(self._spec), ps

    # ----- pines ----------------------------------------------------
    def _reload_pin_list(self) -> None:
        cur = self._current_pin()
        self.pin_list.blockSignals(True)
        self.pin_list.clear()
        for pin in self._pins:
            it = QListWidgetItem(pin)
            it.setData(Qt.UserRole, pin)
            self.pin_list.addItem(it)
        self.pin_list.blockSignals(False)
        self._mark_overrides()
        if cur in self._pins:
            self._select_pin(cur)
        else:
            self.canvas.set_active("")
        self._load_spec_fields()

    def _current_pin(self) -> str:
        it = self.pin_list.currentItem()
        return it.data(Qt.UserRole) if it is not None else ""

    def _select_pin(self, pin: str) -> None:
        if pin not in self._pins:
            return
        self.pin_list.setCurrentRow(self._pins.index(pin))
        self.canvas.set_active(pin)

    def _on_pin_current(self, cur, _prev) -> None:
        self.canvas.set_active(cur.data(Qt.UserRole) if cur is not None else "")
        self._load_spec_fields()
        self._update_status()

    # ----- especificación de bornes ---------------------------------
    def _mark_overrides(self) -> None:
        """Marca con «*» los pines que tienen su propia especificación."""
        for i in range(self.pin_list.count()):
            it = self.pin_list.item(i)
            pin = it.data(Qt.UserRole)
            has = pin in self._pad_specs
            it.setText(f"{pin} *" if has else pin)
            f = it.font()
            f.setBold(has)
            it.setFont(f)

    def _load_spec_fields(self) -> None:
        """Muestra en los campos la spec general o la excepción del pin
        seleccionado (valores efectivos)."""
        pin = self._current_pin()
        has = bool(pin) and pin in self._pad_specs
        self._spec_pin = pin if has else ""
        base = PadSpec.from_dict(self._spec)
        ps = base.merged(PadSpec.from_dict(self._pad_specs[pin])) if has else base
        self._loading = True
        self.override_chk.setEnabled(bool(pin))
        self.override_chk.setChecked(has)
        self.override_chk.setText(
            self.tr("Override for pin {0}").format(pin) if pin
            else self.tr("Override for selected pin"))
        i = self.conn_combo.findData(ps.type)
        self.conn_combo.setCurrentIndex(i if i >= 0 else 0)
        self.awg_from.setCurrentText(ps.awg_from)
        self.awg_to.setCurrentText(ps.awg_to)
        self.stud_combo.setCurrentText(ps.stud)
        self.max_spin.setValue(min(ps.max_entries, self.max_spin.maximum()))
        self._loading = False
        self._update_spec_ui()

    def _update_spec_ui(self) -> None:
        self.stud_combo.setEnabled(self.conn_combo.currentData() == PAD_STUD)
        if self._spec_pin:
            self.spec_scope.setText(
                self.tr("Editing: pin {0} only").format(self._spec_pin))
        else:
            self.spec_scope.setText(self.tr("Editing: all terminals"))

    def _fields_spec(self) -> PadSpec:
        typ = self.conn_combo.currentData() or PAD_ANY
        return PadSpec(type=typ,
                       awg_from=self.awg_from.currentText().strip(),
                       awg_to=self.awg_to.currentText().strip(),
                       stud=(self.stud_combo.currentText().strip()
                             if typ == PAD_STUD else ""),
                       max_entries=self.max_spin.value())

    def _on_spec_edited(self, *_a) -> None:
        if self._loading:
            return
        ps = self._fields_spec()
        if self._spec_pin:
            # la excepción guarda solo lo que difiere de la spec general
            base = PadSpec.from_dict(self._spec).to_dict()
            self._pad_specs[self._spec_pin] = {
                k: v for k, v in ps.to_dict().items() if base.get(k) != v}
        else:
            self._spec = ps.to_dict()
        self._update_spec_ui()
        self.changed.emit()

    def _on_override_toggled(self, checked: bool) -> None:
        if self._loading:
            return
        pin = self._current_pin()
        if not pin:
            return
        if checked:
            self._pad_specs.setdefault(pin, {})
        else:
            self._pad_specs.pop(pin, None)
        self._mark_overrides()
        self._load_spec_fields()
        self.changed.emit()

    def _materialize_pads(self) -> None:
        """Fija la posición actual de todos los bornes, para que al mover
        uno los demás no se redistribuyan."""
        self._pads = {k: list(v) for k, v in self.resolved().pads.items()}

    def _on_pad_placed(self, pin: str, x: float, y: float) -> None:
        self._materialize_pads()
        self._pads[pin] = [x, y]
        # avanza al siguiente pin para colocar en serie
        i = self._pins.index(pin) if pin in self._pins else -1
        if 0 <= i < len(self._pins) - 1:
            self._select_pin(self._pins[i + 1])
        self._refresh()
        self.changed.emit()

    def _on_pad_moved(self, pin: str, x: float, y: float) -> None:
        if self._pads.get(pin) == [x, y]:
            return
        self._materialize_pads()
        self._pads[pin] = [x, y]
        self._refresh()
        self.changed.emit()

    def _auto_layout(self) -> None:
        self._pads = {}
        self._refresh()
        self.changed.emit()

    # ----- tamaño ---------------------------------------------------
    def _on_size_changed(self, _v=None) -> None:
        if self._loading:
            return
        self._refresh()
        self.changed.emit()

    def _on_rail_changed(self, _v=None) -> None:
        if self._loading:
            return
        self._refresh()
        self.changed.emit()

    def _use_generic(self) -> None:
        self._loading = True
        self.width_spin.setValue(0.0)
        self.height_spin.setValue(0.0)
        self._loading = False
        self._refresh()
        self.changed.emit()

    # ----- imagen ---------------------------------------------------
    def _pick_image(self) -> None:
        path = pick_image_file(self)
        if path:
            self.image.setText(path)

    def _on_image_changed(self, _t=None) -> None:
        if self._loading:
            return
        self._load_pixmap()
        self.changed.emit()

    def _load_pixmap(self) -> None:
        path = resolve_image(self.image.text().strip(), self._base_dir)
        pm = QPixmap(path) if path else None
        self.canvas.set_pixmap(pm)

    # ----- puentes --------------------------------------------------
    def _append_bridge_item(self, group: list[str]) -> QListWidgetItem:
        it = QListWidgetItem(", ".join(group))
        it.setFlags(it.flags() | Qt.ItemIsEditable)
        self.bridge_list.addItem(it)
        return it

    def _add_bridge(self) -> None:
        sel = [it.data(Qt.UserRole) for it in self.pin_list.selectedItems()]
        sel = [p for p in self._pins if p in sel]       # orden de la lista
        self.bridge_list.blockSignals(True)
        it = self._append_bridge_item(sel if len(sel) >= 2 else [])
        self.bridge_list.blockSignals(False)
        self.bridge_list.setCurrentItem(it)
        if len(sel) < 2:
            self.bridge_list.editItem(it)
        self._validate_bridges()
        self._refresh()
        self.changed.emit()

    def _remove_bridge(self) -> None:
        for it in self.bridge_list.selectedItems():
            self.bridge_list.takeItem(self.bridge_list.row(it))
        self._refresh()
        self.changed.emit()

    def _on_bridge_edited(self, it: QListWidgetItem) -> None:
        norm = ", ".join(parse_pin_group(it.text()))
        if norm != it.text():
            self.bridge_list.blockSignals(True)
            it.setText(norm)
            self.bridge_list.blockSignals(False)
        self._validate_bridges()
        self._refresh()
        self.changed.emit()

    def _bridges(self, valid_only: bool) -> list[list[str]]:
        pins = set(self._pins)
        out = []
        for i in range(self.bridge_list.count()):
            g = parse_pin_group(self.bridge_list.item(i).text())
            if valid_only:
                g = [p for p in g if p in pins]
            if len(g) >= 2:
                out.append(g)
        return out

    def _validate_bridges(self) -> None:
        """Marca en rojo los grupos con pines inexistentes o incompletos."""
        pins = set(self._pins)
        self.bridge_list.blockSignals(True)
        for i in range(self.bridge_list.count()):
            it = self.bridge_list.item(i)
            g = parse_pin_group(it.text())
            bad = [p for p in g if p not in pins]
            if bad:
                it.setForeground(QColor("#e53935"))
                it.setToolTip(self.tr("Unknown pins: {0}").format(
                    ", ".join(bad)))
            elif len(g) < 2:
                it.setForeground(QColor("#e53935"))
                it.setToolTip(self.tr("A bridge needs at least two pins."))
            else:
                it.setData(Qt.ForegroundRole, None)
                it.setToolTip("")
        self.bridge_list.blockSignals(False)

    # ----- refresco -------------------------------------------------
    def _refresh(self) -> None:
        gw, gh = Footprint.generic_size(len(self._pins))
        txt = self.tr("Generic ({0:g} mm)")
        self.width_spin.setSpecialValueText(txt.format(gw))
        self.height_spin.setSpecialValueText(txt.format(gh))
        fp = self.resolved()
        self.canvas.set_footprint(fp, self._pins)
        self._update_status()

    def _update_status(self, xy: tuple[float, float] | None = None) -> None:
        parts = []
        if xy is not None:
            parts.append(f"x {xy[0]:g}  y {xy[1]:g} mm")
        pin = self._current_pin()
        if pin:
            parts.append(self.tr("Click to place pin {0}").format(pin))
        elif self._pins:
            parts.append(self.tr("Select a pin to place it"))
        if not self._pads:
            parts.append(self.tr("generic layout"))
        self.status.setText("   ·   ".join(parts))

    def _on_cursor(self, x: float, y: float) -> None:
        self._update_status((x, y))
