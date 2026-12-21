"""Editor de equipos de campo de la librería: su imagen (SVG, PNG, JPG…),
puesta a escala real, y sus conectores en el borde del cuerpo."""

from __future__ import annotations

import math
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ..model.deviceimage import WHOLE, clean_crop, move_ports
from ..model.library import ComponentLibrary, DevicePart, ENCLOSURE_SIDES
from ..model.svgenclosure import parse_enclosure_svg, strip_port_marks
from ..model.system import PLACEHOLDER_PN, is_placeholder
from .connside import DEVICE, draw_side
from .deviceart import content_crop, image_size, load_image, rendered
from .enclosure_editor import (PortRows, edge_point, EdgeMark, nearest_edge,
                               EdgePreview)
from .systemscene import side_vec, conn_len, spec_for

IMAGE_FILTER = "*.svg *.png *.jpg *.jpeg *.webp *.bmp"
PLUG_HALF = 18.0           # mm: medio ancho del conector para el clic
DEFAULT_SIDE = 150.0       # mm: lado mayor mientras no se fija la escala


class _Plug(QGraphicsItem):
    """El conector del puerto, de lado y a escala, para ver si calza con el
    de la imagen."""

    def __init__(self, pn: str, side: str, at: QPointF) -> None:
        super().__init__()
        self.pn, self.v = pn, side_vec(side)
        self.setPos(at)
        self.setZValue(5)

    def boundingRect(self) -> QRectF:
        r = conn_len(self.pn, DEVICE) + 60
        return QRectF(-r, -r, 2 * r, 2 * r)

    def shape(self) -> QPainterPath:
        return QPainterPath()              # no estorba a los clics

    def paint(self, p, opt, widget=None):
        vx, vy = self.v
        ld = conn_len(self.pn, DEVICE)
        ph = not self.pn or is_placeholder(self.pn)
        draw_side(p, QPointF(vx * ld, vy * ld), (-vx, -vy),
                  spec_for(self.pn), self.pn, ph, length=ld, role=DEVICE,
                  flip=vx >= 0)


