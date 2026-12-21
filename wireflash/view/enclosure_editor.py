"""Editor de gabinetes de la librería: medidas, dibujo (SVG de Inkscape) y
salidas de cable, que se ponen haciendo clic en el borde del dibujo y se
mueven arrastrándolas a lo largo de él."""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QItemSelectionModel, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ..model.library import ComponentLibrary, EnclosurePart, ENCLOSURE_SIDES
from ..model.svgenclosure import parse_enclosure_svg, strip_port_marks
from ..model.system import GLAND_SIZES

_KINDS = ("gland", "bulkhead")
MARK_R = 7.0


def nearest_edge(w: float, h: float, x: float, y: float):
    """(lado, posición en mm) del borde más cercano a (x, y)."""
    d = {"left": abs(x), "right": abs(w - x), "top": abs(y),
         "bottom": abs(h - y)}
    side = min(d, key=d.get)
    if side in ("top", "bottom"):
        return side, max(0.0, min(w, x))
    return side, max(0.0, min(h, y))


def edge_point(w: float, h: float, side: str, pos: float) -> QPointF:
    return {"top": QPointF(pos, 0), "bottom": QPointF(pos, h),
            "left": QPointF(0, pos), "right": QPointF(w, pos)}[side]


class EdgeMark(QGraphicsEllipseItem):
    """Salida de cable en el borde: se arrastra por el contorno."""

    def __init__(self, editor: "EnclosureEditorDialog", index: int) -> None:
        super().__init__(-MARK_R, -MARK_R, 2 * MARK_R, 2 * MARK_R)
        self.editor = editor
        self.index = index
        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(10)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.editor:
            w, h = self.editor.dims()
            side, pos = nearest_edge(w, h, value.x(), value.y())
            self.editor.mark_moved(self.index, side, pos)
            return edge_point(w, h, side, pos)
        return super().itemChange(change, value)


class EdgePreview(QGraphicsView):
    clicked = Signal(QPointF)
    picked = Signal(int)                   # clic sobre una marca

    def __init__(self, scene) -> None:
        super().__init__(scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setMinimumSize(320, 320)

    def mousePressEvent(self, e):
        self.setFocus(Qt.MouseFocusReason)         # para la tecla Supr
        # la marca puede tener encima su propio nombre
        mark = next((it for it in self.items(e.position().toPoint())
                     if isinstance(it, EdgeMark)), None)
        if e.button() == Qt.LeftButton:
            if mark is not None:
                self.picked.emit(mark.index)
            else:
                self.clicked.emit(self.mapToScene(e.position().toPoint()))
        super().mousePressEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)


