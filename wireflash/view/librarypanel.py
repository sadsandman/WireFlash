"""Selector visual de la librería: tipo, librería y categoría en listas
desplegables, buscador y una grilla de miniaturas (cara y perfil del
conector, corte del cable con sus colores, dibujo del gabinete…). Cada
pieza se arrastra al lienzo o se coloca con doble clic."""

from __future__ import annotations

import math
import os
import re
import time

from PySide6.QtCore import (QByteArray, QCoreApplication, QMimeData, QPointF,
                            QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QDrag, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

from . import favorites
from ..model import fields
from ..model.harness import color_hex
from ..model.compat import (MOUNT_CABLE, MOUNT_PANEL, MOUNT_SURFACE,
                            mount_class)
from ..model.library import BUILTIN_PANEL_DEVICES, connectors_for_backshell
from .connface import draw_face, face_of, face_rect
from .connside import side_pixmap
from .conntype import type_label

MIME = "application/x-rh-part"
_COMP_ROLE = Qt.UserRole + 1
_SPEC_ROLE = Qt.UserRole + 2
_LIB_ROLE = Qt.UserRole + 3
_KIND_ROLE = Qt.UserRole + 5
_USES_ROLE = Qt.UserRole + 6

# tipos que muestra el selector: (clave, texto, atributo de la librería)
KINDS = (
    ("connector", QCoreApplication.translate("LibraryPanel",
                                             "Cable connectors (aerial)")),
    ("panel_conn", QCoreApplication.translate("LibraryPanel",
                                              "Panel connectors")),
    ("surface_conn", QCoreApplication.translate(
        "LibraryPanel", "Surface-mounted connectors (fixed)")),
    ("cable", QCoreApplication.translate("LibraryPanel", "Cables")),
    ("enclosure", QCoreApplication.translate("LibraryPanel", "Enclosures")),
    ("fielddevice", QCoreApplication.translate("LibraryPanel",
                                               "Field devices")),
    ("panel", QCoreApplication.translate("LibraryPanel", "Panel devices")),
    ("terminal", QCoreApplication.translate("LibraryPanel", "Terminals")),
    ("backshell", QCoreApplication.translate("LibraryPanel", "Backshells")),
)


_CONN_KINDS = {"connector": MOUNT_CABLE, "panel_conn": MOUNT_PANEL,
               "surface_conn": MOUNT_SURFACE}


def _parts(lib, kind: str) -> list:
    if kind in _CONN_KINDS:
        # aéreos (en un cable), de panel (en la pared de una caja) y de
        # superficie (fijos, con caja propia)
        if lib.name == BUILTIN_PANEL_DEVICES:
            return []
        return [c for c in lib.connectors
                if mount_class(c) == _CONN_KINDS[kind]]
    if kind == "panel":
        # equipos de la plancha: los de su librería y los que traen huella
        return [c for c in lib.connectors
                if lib.name == BUILTIN_PANEL_DEVICES
                or (getattr(c, "footprint", None) or {}).get("width")]
    if kind == "cable":
        return list(lib.cables)
    if kind == "enclosure":
        return list(getattr(lib, "enclosures", []))
    if kind == "fielddevice":
        return list(getattr(lib, "devices", []))
    if kind == "terminal":
        return list(lib.terminals)
    if kind == "backshell":
        return list(getattr(lib, "backshells", []))
    return []


def _drag_kind(kind: str) -> str:
    return "connector" if kind in ("panel", "panel_conn",
                                   "surface_conn") else kind


def kind_of_connector(comp) -> str:
    """En qué tipo del selector está un conector."""
    return {v: k for k, v in _CONN_KINDS.items()}[mount_class(comp)]


# ------------------------------------------------------------ miniaturas
def _photo(comp) -> QPixmap | None:
    try:
        path = comp.image_abs()
    except Exception:
        path = ""
    if not path or not os.path.isfile(path):
        return None
    if path.lower().endswith(".svg"):
        from PySide6.QtSvg import QSvgRenderer
        r = QSvgRenderer(path)
        if not r.isValid():
            return None
        size = r.defaultSize()
        pm = QPixmap(max(1, size.width()), max(1, size.height()))
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        r.render(p)
        p.end()
        return pm
    pm = QPixmap(path)
    return None if pm.isNull() else pm


def _fit(p: QPainter, pm: QPixmap, area: QRectF) -> None:
    k = min(area.width() / pm.width(), area.height() / pm.height())
    w, h = pm.width() * k, pm.height() * k
    p.drawPixmap(QRectF(area.center().x() - w / 2,
                        area.center().y() - h / 2, w, h), pm,
                 QRectF(pm.rect()))


def _connector_thumb(p: QPainter, comp, s: float) -> None:
    """Cara de frente (con sus pines) arriba y el perfil abajo."""
    spec = face_of(comp)
    r = s * 0.27
    rect = face_rect(spec, r)
    k = min(1.0, (s * 0.62) / max(rect.width(), rect.height(), 1.0))
    p.save()
    p.translate(s / 2, s * 0.36)
    p.scale(k, k)
    draw_face(p, QPointF(0, 0), r, spec)
    p.restore()
    side = side_pixmap(spec, comp.part_number, w=int(s * 0.8),
                       h=int(s * 0.24), ratio=2.0)
    p.drawPixmap(QRectF(s * 0.1, s * 0.72, s * 0.8, s * 0.24), side,
                 QRectF(side.rect()))


def _cable_thumb(p: QPainter, comp, s: float) -> None:
    """Corte del cable: la cubierta y un círculo por conductor."""
    cols = comp.conductor_colors or ["BK"]
    n = len(cols)
    R = s * 0.40
    c = QPointF(s / 2, s / 2)
    p.setPen(QPen(QColor("#263238"), 1.2))
    p.setBrush(QColor("#455a64"))
    p.drawEllipse(c, R, R)
    if n == 1:
        rr, ring = R * 0.55, 0.0
    else:
        rr = min(R * 0.42, R * math.sin(math.pi / n) / (1 + math.sin(
            math.pi / n)) * 0.95)
        ring = R - rr - R * 0.08
    for i, code in enumerate(cols):
        a = -math.pi / 2 + 2 * math.pi * i / n
        pt = QPointF(c.x() + ring * math.cos(a), c.y() + ring * math.sin(a))
        col = QColor(color_hex(str(code), "#9e9e9e"))
        p.setPen(QPen(QColor("#111111"), 0.8))
        p.setBrush(col)
        p.drawEllipse(pt, rr, rr)
        p.setBrush(QColor("#b87333"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(pt, rr * 0.45, rr * 0.45)


def _enclosure_thumb(p: QPainter, comp, s: float) -> None:
    w = max(comp.width, 1.0)
    h = max(comp.height, 1.0)
    k = (s * 0.84) / max(w, h)
    bw, bh = w * k, h * k
    area = QRectF((s - bw) / 2, (s - bh) / 2, bw, bh)
    pm = _photo(comp)
    if pm is not None:
        _fit(p, pm, area)
    else:
        p.setPen(QPen(QColor("#9a999a"), 1.0))
        p.setBrush(QColor("#c4c3c4"))
        p.drawRoundedRect(area, 2, 2)
        if comp.plate_w and comp.plate_h:
            pw, ph = comp.plate_w * k, comp.plate_h * k
            p.setPen(QPen(QColor("#8d8c8d"), 0.8, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(area.center().x() - pw / 2,
                              area.center().y() - ph / 2, pw, ph))
    # salidas de cable
    for port in comp.ports:
        side, pos = port.get("side"), float(port.get("pos", 0)) * k
        pt = {"top": QPointF(area.left() + pos, area.top()),
              "bottom": QPointF(area.left() + pos, area.bottom()),
              "left": QPointF(area.left(), area.top() + pos),
              "right": QPointF(area.right(), area.top() + pos)}.get(side)
        if pt is None:
            continue
        gl = port.get("kind") == "gland"
        p.setPen(QPen(QColor("#ff6f00"), 1.2))
        p.setBrush(QColor("#f1f1ec" if gl else "#37474f"))
        p.drawEllipse(pt, s * 0.035, s * 0.035)


def _device_thumb(p: QPainter, comp, s: float) -> None:
    from .deviceart import device_art, paint_whole
    w, h = max(comp.width, 1.0), max(comp.height, 1.0)
    k = (s * 0.84) / max(w, h)
    area = QRectF((s - w * k) / 2, (s - h * k) / 2, w * k, h * k)
    art = device_art(comp)
    if art is not None:
        paint_whole(p, art, area)
        return
    p.setPen(QPen(QColor("#111111"), 1.0))
    p.setBrush(QColor("#474747"))
    p.drawRoundedRect(area, 4, 4)


def _panel_thumb(p: QPainter, comp, s: float) -> None:
    pm = _photo(comp)
    fp = getattr(comp, "footprint", None) or {}
    w = float(fp.get("width") or 0) or 30.0
    h = float(fp.get("height") or 0) or 50.0
    k = (s * 0.84) / max(w, h)
    area = QRectF((s - w * k) / 2, (s - h * k) / 2, w * k, h * k)
    if pm is not None:
        _fit(p, pm, area)
        return
    p.setPen(QPen(QColor("#546e7a"), 1.0))
    p.setBrush(QColor("#cfd8dc"))
    p.drawRoundedRect(area, 3, 3)
    pins = len(getattr(comp, "pins", []) or []) or 2
    top = (pins + 1) // 2
    for row, cnt in ((area.top() + area.height() * 0.12, top),
                     (area.bottom() - area.height() * 0.12, pins - top)):
        for i in range(cnt):
            x = area.left() + area.width() * (i + 1) / (cnt + 1)
            p.setPen(QPen(QColor("#37474f"), 0.8))
            p.setBrush(QColor("#b0bec5"))
            p.drawEllipse(QPointF(x, row), s * 0.04, s * 0.04)


def _terminal_thumb(p: QPainter, comp, s: float) -> None:
    pm = _photo(comp)
    if pm is not None:
        _fit(p, pm, QRectF(s * 0.08, s * 0.08, s * 0.84, s * 0.84))
        return
    p.setPen(QPen(QColor("#5d4037"), 1.0))
    p.setBrush(QColor("#d7a86e"))
    p.drawRoundedRect(QRectF(s * 0.15, s * 0.42, s * 0.45, s * 0.16), 2, 2)
    p.setBrush(QColor("#e53935"))
    p.drawRoundedRect(QRectF(s * 0.55, s * 0.38, s * 0.3, s * 0.24), 3, 3)


def _backshell_thumb(p: QPainter, comp, s: float) -> None:
    """Silueta: la base que abraza el conector y la salida del cable."""
    pm = _photo(comp)
    if pm is not None:
        _fit(p, pm, QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88))
        return
    p.setPen(QPen(QColor("#111111"), 1.0))
    p.setBrush(QColor("#37474f"))
    p.drawRoundedRect(QRectF(s * 0.14, s * 0.2, s * 0.34, s * 0.42), 3, 3)
    p.setBrush(QColor("#546e7a"))
    if comp.angle == 90:
        p.drawRoundedRect(QRectF(s * 0.46, s * 0.24, s * 0.24, s * 0.34), 4, 4)
        tube = [QRectF(s * 0.47, s * (0.58 + 0.08 * i), s * 0.22, s * 0.06)
                for i in range(4)]
    else:
        p.drawRoundedRect(QRectF(s * 0.46, s * 0.28, s * 0.14, s * 0.26), 3, 3)
        tube = [QRectF(s * (0.6 + 0.08 * i), s * 0.3, s * 0.06, s * 0.22)
                for i in range(4)]
    for r in tube:
        p.drawRoundedRect(r, 2, 2)


# miniaturas ya dibujadas: la clave lleva los datos de la pieza, así que si
# se edita (o se recarga la librería con otros datos) se vuelve a dibujar
_THUMBS: dict = {}
_THUMBS_MAX = 6000


def _thumb_key(comp, kind: str, size: int, ratio: float):
    return (kind, size, round(ratio, 3), type(comp).__name__, repr(comp))


def cached_thumbnail(comp, kind: str, size: int = 72,
                     ratio: float = 1.0) -> QPixmap | None:
    """La miniatura si ya se dibujó; None si todavía no."""
    return _THUMBS.get(_thumb_key(comp, kind, size, ratio))


def thumbnail(comp, kind: str, size: int = 72, ratio: float = 1.0) -> QPixmap:
    key = _thumb_key(comp, kind, size, ratio)
    pm = _THUMBS.get(key)
    if pm is None:
        pm = _draw_thumbnail(comp, kind, size, ratio)
        if len(_THUMBS) >= _THUMBS_MAX:          # se va la más vieja
            _THUMBS.pop(next(iter(_THUMBS)))
        _THUMBS[key] = pm
    return pm


def _draw_thumbnail(comp, kind: str, size: int, ratio: float) -> QPixmap:
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    s = float(size)
    if kind in ("panel_conn", "surface_conn"):
        kind = "connector"
    try:
        if kind == "connector":
            photo = _photo(comp)
            if photo is not None:
                _fit(p, photo, QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88))
            else:
                _connector_thumb(p, comp, s)
        elif kind == "cable":
            photo = _photo(comp)
            if photo is not None:
                _fit(p, photo, QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88))
            else:
                _cable_thumb(p, comp, s)
        elif kind == "enclosure":
            _enclosure_thumb(p, comp, s)
        elif kind == "fielddevice":
            _device_thumb(p, comp, s)
        elif kind == "backshell":
            _backshell_thumb(p, comp, s)
        elif kind == "panel":
            _panel_thumb(p, comp, s)
        else:
            _terminal_thumb(p, comp, s)
    finally:
        p.end()
    return pm


def caption(comp, kind: str, uses=None) -> str:
    """Texto bajo la miniatura: número de parte y un dato clave."""
    if kind == "cable":
        return f"{comp.type_label()}\n{comp.part_number}"
    if kind == "enclosure":
        label = QCoreApplication.translate("presets", comp.label())
        return label if label != comp.part_number else comp.part_number
    if kind == "terminal":
        return comp.part_number
    if kind == "backshell":
        # el número se recorta al centro, justo donde se distinguen
        first = list(uses if uses is not None else comp.fits + comp.over)[:1]
        fits = f" · {first[0]}" if first else ""
        pn = comp.part_number.replace("1011-", "…").replace("1028-", "…")
        return f"{pn}\n{comp.angle}°{fits}"
    # conectores: qué son (serie, vías, género, codificación); el número
    # de parte va en el texto emergente y en la búsqueda
    # en dos líneas: la serie arriba y «5P Male A» abajo
    label = type_label(comp)
    if not label:
        return comp.part_number
    m = re.search(r" (?=\d+P\b)", label)
    return f"{label[:m.start()]}\n{label[m.end():]}" if m else label


def details(comp, kind: str, uses=None) -> str:
    """Ficha de la pieza elegida (HTML corto). ``uses``: en qué conectores
    calza un backshell (o sobre qué backshells va un adaptador)."""
    rows = [f"<b>{comp.part_number}</b>"]
    if getattr(comp, "description", ""):
        rows.append(comp.description)
    meta = []
    if getattr(comp, "manufacturer", ""):
        meta.append(comp.manufacturer)
    if kind == "cable":
        meta.append(f"{comp.conductor_count}H {comp.gauge} AWG")
        if comp.od_mm:
            meta.append(f"Ø {comp.od_mm:g} mm")
    elif kind == "backshell":
        meta.append(f"{comp.angle}°")
        if comp.strain_relief:
            meta.append(QCoreApplication.translate("MainWindow",
                                                   "strain relief"))
        if comp.tubing_mm:
            meta.append("Ø " + ", ".join(f"{x:g}" for x in comp.tubing_mm)
                        + " mm")
        mates = list(uses if uses is not None else comp.fits + comp.over)
        if mates:
            meta.append("↔ " + ", ".join(mates[:3])
                        + ("…" if len(mates) > 3 else ""))
    elif kind == "enclosure":
        if comp.width and comp.height:
            meta.append(f"{comp.width:g}×{comp.height:g} mm")
        if comp.ports:
            meta.append(QCoreApplication.translate(
                "LibraryPanel", "{0} cable exit(s)").format(len(comp.ports)))
    elif kind == "fielddevice":
        meta.append(f"{comp.width:g}×{comp.height:g} mm")
        for q in comp.ports:
            rows.append(f"{q['name']}: {q['part_number']}")
    elif kind in ("connector", "panel", "panel_conn", "surface_conn"):
        n = len(getattr(comp, "pins", []) or [])
        if n:
            meta.append(QCoreApplication.translate(
                "LibraryPanel", "{0} pins").format(n))
        mates = getattr(comp, "mating", None) or []
        if mates:
            meta.append("↔ " + ", ".join(mates[:3]))
    if meta:
        rows.append(" · ".join(meta))
    if getattr(comp, "library", ""):
        rows.append(f"<span style='color:#888'>{comp.library} · "
                    f"{comp.category}</span>")
    return "<br>".join(rows)


# ------------------------------------------------------------ grilla
class _Grid(QListWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        # una línea por dato (PN, pines): un PN largo se recorta al medio
        # en vez de partirse en el guion y esconder la cantidad de pines
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setSpacing(4)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        favorites.install(self)

    def startDrag(self, actions):
        item = self.currentItem()
        spec = item.data(_SPEC_ROLE) if item else None
        if not spec:
            return
        mime = QMimeData()
        mime.setData(MIME, QByteArray(spec.encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(self.iconSize()))
        drag.setHotSpot(drag.pixmap().rect().center())
        drag.exec(Qt.CopyAction)


class LibraryPanel(QWidget):
    """Selector visual. Señales hacia la ventana: colocar (doble clic),
    editar, duplicar, quitar y pieza nueva."""

    place_requested = Signal(str)
    edit_requested = Signal(object, object)          # librería, pieza
    duplicate_requested = Signal(object, object)
    delete_requested = Signal(object, object)
    new_requested = Signal(str, object)              # tipo, librería o None

    def __init__(self, libraries: list) -> None:
        super().__init__()
        self.libraries = libraries
        self._icon_size = 72
        self._loading = False
        self._thumb_gen = 0
        self._thumb_queue: list = []
        self._blanks: dict = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(4)

        row = QHBoxLayout()
        self.kind = QComboBox()
        for key, text in KINDS:
            self.kind.addItem(self.tr(text), key)
        self.lib = QComboBox()
        row.addWidget(self.kind, 1)
        row.addWidget(self.lib, 1)
        v.addLayout(row)
        row2 = QHBoxLayout()
        self.cat = QComboBox()
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Search…"))
        self.search.setToolTip(QCoreApplication.translate("FieldsTable",
            "Words, or conditions on fields: Price<10, Supplier=ACME, "
            "Price? (has a value), !Price (empty)."))
        self.search.setClearButtonEnabled(True)
        row2.addWidget(self.cat, 1)
        row2.addWidget(self.search, 1)
        v.addLayout(row2)

        self.grid = _Grid()
        v.addWidget(self.grid, 1)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        self.info.setMinimumHeight(54)
        self.info.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        v.addWidget(self.info)

        row3 = QHBoxLayout()
        self.b_new = QPushButton(self.tr("+ New…"))
        self.b_new.setToolTip(self.tr("New component of this type"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(48, 128)
        self.zoom.setValue(self._icon_size)
        self.zoom.setToolTip(self.tr("Thumbnail size"))
        row3.addWidget(self.b_new)
        row3.addWidget(self.zoom, 1)
        v.addLayout(row3)

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.lib.currentIndexChanged.connect(self._fill_categories)
        self.cat.currentIndexChanged.connect(self.refresh_grid)
        self.search.textChanged.connect(self._apply_search)
        self.grid.currentItemChanged.connect(self._show_info)
        self.grid.itemDoubleClicked.connect(self._place)
        self.grid.customContextMenuRequested.connect(self._menu)
        self.b_new.clicked.connect(self._new)
        self.zoom.valueChanged.connect(self._set_icon_size)
        self._kind_changed()

    # ------------------------------------------------------------ estado
    def current_kind(self) -> str:
        return self.kind.currentData() or "connector"

    def set_kind(self, kind: str) -> None:
        i = self.kind.findData(kind)
        if i >= 0 and i != self.kind.currentIndex():
            self.kind.setCurrentIndex(i)

    def set_libraries(self, libraries: list) -> None:
        self.libraries = libraries
        self._kind_changed()

    def _kind_changed(self, *_) -> None:
        kind = self.current_kind()
        cur = self.lib.currentData()
        self._loading = True
        self.lib.clear()
        self.lib.addItem(self.tr("All libraries"), None)
        for lib in self.libraries:
            n = len(_parts(lib, kind))
            if n:
                self.lib.addItem(f"{lib.name}  ({n})", lib)
        i = self.lib.findData(cur) if cur is not None else 0
        self.lib.setCurrentIndex(max(0, i))
        self._loading = False
        self._fill_categories()

    def _fill_categories(self, *_) -> None:
        if self._loading:
            return
        kind = self.current_kind()
        cur = self.cat.currentData()
        cats = sorted({(c.category or "").split("/")[0]
                       for _, c in self._candidates(kind, None)} - {""})
        self._loading = True
        self.cat.clear()
        self.cat.addItem(self.tr("All categories"), None)
        for c in cats:
            self.cat.addItem(c, c)
        i = self.cat.findData(cur) if cur else 0
        self.cat.setCurrentIndex(max(0, i))
        self._loading = False
        self.refresh_grid()

    def _candidates(self, kind: str, category):
        lib_sel = self.lib.currentData()
        out = []
        for lib in self.libraries:
            if lib_sel is not None and lib is not lib_sel:
                continue
            for c in _parts(lib, kind):
                if category and (c.category or "").split("/")[0] != category:
                    continue
                out.append((lib, c))
        return out

    def refresh_grid(self, *_) -> None:
        if self._loading:
            return
        kind = self.current_kind()
        items = self._candidates(kind, self.cat.currentData())
        items.sort(key=lambda lc: ((lc[1].category or ""),
                                   lc[1].part_number))
        self.grid.blockSignals(True)
        self.grid.clear()
        self.grid.blockSignals(False)
        s = self._icon_size
        self.grid.setIconSize(QSize(s, s))
        self.grid.setGridSize(QSize(s + 38, s + 54))
        ratio = self.devicePixelRatioF() or 1.0
        # las miniaturas que faltan se dibujan después, en tandas: la lista
        # aparece al instante y el programa no se traba
        self._thumb_gen += 1
        self._thumb_queue = []
        for lib, comp in items:
            uses = (connectors_for_backshell(comp.part_number, self.libraries)
                    if kind == "backshell" else None)
            pm = cached_thumbnail(comp, kind, s, ratio)
            it = QListWidgetItem(QIcon(pm) if pm is not None
                                 else self._blank_icon(s, ratio),
                                 caption(comp, kind, uses))
            if pm is None:
                self._thumb_queue.append((it, comp, kind, s, ratio))
            it.setData(_COMP_ROLE, comp)
            it.setData(_LIB_ROLE, lib)
            it.setData(_KIND_ROLE, kind)
            it.setData(_SPEC_ROLE, f"{_drag_kind(kind)}|{comp.part_number}")
            it.setToolTip(details(comp, kind, uses))
            it.setData(_USES_ROLE, uses)
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            # tamaño fijo: con tamaños uniformes manda el primero, y si ese
            # tiene una sola línea las demás se recortarían
            it.setSizeHint(QSize(s + 34, s + 50))
            it.setData(Qt.UserRole + 4, " ".join(
                str(x) for x in (comp.part_number,
                                 getattr(comp, "manufacturer", ""),
                                 getattr(comp, "description", ""),
                                 comp.category,
                                 caption(comp, kind, uses),
                                 " ".join(f"{k} {v}" for k, v in
                                          (getattr(comp, "params", None)
                                           or {}).items()))).lower())
            self.grid.addItem(it)
        favorites.prepare(self.grid, lambda it: getattr(
            it.data(_COMP_ROLE), "part_number", None))
        self._apply_search(self.search.text())
        self._show_info(self.grid.currentItem())
        if self._thumb_queue:
            gen = self._thumb_gen
            QTimer.singleShot(0, lambda: self._draw_pending(gen))

    def _blank_icon(self, s: int, ratio: float) -> QIcon:
        key = (s, ratio)
        if key not in self._blanks:
            pm = QPixmap(round(s * ratio), round(s * ratio))
            pm.setDevicePixelRatio(ratio)
            pm.fill(Qt.transparent)
            self._blanks[key] = QIcon(pm)
        return self._blanks[key]

    def _draw_pending(self, gen: int) -> None:
        """Dibuja miniaturas pendientes durante unos 25 ms y sigue en la
        próxima vuelta del bucle de eventos."""
        if gen != self._thumb_gen:        # la lista se rehízo: otra tanda
            return
        t = time.perf_counter()
        q = self._thumb_queue
        while q and time.perf_counter() - t < 0.025:
            it, comp, kind, s, ratio = q.pop(0)
            it.setIcon(QIcon(thumbnail(comp, kind, s, ratio)))
        if q:
            QTimer.singleShot(0, lambda: self._draw_pending(gen))

    def _apply_search(self, text: str) -> None:
        words = (text or "").lower().split()
        for i in range(self.grid.count()):
            it = self.grid.item(i)
            hay = it.data(Qt.UserRole + 4) or ""
            # palabras sueltas o condiciones sobre campos (Precio<10…)
            it.setHidden(not fields.matches(it.data(_COMP_ROLE),
                                            " ".join(words), hay))

    def _set_icon_size(self, v: int) -> None:
        self._icon_size = v
        self.refresh_grid()

    def _show_info(self, item, *_) -> None:
        if item is None:
            self.info.setText(self.tr(
                "<span style='color:#888'>Drag a piece onto the drawing, or "
                "double click to place it.</span>"))
            return
        self.info.setText(details(item.data(_COMP_ROLE),
                                  item.data(_KIND_ROLE),
                                  item.data(_USES_ROLE)))

    # ------------------------------------------------------------ acciones
    def _place(self, item) -> None:
        spec = item.data(_SPEC_ROLE) if item else None
        if spec:
            self.place_requested.emit(spec)

    def _menu(self, pos) -> None:
        item = self.grid.itemAt(pos)
        menu = QMenu(self)
        a_place = a_edit = a_dup = a_del = None
        if item is not None:
            a_place = menu.addAction(self.tr("Place"))
            menu.addSeparator()
            a_edit = menu.addAction(self.tr("Edit component…"))
            a_dup = menu.addAction(self.tr("Duplicate…"))
            a_del = menu.addAction(self.tr("Remove from library…"))
            menu.addSeparator()
        a_new = menu.addAction(self.tr("New component of this type…"))
        act = menu.exec(self.grid.viewport().mapToGlobal(pos))
        if act is None:
            return
        if act == a_new:
            self._new()
            return
        lib, comp = item.data(_LIB_ROLE), item.data(_COMP_ROLE)
        if act == a_place:
            self._place(item)
        elif act == a_edit:
            self.edit_requested.emit(lib, comp)
        elif act == a_dup:
            self.duplicate_requested.emit(lib, comp)
        elif act == a_del:
            self.delete_requested.emit(lib, comp)

    def _new(self) -> None:
        self.new_requested.emit(self.current_kind(), self.lib.currentData())

    def select_part(self, kind: str, part_number: str) -> None:
        if kind == "connector":
            # el de panel está en su propio tipo
            for lib in self.libraries:
                c = lib.find_connector(part_number) \
                    if hasattr(lib, "find_connector") else None
                if c is not None:
                    kind = kind_of_connector(c)
                    break
        self.set_kind(kind)
        for i in range(self.grid.count()):
            it = self.grid.item(i)
            if it.data(_COMP_ROLE).part_number == part_number:
                self.grid.setCurrentItem(it)
                self.grid.scrollToItem(it)
                return


__all__ = ["LibraryPanel", "thumbnail", "caption", "details", "KINDS",
           "MIME", "kind_of_connector"]