class DeviceEditorDialog(PortRows, QDialog):
    """``pick_connector(actual, título) -> PN o None`` abre el selector
    visual de conectores."""

    def __init__(self, libraries: list[ComponentLibrary], parent=None,
                 component: DevicePart | None = None,
                 edit_library: ComponentLibrary | None = None,
                 pick_connector=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Edit field device") if edit_library
                            else self.tr("Field device"))
        self.component = component
        self.editing = edit_library is not None
        self.pick_connector = pick_connector
        self.saved_library: ComponentLibrary | None = None
        self.saved_component: DevicePart | None = None
        self.ports: list[dict] = [dict(p) for p in
                                  (component.ports if component else [])]
        self.crop = clean_crop(component.crop if component else None)
        self._path = component.image_abs() if component else ""
        self._new_image = bool(component and component.image
                               and os.path.isabs(component.image))
        self._art = load_image(self._path)
        # ¿ya se sabe a qué escala está la imagen?
        self.scaled = component is not None
        self._busy = False
        self._tool = ""                    # "measure" o "crop"
        self._first: QPointF | None = None

        lay = QVBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)
        split.addWidget(self._build_form(libraries, edit_library))
        split.addWidget(self._build_drawing())
        split.setStretchFactor(1, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        # Intro en un campo no debe guardar ni abrir la imagen
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.resize(1150, 720)
        self._load_table()
        self._update_scale_note()
        self._redraw()

    # ------------------------------------------------------------ ventana
    def _build_form(self, libraries, edit_library) -> QWidget:
        left = QWidget()
        form = QFormLayout(left)
        self.lib_combo = QComboBox()
        builtin = ComponentLibrary.builtin_names()
        for lib in libraries:
            if lib.name not in builtin or lib is edit_library:
                self.lib_combo.addItem(lib.name, lib)
        if edit_library is not None:
            self.lib_combo.setCurrentIndex(
                max(0, self.lib_combo.findData(edit_library)))
            self.lib_combo.setEnabled(False)
        form.addRow(self.tr("Save to"), self.lib_combo)
        c = self.component
        self.pn = QLineEdit(c.part_number if c else "")
        form.addRow(self.tr("Part number*"), self.pn)
        self.manu = QLineEdit(c.manufacturer if c else "")
        form.addRow(self.tr("Manufacturer"), self.manu)
        self.desc = QLineEdit(c.description if c else "")
        form.addRow(self.tr("Description"), self.desc)
        self.cat = QLineEdit(c.category if c else DevicePart.category)
        form.addRow(self.tr("Category"), self.cat)

        def title(text):
            lb = QLabel(f"<b>{text}</b>")
            form.addRow(lb)
        title(self.tr("1. Image"))
        self.b_image = QPushButton(self.tr("Import image (SVG, PNG, JPG)…"))
        self.b_image.clicked.connect(self._import_image)
        form.addRow(self.b_image)
        self.img_label = QLabel(os.path.basename(self._path)
                                or self.tr("(no drawing)"))
        form.addRow(self.img_label)
        title(self.tr("2. Body of the device"))
        row = QHBoxLayout()
        self.b_trim = QPushButton(self.tr("Trim margins"))
        self.b_trim.setToolTip(self.tr(
            "Finds the edges of the drawing and leaves out the blank margin"))
        self.b_trim.clicked.connect(self._trim)
        self.b_crop = QPushButton(self.tr("Mark body…"))
        self.b_crop.setCheckable(True)
        self.b_crop.setToolTip(self.tr(
            "Click two opposite corners of the body, without its connectors"))
        self.b_crop.clicked.connect(lambda on: self._set_tool("crop", on))
        self.b_whole = QPushButton(self.tr("Whole image"))
        self.b_whole.clicked.connect(lambda: self._apply_crop(WHOLE))
        for b in (self.b_trim, self.b_crop, self.b_whole):
            row.addWidget(b)
        form.addRow(row)
        title(self.tr("3. Real size"))
        self.b_measure = QPushButton(self.tr("Measure on the image…"))
        self.b_measure.setCheckable(True)
        self.b_measure.setToolTip(self.tr(
            "Click two points whose real distance you know (two mounting "
            "holes, the width…) and type it"))
        self.b_measure.clicked.connect(
            lambda on: self._set_tool("measure", on))
        form.addRow(self.b_measure)

        def mm(v):
            s = QDoubleSpinBox()
            s.setRange(1, 5000)
            s.setDecimals(1)
            s.setSuffix(" mm")
            s.setKeyboardTracking(False)
            s.setValue(v)
            return s
        self.w = mm(c.width if c and c.width else DEFAULT_SIDE)
        self.h = mm(c.height if c and c.height else 100.0)
        self.keep = QCheckBox(self.tr("Keep the proportions of the image"))
        self.keep.setChecked(True)
        if c and self._art is not None:
            # unas medidas que no siguen a la imagen se respetan
            self.keep.setChecked(abs(self._ratio() * self.h.value()
                                     - self.w.value()) < 1.5)
        form.addRow(self.tr("Body width"), self.w)
        form.addRow(self.tr("Body height"), self.h)
        form.addRow(self.keep)
        self._size = (self.w.value(), self.h.value())
        self.w.valueChanged.connect(lambda v: self._size_typed(0, v))
        self.h.valueChanged.connect(lambda v: self._size_typed(1, v))
        self.keep.toggled.connect(
            lambda on: on and self._size_typed(0, self.w.value()))
        self.note = QLabel()
        self.note.setWordWrap(True)
        form.addRow(self.note)
        left.setMinimumWidth(380)
        return left

    def _build_drawing(self) -> QWidget:
        right = QWidget()
        v = QVBoxLayout(right)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        self.scene = QGraphicsScene(self)
        self.view = EdgePreview(self.scene)
        self.view.clicked.connect(self._clicked)
        v.addWidget(self.view, 1)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [self.tr("Name"), self.tr("Connector of the device"),
             self.tr("Side"), self.tr("Position (mm)"), ""])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.setMaximumHeight(210)
        v.addWidget(self.table)
        row = QHBoxLayout()
        row.addStretch(1)
        b_del = QPushButton(self.tr("Remove connector"))
        self._setup_rows(b_del)
        row.addWidget(b_del)
        v.addLayout(row)
        return right

    # ------------------------------------------------------------ medidas
    def dims(self) -> tuple[float, float]:
        return max(1.0, self.w.value()), max(1.0, self.h.value())

    def _ratio(self) -> float:
        """Ancho / alto del cuerpo según la imagen."""
        iw, ih = image_size(self._art)
        return (iw * self.crop[2]) / (ih * self.crop[3])

    def _resize(self, w: float, h: float, crop=None) -> None:
        """Nuevas medidas (y recorte) del cuerpo; los conectores siguen
        sobre el mismo punto de la imagen."""
        old = (*self.crop, *self._size)
        self.crop = clean_crop(crop) if crop is not None else self.crop
        self._busy = True
        self.w.setValue(w)
        self.h.setValue(h)
        self._busy = False
        self._size = self.dims()
        move_ports(self.ports, old, (*self.crop, *self._size))
        self._load_table()
        self._update_scale_note()
        self._redraw()

    def _size_typed(self, axis: int, v: float) -> None:
        if self._busy:
            return
        w, h = self.dims()
        if self._art is not None and self.keep.isChecked():
            k = self._ratio()
            w, h = (v, v / k) if axis == 0 else (v * k, v)
        self.scaled = True
        self._resize(w, h)

    def _apply_crop(self, crop) -> None:
        """Otro recorte, a la misma escala."""
        if self._art is None:
            return
        crop = clean_crop(crop)
        w, h = self.dims()
        self._resize(w * crop[2] / self.crop[2], h * crop[3] / self.crop[3],
                     crop)

    def _trim(self) -> None:
        if self._art is not None:
            self._apply_crop(content_crop(self._art))

    def _update_scale_note(self) -> None:
        if self._art is None:
            text, color = self.tr(
                "Without an image it is drawn as a dark box of that size."), \
                "#666666"
        elif self.scaled:
            text, color = self.tr("Scale set: {0} × {1} mm.").format(
                f"{self.w.value():g}", f"{self.h.value():g}"), "#2e7d32"
        else:
            text, color = self.tr(
                "Scale not set yet: type the real width or height, or "
                "measure on the image."), "#c62828"
        self.note.setText(text)
        self.note.setStyleSheet(f"color: {color};")
        for b in (self.b_trim, self.b_crop, self.b_whole, self.b_measure,
                  self.keep):
            b.setEnabled(self._art is not None)

    # ------------------------------------------------------------ dibujo
    def _image_rect(self) -> QRectF:
        """La imagen entera, en mm, con el cuerpo en (0, 0)."""
        w, h = self.dims()
        x, y, cw, ch = self.crop
        return QRectF(-x * w / cw, -y * h / ch, w / cw, h / ch)

    def _redraw(self, *_) -> None:
        if self._busy:
            return
        self.scene.clear()
        w, h = self.dims()
        body = QRectF(0, 0, w, h)
        area = body
        if self._art is not None:
            full = self._image_rect()
            area = area.united(full)
            if not hasattr(self, "_pm") or self._pm[0] is not self._art:
                from PySide6.QtGui import QPixmap
                self._pm = (self._art, QPixmap.fromImage(
                    rendered(self._art, 1600)))
            pm = self._pm[1]
            it = self.scene.addPixmap(pm)
            it.setTransformationMode(Qt.SmoothTransformation)
            from PySide6.QtGui import QTransform
            it.setTransform(QTransform.fromScale(
                full.width() / pm.width(), full.height() / pm.height()))
            it.setPos(full.topLeft())
            # lo que queda fuera del cuerpo, atenuado
            out = QPainterPath()
            out.addRect(full)
            hole = QPainterPath()
            hole.addRect(body)
            veil = self.scene.addPath(out.subtracted(hole), QPen(Qt.NoPen),
                                      QBrush(QColor(255, 255, 255, 170)))
            veil.setZValue(1)
        else:
            r = QGraphicsRectItem(body)
            r.setBrush(QColor("#474747"))
            r.setPen(QPen(QColor("#111111"), 0))
            self.scene.addItem(r)
        pen = QPen(QColor("#1e88e5"), 2, Qt.DashLine)
        pen.setCosmetic(True)
        self.scene.addRect(body, pen).setZValue(2)
        reach = 10.0
        unit = max(w, h) / 100.0           # marcas legibles a toda escala
        for i, port in enumerate(self.ports):
            pn = port.get("part_number", "")
            at = edge_point(w, h, port["side"], port["pos"])
            self.scene.addItem(_Plug(pn, port["side"], at))
            reach = max(reach, conn_len(pn, DEVICE) + 5)
            m = EdgeMark(self, i)
            m.setScale(unit / 5.0)
            m.setBrush(QBrush(QColor("#ff6f00")))
            m.setPen(QPen(QColor("#ffffff"), 1.5))
            m.setToolTip(f"{port.get('name')} {pn}")
            self._busy = True
            m.setPos(at)
            self._busy = False
            self.scene.addItem(m)
            t = self.scene.addSimpleText(port.get("name", ""))
            t.setBrush(QColor("#b71c1c"))
            t.setScale(unit / 3.0)
            t.setZValue(11)
            vx, vy = side_vec(port["side"])
            t.setPos(at + QPointF(unit * (2 - 10 * max(vx, 0)),
                                  unit * (2 if vy < 0 else -7)))
        if self._first is not None:
            c = QPen(QColor("#d500f9"), 2)
            c.setCosmetic(True)
            x, y = self._first.x(), self._first.y()
            self.scene.addLine(x - 2 * unit, y, x + 2 * unit, y, c)
            self.scene.addLine(x, y - 2 * unit, x, y + 2 * unit, c)
        self._select_port(self.current)
        self.scene.setSceneRect(area.adjusted(-reach, -reach, reach, reach))
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)
        self.hint.setText({
            "measure": self.tr("Click two points whose real distance you "
                               "know."),
            "crop": self.tr("Click two opposite corners of the body, "
                            "without its connectors."),
        }.get(self._tool, self.tr(
            "4. Click on the blue edge to add a connector; drag its mark to "
            "move it and press Delete to remove it.")))

    def mark_moved(self, index: int, side: str, pos: float) -> None:
        if self._busy or index >= len(self.ports):
            return
        self.ports[index]["side"] = side
        self.ports[index]["pos"] = round(pos, 1)
        self._load_table()

    # ------------------------------------------------------------ clics
    def _set_tool(self, tool: str, on: bool = True) -> None:
        self._tool = tool if on else ""
        self._first = None
        self.b_crop.setChecked(self._tool == "crop")
        self.b_measure.setChecked(self._tool == "measure")
        self._redraw()

    def _clicked(self, pt: QPointF) -> None:
        if not self._tool:
            hit = self._port_at(pt)
            if hit >= 0:
                self._select_port(hit)
            else:
                self._add_port(pt)
            return
        if self._first is None:
            self._first = pt
            self._redraw()
            return
        a, tool = self._first, self._tool
        self._set_tool("", False)
        if tool == "crop":
            full = self._image_rect()
            r = QRectF(a, pt).normalized().intersected(full)
            if r.width() < 1 or r.height() < 1:
                return
            self._apply_crop(((r.x() - full.x()) / full.width(),
                              (r.y() - full.y()) / full.height(),
                              r.width() / full.width(),
                              r.height() / full.height()))
            return
        d = math.hypot(pt.x() - a.x(), pt.y() - a.y())
        if d < 1e-6:
            return
        real, ok = QInputDialog.getDouble(
            self, self.tr("Real size"),
            self.tr("Real distance between the two points (mm):"),
            round(d, 1), 0.1, 10000.0, 2)
        if ok:
            self.set_distance(d, real)

    def set_distance(self, drawn: float, real: float) -> None:
        """Lo que ahora mide ``drawn`` en el dibujo mide ``real`` mm."""
        k = real / drawn
        w, h = self.dims()
        self.scaled = True
        self._resize(w * k, h * k)

    def _port_at(self, pt: QPointF) -> int:
        """El puerto cuyo conector dibujado está bajo ``pt``, o -1. Así un
        clic encima lo elige en vez de agregar otro."""
        w, h = self.dims()
        best, near = -1, PLUG_HALF
        for i, p in enumerate(self.ports):
            vx, vy = side_vec(p["side"])
            d = pt - edge_point(w, h, p["side"], p["pos"])
            out = d.x() * vx + d.y() * vy
            across = abs(d.x() * vy - d.y() * vx)
            if max(w, h) / 50 < out <= conn_len(p["part_number"], DEVICE) \
                    and across < near:
                best, near = i, across
        return best

    def _add_port(self, pt: QPointF) -> None:
        w, h = self.dims()
        side, pos = nearest_edge(w, h, pt.x(), pt.y())
        edge = edge_point(w, h, side, pos)
        if (edge - pt).manhattanLength() > max(w, h) * 0.08:
            return
        used = {p["name"] for p in self.ports}
        n = 1
        while f"J{n}" in used:
            n += 1
        # el siguiente suele llevar el mismo conector
        last = self.ports[-1]["part_number"] if self.ports else PLACEHOLDER_PN
        self.ports.append({"name": f"J{n}", "kind": "connector",
                           "part_number": last, "side": side,
                           "pos": round(pos, 1)})
        self.current = len(self.ports) - 1
        self._load_table()
        self._redraw()

    # ------------------------------------------------------------ tabla
    def _load_table(self) -> None:
        self._busy = True
        try:
            self.table.setRowCount(len(self.ports))
            for i, p in enumerate(self.ports):
                self._fill_row(i, p)
        finally:
            self._busy = False
        self._select_port(self.current)

    def _fill_row(self, i: int, p: dict) -> None:
        name = QLineEdit(p.get("name", ""))
        name.editingFinished.connect(
            lambda i=i, wdg=name: self._rename(i, wdg))
        self.table.setCellWidget(i, 0, name)
        pn = p.get("part_number", "")
        pick = QPushButton(self.tr("Choose connector…")
                           if not pn or is_placeholder(pn) else pn)
        pick.setAutoDefault(False)
        pick.clicked.connect(lambda _=False, i=i: self._pick(i))
        self.table.setCellWidget(i, 1, pick)
        side = QComboBox()
        labels = {"top": self.tr("Top"), "bottom": self.tr("Bottom"),
                  "left": self.tr("Left"), "right": self.tr("Right")}
        for s in ENCLOSURE_SIDES:
            side.addItem(labels[s], s)
        side.setCurrentIndex(ENCLOSURE_SIDES.index(p.get("side", "bottom")))
        side.currentIndexChanged.connect(
            lambda _=0, i=i, wdg=side: self._set(i, "side",
                                                 wdg.currentData()))
        self.table.setCellWidget(i, 2, side)
        pos = QDoubleSpinBox()
        pos.setRange(0, 5000)
        pos.setDecimals(1)
        pos.setKeyboardTracking(False)
        pos.setValue(float(p.get("pos", 0)))
        pos.valueChanged.connect(
            lambda v, i=i: self._set(i, "pos", round(v, 1)))
        self.table.setCellWidget(i, 3, pos)
        self._finish_row(i)

    def _rename(self, i: int, wdg) -> None:
        """Dos conectores no pueden llamarse igual."""
        if i >= len(self.ports):
            return
        text = wdg.text().strip()
        if not text or any(p["name"] == text for k, p in
                           enumerate(self.ports) if k != i):
            wdg.setText(self.ports[i]["name"])
            return
        self._set(i, "name", text)

    def _pick(self, i: int) -> None:
        if self.pick_connector is None:
            return
        cur = self.ports[i].get("part_number", "")
        pn = self.pick_connector(
            "" if is_placeholder(cur) else cur,
            self.tr("Connector {0} of the device").format(
                self.ports[i]["name"]))
        if pn is None:
            return
        self.ports[i]["part_number"] = pn or PLACEHOLDER_PN
        self._load_table()
        self._redraw()

    def _set(self, i: int, key: str, value) -> None:
        if self._busy or i >= len(self.ports):
            return
        p = self.ports[i]
        p[key] = value
        w, h = self.dims()
        p["pos"] = min(p["pos"], w if p["side"] in ("top", "bottom") else h)
        self._redraw()

    # ------------------------------------------------------------ imagen
    def _import_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Image of the device"), "",
            self.tr("Images") + f" ({IMAGE_FILTER})")
        if path:
            self.load(path)

    def load(self, path: str) -> bool:
        """Pone otra imagen. Un SVG con medidas (mm, cm, in) ya trae su
        escala; lo demás hay que escalarlo."""
        art = load_image(path)
        if art is None:
            QMessageBox.warning(self, self.tr("Field device"), self.tr(
                "Could not read the image:\n{0}").format(path))
            return False
        self._art, self._path, self._new_image = art, path, True
        self.img_label.setText(os.path.basename(path))
        self.crop = WHOLE
        iw, ih = image_size(art)
        size, ports = None, []
        if path.lower().endswith(".svg"):
            try:
                data = parse_enclosure_svg(path)
            except Exception:
                data = None
            if data:
                ports = [{**p, "kind": "connector",
                          "part_number": p["part_number"]
                          if p["kind"] != "gland" else PLACEHOLDER_PN}
                         for p in data["ports"]]
                if _real_units(path):
                    size = data["width"], data["height"]
        if size is not None:
            self.scaled = True
            w, h = size
        elif self.scaled:
            # ya tenía medidas: la imagen nueva toma el mismo ancho
            w = self.w.value()
            h = w * ih / iw
        else:
            k = DEFAULT_SIDE / max(iw, ih)
            w, h = iw * k, ih * k
        if ports:
            # vienen medidos en la página del SVG
            self.ports = ports
            self._size = (data["width"], data["height"])
        if not self.pn.text().strip():
            self.pn.setText(os.path.splitext(os.path.basename(path))[0])
        self._resize(w, h)
        return True

    # ------------------------------------------------------------ guardar
    def _warn(self, text: str) -> None:
        QMessageBox.warning(self, self.tr("Field device"), text)

    def _save(self) -> None:
        pn = self.pn.text().strip()
        lib = self.lib_combo.currentData()
        if not pn:
            self._warn(self.tr("The part number is required."))
            return
        if lib is None:
            self._warn(self.tr(
                "There is no library of yours to save it in: create one "
                "first (Library ▸ New library)."))
            return
        other = lib.find_device(pn)
        if other is not None and other is not (self.component
                                               if self.editing else None):
            self._warn(self.tr("“{0}” already exists in {1}.").format(
                pn, lib.name))
            return
        if self._art is not None and not self.scaled and \
                QMessageBox.question(
                    self, self.tr("Field device"), self.tr(
                        "The scale of the image is not set: it would measure "
                        "{0} × {1} mm. Save it like that?").format(
                            f"{self.w.value():g}", f"{self.h.value():g}")
                ) != QMessageBox.Yes:
            return
        image = self.component.image if self.component else ""
        if self._new_image:
            image = self._copy_image(lib, pn)
        c = self.component
        e = DevicePart(
            part_number=pn, sku=c.sku if c else "",
            manufacturer=self.manu.text().strip(),
            description=self.desc.text().strip(),
            category=self.cat.text().strip() or DevicePart.category,
            image=image, width=self.w.value(), height=self.h.value(),
            depth=c.depth if c else 0.0,
            ports=[dict(p) for p in self.ports],
            crop=[] if self.crop == WHOLE else list(self.crop),
            params=dict(c.params) if c else {},
            field_labels=dict(c.field_labels) if c else {})
        if self.editing:
            lib.update_component(c, e)
        else:
            lib.add_device(e)
        e.library = lib.name
        self.saved_library, self.saved_component = lib, e
        self.accept()

    def _copy_image(self, lib, pn: str) -> str:
        """Copia la imagen a la librería y devuelve su ruta relativa."""
        import shutil
        from ..model.library import slug
        img_dir = os.path.join(lib.directory, "images")
        os.makedirs(img_dir, exist_ok=True)
        ext = os.path.splitext(self._path)[1].lower() or ".png"
        dst = os.path.join(img_dir, f"device-{slug(pn)}{ext}")
        if os.path.abspath(dst) != os.path.abspath(self._path):
            try:
                if ext != ".svg":
                    raise ValueError
                strip_port_marks(self._path, dst)
            except Exception:
                shutil.copyfile(self._path, dst)
        return os.path.join("images", os.path.basename(dst))


def _real_units(path: str) -> bool:
    """¿El SVG dice su tamaño en unidades de longitud (no en píxeles)?"""
    import re
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return False
    return all(re.search(r"\d\s*(mm|cm|in)\s*$", root.get(k) or "", re.I)
               for k in ("width", "height"))