class PortRows:
    """Elegir y borrar puertos en los editores de gabinetes y de equipos:
    la marca del dibujo y su fila van juntas; se borra con la ✕ de la fila,
    con Supr o con el botón."""

    current = -1

    def _setup_rows(self, button: QPushButton) -> None:
        self._b_del = button
        button.clicked.connect(lambda: self._remove_port())
        self.view.picked.connect(self._select_port)
        for wdg in (self.view, self.table):
            wdg.installEventFilter(self)
        last = self.table.columnCount() - 1
        self.table.horizontalHeader().setSectionResizeMode(
            last, QHeaderView.Fixed)
        self.table.setColumnWidth(last, 34)
        self.table.cellClicked.connect(lambda r, _c: self._select_port(r))

    def _finish_row(self, i: int) -> None:
        """La ✕ de la fila; tocar cualquier celda la elige."""
        last = self.table.columnCount() - 1
        x = QPushButton("✕")
        x.setAutoDefault(False)
        x.setToolTip(self._b_del.text())
        x.clicked.connect(lambda _=False, i=i: self._remove_port(i))
        self.table.setCellWidget(i, last, x)
        for c in range(last):
            cell = self.table.cellWidget(i, c)
            for wdg in (cell, *cell.findChildren(QWidget)):
                wdg.setProperty("port_row", i)
                wdg.installEventFilter(self)

    def eventFilter(self, obj, ev):
        # escribiendo en una celda, Supr sólo borra texto
        if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Delete \
                and (obj is self.view or obj is self.table
                     and not isinstance(self.focusWidget(),
                                        (QLineEdit, QDoubleSpinBox))):
            self._remove_port()
            return True
        if not self._busy and ev.type() == QEvent.MouseButtonPress:
            i = obj.property("port_row")
            if i is not None:
                self._select_port(i)
        return super().eventFilter(obj, ev)

    def _select_port(self, i: int) -> None:
        self.current = i if 0 <= i < len(self.ports) else -1
        if self.current >= 0:
            # selectRow() le daría el foco a la celda del nombre
            self.table.selectionModel().select(
                self.table.model().index(self.current, 0),
                QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        else:
            self.table.clearSelection()
        self._b_del.setEnabled(self.current >= 0)
        for m in self.scene.items():
            if isinstance(m, EdgeMark):
                if not hasattr(m, "base_pen"):
                    m.base_pen = m.pen()
                m.setPen(QPen(QColor("#d500f9"), 3.0)
                         if m.index == self.current else m.base_pen)

    def _remove_port(self, i: int | None = None) -> None:
        i = self.current if i is None else i
        if not 0 <= i < len(self.ports):
            return
        del self.ports[i]
        # queda elegido el vecino: borrar varios es repetir Supr
        self.current = min(i, len(self.ports) - 1)
        self._load_table()
        self._redraw()


class EnclosureEditorDialog(PortRows, QDialog):
    def __init__(self, libraries: list[ComponentLibrary], parent=None,
                 component: EnclosurePart | None = None,
                 edit_library: ComponentLibrary | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Edit enclosure") if edit_library
                            else self.tr("Enclosure"))
        self.libraries = libraries
        self.component = component
        # con edit_library se edita en su librería; sin ella, ``component``
        # es una copia (duplicar) que se guarda como nueva
        self.editing = edit_library is not None
        self.saved_library: ComponentLibrary | None = None
        self.saved_component: EnclosurePart | None = None
        self._svg_src = ""          # SVG elegido en esta sesión (sin copiar)
        if component is not None and os.path.isabs(component.image or ""):
            self._svg_src = component.image
        self._image = component.image if component else ""
        self._image_base = (os.path.dirname(component.source_path)
                            if component and component.source_path else "")
        self.ports: list[dict] = [dict(p) for p in
                                  (component.ports if component else [])]
        self._busy = False

        lay = QVBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)

        # ---------------------------------------------- datos
        left = QWidget()
        form = QFormLayout(left)
        self.lib_combo = QComboBox()
        builtin = ComponentLibrary.builtin_names()
        for lib in libraries:
            if lib.name not in builtin or (self.editing
                                           and lib is edit_library):
                self.lib_combo.addItem(lib.name, lib)
        if edit_library is not None:
            i = self.lib_combo.findData(edit_library)
            if i >= 0:
                self.lib_combo.setCurrentIndex(i)
            self.lib_combo.setEnabled(False)
        form.addRow(self.tr("Save to"), self.lib_combo)

        c = component
        self.pn = QLineEdit(c.part_number if c else "")
        form.addRow(self.tr("Part number*"), self.pn)
        self.desc = QLineEdit(c.description if c else "")
        form.addRow(self.tr("Description"), self.desc)
        self.manu = QLineEdit(c.manufacturer if c else "")
        form.addRow(self.tr("Manufacturer"), self.manu)
        self.sku = QLineEdit(c.sku if c else "")
        # el SKU no se muestra por ahora: se conserva el que tenía
        self.sku.hide()
        self.cat = QLineEdit(c.category if c else "Gabinetes")
        self.cat.setPlaceholderText(
            self.tr('Use "/" for subcategories: Molex/MicroFit'))
        form.addRow(self.tr("Category"), self.cat)

        def mm(v):
            s = QDoubleSpinBox()
            s.setRange(0, 5000)
            s.setDecimals(1)
            s.setSuffix(" mm")
            s.setValue(v)
            return s
        self.w = mm(c.width if c else 300.0)
        self.h = mm(c.height if c else 400.0)
        self.d = mm(c.depth if c else 0.0)
        self.pw = mm(c.plate_w if c else 0.0)
        self.ph = mm(c.plate_h if c else 0.0)
        form.addRow(self.tr("Width"), self.w)
        form.addRow(self.tr("Height"), self.h)
        form.addRow(self.tr("Depth"), self.d)
        form.addRow(self.tr("Plate width"), self.pw)
        form.addRow(self.tr("Plate height"), self.ph)
        for s in (self.w, self.h):
            s.valueChanged.connect(self._redraw)

        img = QHBoxLayout()
        self.img_label = QLabel(os.path.basename(self._image)
                                or self.tr("(no drawing)"))
        b_svg = QPushButton(self.tr("Import SVG from Inkscape…"))
        b_svg.clicked.connect(self._import_svg)
        img.addWidget(self.img_label, 1)
        img.addWidget(b_svg)
        wrap = QWidget()
        wrap.setLayout(img)
        img.setContentsMargins(0, 0, 0, 0)
        form.addRow(self.tr("Drawing"), wrap)
        help_ = QLabel(self.tr(
            "In Inkscape: page = outer size of the enclosure (Document ▸ "
            "Resize page to drawing), a rectangle labelled “plancha” for the "
            "mounting plate, and circles in a layer “puertos” labelled "
            "“PG1 PG13.5”, “X1 DT04-4P”… for the cable exits."))
        help_.setWordWrap(True)
        help_.setStyleSheet("color: #666;")
        form.addRow(help_)
        left.setMinimumWidth(400)
        split.addWidget(left)

        # ---------------------------------------------- dibujo + puertos
        right = QWidget()
        v = QVBoxLayout(right)
        self.scene = QGraphicsScene(self)
        self.view = EdgePreview(self.scene)
        self.view.clicked.connect(self._click_edge)
        v.addWidget(QLabel(self.tr(
            "Click on the edge to add a cable exit; drag it to move it.")))
        v.addWidget(self.view, 1)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            [self.tr("Name"), self.tr("Type"), self.tr("Part"),
             self.tr("Side"), self.tr("Position (mm)"), ""])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        v.addWidget(self.table)
        row = QHBoxLayout()
        b_del = QPushButton(self.tr("Remove exit"))
        self._setup_rows(b_del)
        row.addStretch(1)
        row.addWidget(b_del)
        v.addLayout(row)
        split.addWidget(right)
        split.setStretchFactor(1, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(1000, 640)
        self._load_table()
        self._redraw()

    # ------------------------------------------------------------ datos
    def dims(self) -> tuple[float, float]:
        return max(1.0, self.w.value()), max(1.0, self.h.value())

    def _art_path(self) -> str:
        if self._svg_src:
            return self._svg_src
        if not self._image:
            return ""
        if os.path.isabs(self._image):
            return self._image
        return os.path.join(self._image_base, self._image)

    # ------------------------------------------------------------ dibujo
    def _redraw(self, *_) -> None:
        if self._busy:
            return
        self.scene.clear()
        w, h = self.dims()
        self.scene.setSceneRect(QRectF(-20, -20, w + 40, h + 40))
        path = self._art_path()
        drawn = False
        if path and os.path.isfile(path):
            if path.lower().endswith(".svg"):
                from PySide6.QtSvgWidgets import QGraphicsSvgItem
                from PySide6.QtSvg import QSvgRenderer
                r = QSvgRenderer(path)
                if r.isValid():
                    it = QGraphicsSvgItem()
                    it.setSharedRenderer(r)
                    self._svg_renderer = r
                    br = it.boundingRect()
                    it.setScale(min(w / max(br.width(), 1e-6),
                                    h / max(br.height(), 1e-6)))
                    self.scene.addItem(it)
                    drawn = True
            else:
                from PySide6.QtGui import QPixmap
                pm = QPixmap(path)
                if not pm.isNull():
                    it = self.scene.addPixmap(pm)
                    it.setScale(min(w / pm.width(), h / pm.height()))
                    drawn = True
        if not drawn:
            r = QGraphicsRectItem(0, 0, w, h)
            r.setBrush(QColor("#c4c3c4"))
            r.setPen(QPen(QColor("#9a999a"), 1.0))
            self.scene.addItem(r)
        pw, ph = self.pw.value(), self.ph.value()
        if pw > 0 and ph > 0:
            pr = QGraphicsRectItem((w - pw) / 2, (h - ph) / 2, pw, ph)
            pr.setPen(QPen(QColor("#1e88e5"), 1.0, Qt.DashLine))
            pr.setBrush(Qt.NoBrush)
            self.scene.addItem(pr)
        for i, p in enumerate(self.ports):
            m = EdgeMark(self, i)
            gl = p.get("kind") == "gland"
            m.setBrush(QBrush(QColor("#f1f1ec" if gl else "#37474f")))
            m.setPen(QPen(QColor("#ff6f00"), 2.0))
            m.setToolTip(f"{p.get('name')} {p.get('part_number')}")
            self._busy = True
            m.setPos(edge_point(w, h, p["side"], p["pos"]))
            self._busy = False
            self.scene.addItem(m)
            t = self.scene.addSimpleText(p.get("name", ""))
            t.setBrush(QColor("#ff6f00"))
            t.setPos(m.pos() + QPointF(MARK_R + 2, -MARK_R - 12))
        self._select_port(self.current)
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

    def mark_moved(self, index: int, side: str, pos: float) -> None:
        if self._busy or index >= len(self.ports):
            return
        self.ports[index]["side"] = side
        self.ports[index]["pos"] = round(pos, 1)
        self._load_row(index)

    def _click_edge(self, pt: QPointF) -> None:
        w, h = self.dims()
        side, pos = nearest_edge(w, h, pt.x(), pt.y())
        edge = edge_point(w, h, side, pos)
        # solo cerca del borde (no en medio del gabinete)
        if (edge - pt).manhattanLength() > max(w, h) * 0.08:
            return
        used = {p["name"] for p in self.ports}
        n = 1
        while f"PG{n}" in used:
            n += 1
        self.ports.append({"name": f"PG{n}", "kind": "gland",
                           "part_number": "PG13.5", "side": side,
                           "pos": round(pos, 1)})
        self._load_table()
        self._redraw()

    # ------------------------------------------------------------ tabla
    def _load_table(self) -> None:
        self._busy = True
        try:
            self.table.setRowCount(len(self.ports))
            for i in range(len(self.ports)):
                self._fill_row(i)
        finally:
            self._busy = False
        self._select_port(self.current)

    def _fill_row(self, i: int) -> None:
        p = self.ports[i]
        name = QLineEdit(p.get("name", ""))
        name.editingFinished.connect(
            lambda i=i, wdg=name: self._set(i, "name", wdg.text().strip()))
        self.table.setCellWidget(i, 0, name)
        kind = QComboBox()
        kind.addItem(self.tr("Cable gland"), "gland")
        kind.addItem(self.tr("Bulkhead connector"), "bulkhead")
        kind.setCurrentIndex(max(0, _KINDS.index(p.get("kind", "gland"))
                                 if p.get("kind") in _KINDS else 0))
        kind.currentIndexChanged.connect(
            lambda _=0, i=i, wdg=kind: self._set(i, "kind", wdg.currentData()))
        self.table.setCellWidget(i, 1, kind)
        part = QComboBox()
        part.setEditable(True)
        if p.get("kind", "gland") == "gland":
            part.addItems(GLAND_SIZES)
        part.setEditText(p.get("part_number", ""))
        part.lineEdit().editingFinished.connect(
            lambda i=i, wdg=part: self._set(i, "part_number",
                                            wdg.currentText().strip()))
        part.activated.connect(
            lambda _=0, i=i, wdg=part: self._set(i, "part_number",
                                                 wdg.currentText().strip()))
        self.table.setCellWidget(i, 2, part)
        side = QComboBox()
        labels = {"top": self.tr("Top"), "bottom": self.tr("Bottom"),
                  "left": self.tr("Left"), "right": self.tr("Right")}
        for s in ENCLOSURE_SIDES:
            side.addItem(labels[s], s)
        side.setCurrentIndex(ENCLOSURE_SIDES.index(p.get("side", "bottom")))
        side.currentIndexChanged.connect(
            lambda _=0, i=i, wdg=side: self._set(i, "side", wdg.currentData()))
        self.table.setCellWidget(i, 3, side)
        pos = QDoubleSpinBox()
        pos.setRange(0, 5000)
        pos.setDecimals(1)
        pos.setValue(float(p.get("pos", 0)))
        pos.valueChanged.connect(
            lambda v, i=i: self._set(i, "pos", round(v, 1)))
        self.table.setCellWidget(i, 4, pos)
        self._finish_row(i)

    def _load_row(self, i: int) -> None:
        self._busy = True
        try:
            self._fill_row(i)
        finally:
            self._busy = False

    def _set(self, i: int, key: str, value) -> None:
        if self._busy or i >= len(self.ports):
            return
        self.ports[i][key] = value
        if key == "kind":
            self.ports[i]["part_number"] = "PG13.5" if value == "gland" else ""
            self._load_row(i)
        self._redraw()

    # ------------------------------------------------------------ SVG
    def _import_svg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Enclosure drawing"), "",
            self.tr("SVG drawing (*.svg)"))
        if not path:
            return
        try:
            data = parse_enclosure_svg(path)
        except Exception as exc:
            QMessageBox.warning(self, self.tr("Drawing"),
                                self.tr("Could not read the SVG:\n{0}")
                                .format(exc))
            return
        self._svg_src = path
        self.img_label.setText(os.path.basename(path))
        self._busy = True
        self.w.setValue(data["width"])
        self.h.setValue(data["height"])
        if data["plate_w"] > 0:
            self.pw.setValue(data["plate_w"])
            self.ph.setValue(data["plate_h"])
        self._busy = False
        if data["ports"]:
            self.ports = data["ports"]
        if not self.pn.text().strip():
            self.pn.setText(os.path.splitext(os.path.basename(path))[0])
        self._load_table()
        self._redraw()
        msg = self.tr("{0}×{1} mm · {2} cable exit(s)").format(
            f"{data['width']:g}", f"{data['height']:g}", len(data["ports"]))
        if "no-units" in data["warnings"]:
            msg += "\n" + self.tr("The page has no units: px at 96 dpi was "
                                  "assumed. Set the document units to mm in "
                                  "Inkscape.")
        QMessageBox.information(self, self.tr("Drawing"), msg)

    # ------------------------------------------------------------ guardar
    def _save(self) -> None:
        pn = self.pn.text().strip()
        lib = self.lib_combo.currentData()
        if not pn:
            QMessageBox.warning(self, self.tr("Enclosure"),
                                self.tr("The part number is required."))
            return
        if lib is None:
            QMessageBox.warning(self, self.tr("Enclosure"), self.tr(
                "There is no library of yours to save it in: create one "
                "first (Library ▸ New library)."))
            return
        if not self.editing and lib.find_enclosure(pn):
            QMessageBox.warning(self, self.tr("Enclosure"), self.tr(
                "“{0}” already exists in {1}.").format(pn, lib.name))
            return
        image = self._image
        if self._svg_src:
            img_dir = os.path.join(lib.directory, "images")
            os.makedirs(img_dir, exist_ok=True)
            from ..model.library import slug
            dst = os.path.join(img_dir, f"enclosure-{slug(pn)}.svg")
            try:
                strip_port_marks(self._svg_src, dst)
            except Exception:
                import shutil
                shutil.copyfile(self._svg_src, dst)
            image = os.path.join("images", os.path.basename(dst))
        e = EnclosurePart(
            part_number=pn, sku=self.sku.text().strip(),
            manufacturer=self.manu.text().strip(),
            description=self.desc.text().strip(),
            category=self.cat.text().strip() or "Gabinetes", image=image,
            width=self.w.value(), height=self.h.value(),
            depth=self.d.value(), plate_w=self.pw.value(),
            plate_h=self.ph.value(), ports=[dict(p) for p in self.ports],
            params=dict(self.component.params) if self.component else {},
            field_labels=(dict(self.component.field_labels)
                          if self.component else {}))
        if self.editing:
            lib.update_component(self.component, e)
        else:
            lib.add_enclosure(e)
        e.library = lib.name
        self.saved_library, self.saved_component = lib, e
        self.accept()
