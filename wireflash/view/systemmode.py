"""Modo Sistema: gabinetes (NEMA, IP, cajas de paso o plancha suelta), equipos de campo y los cables que
los unen por sus puertos (prensaestopas, pasamuros, conectores).

Es el punto de partida del diseño: de cada caja se baja a su plancha (modo
Instalación) y de cada cable a su ensamblaje (modo Diagrama)."""

from __future__ import annotations

import copy
import math
import os
import re
import zlib

from PySide6.QtCore import (QCoreApplication, QModelIndex, QPointF, QRectF,
                            QRegularExpression, QSize,
                            QSortFilterProxyModel, Qt, QTimer, Signal)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QIcon,
    QPen,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import theme
from ..model.history import SnapshotHistory
from ..model.harness import new_id
from ..model.library import (BUILTIN_PANEL_DEVICES, adapters_for,
                             all_devices, backshells_for,
                             connectors_for_backshell, find_device,
                             find_enclosure)
from ..model.cablesize import cable_od, estimated_od
from ..model.install import enclosure_outer, panel_preset, panel_presets
from .deviceart import paint_device_art
from .discard import discard_all
from .connface import FEMALE, MALE, face_of
from .connside import (CABLE, DEVICE, PLACEHOLDER_LEN, dims,
                       draw_backshell, draw_gland_side, draw_mated,
                       shell_extent, shell_grip,
                       draw_side, gland_dims, gland_pixmap, mated_pixmap,
                       pair_coupling, side_length, side_pixmap,
                       thread_cover)
from ..model.compat import PLACE_PANEL, fits_place, is_wall
from ..model.system import (
    BLOCK_DEVICE,
    BLOCK_ENCLOSURE,
    BLOCK_INLINE,
    BLOCK_FREE,
    adopt_panels,
    cable_connector_pn,
    apply_device,
    apply_enclosure,
    free_to_joint,
    join_free_ends,
    attach_free_end,
    rotate_block,
    normalize_free_ends,
    connector_place,
    straighten_inline,
    free_end_block,
    GLAND_TYPES,
    nearest_side,
    gland_family,
    gland_range,
    GRID,
    is_placeholder,
    PLACEHOLDER_COLOR,
    PLACEHOLDER_PN,
    PORT_BULKHEAD,
    PORT_CONNECTOR,
    PORT_GLAND,
    SIDES,
    SystemBlock,
    SystemDesign,
    SystemLink,
    enclosure_of,
    fit_enclosures,
    plug_inside,
    real_size,
    resize_block,
    suggest_mate,
)

PORT_HIT = 9.0
STUB = 24.0

BG_COLOR = "#d3d3d3"              # fondo gris claro, como los planos
_print = {"on": False}             # dibujando para papel: fondo blanco


def _bg() -> str:
    return "#ffffff" if _print["on"] else BG_COLOR


LABEL_COLOR = "#e600e6"           # rótulos de cables y equipos
# colores de cable: el mismo tipo de cable sale siempre del mismo color
CABLE_COLORS = ("#6b6b6b", "#00827c", "#ff9a52", "#b3b3b3", "#1f2a44",
                "#8c6bb1", "#c9a227", "#3d7ebf", "#a0522d", "#2e7d32")
CORNER = 18.0


def _snap(v: float) -> float:
    return round(v / GRID) * GRID


def enclosure_block_size(key: str):
    """Tamaño del bloque de un gabinete según su tipo, a escala 1:1 (una
    unidad del esquema = 1 mm), o None si no es un tipo conocido."""
    return enclosure_outer(key)


_ART_CACHE: dict = {}


def enclosure_art(key: str):
    """Dibujo del gabinete de la librería (QSvgRenderer o QPixmap), o None.
    Se guarda en caché por archivo y fecha de modificación."""
    enc = find_enclosure(key) if key else None
    path = enc.image_abs() if enc is not None and enc.image else ""
    if not path or not os.path.isfile(path):
        return None
    stamp = (path, os.path.getmtime(path))
    art = _ART_CACHE.get(stamp)
    if art is None:
        if path.lower().endswith(".svg"):
            from PySide6.QtSvg import QSvgRenderer
            art = QSvgRenderer(path)
            if not art.isValid():
                art = False
        else:
            from PySide6.QtGui import QPixmap
            art = QPixmap(path)
            if art.isNull():
                art = False
        _ART_CACHE[stamp] = art
    return art or None


def _side_vec(side: str) -> tuple[float, float]:
    return {"left": (-1.0, 0.0), "right": (1.0, 0.0),
            "top": (0.0, -1.0)}.get(side, (0.0, 1.0))


def link_undefined(ln: SystemLink) -> bool:
    """Cable genérico: la conexión existe pero el cable real no se eligió."""
    return not (ln.part_number or ln.cable_type or ln.conductor_colors)


def cable_color(ln: SystemLink) -> QColor:
    key = ln.part_number or ln.cable_type or (
        f"{len(ln.conductor_colors)}/{ln.gauge}")
    return QColor(CABLE_COLORS[zlib.crc32(key.encode()) % len(CABLE_COLORS)])


# conector de la librería por número de parte (lo fija la ventana): de él
# salen la familia y el tamaño del dibujo
_lookup = {"find": lambda pn: None, "cache": {},
           "shell": lambda pn: None}


def set_part_lookup(find, find_shell=None) -> None:
    _lookup["find"] = find or (lambda pn: None)
    _lookup["shell"] = find_shell or (lambda pn: None)
    _lookup["cache"] = {}


def shell_of(port):
    """(ángulo, capuchón, medidas del plano) del backshell del conector del
    cable en ese puerto, o None. Con el codo puesto sale a 90°."""
    pn = (getattr(port, "backshell", "") or "").strip()
    if not pn or getattr(port, "kind", "") == PORT_GLAND:
        return None
    try:
        part = _lookup["shell"](pn)
    except Exception:
        part = None
    body = dict(getattr(part, "body", {}) or {}) if part else {}
    if getattr(port, "backshell_adapter", ""):
        return 90, False, {}
    if part is None:
        return 180, False, {}
    return (90 if part.angle == 90 else 180), not part.tubing_mm, body


def _shell_dims(port):
    """(alto del conector del cable, cuánto de él abraza el backshell)."""
    cpn = cable_pn(port)
    ph = not cpn or is_placeholder(cpn)
    L, h = dims(spec_for(cpn), cpn, CABLE, ph)
    return h, shell_grip(L)


def shell_reach(port) -> float:
    """Lo que alarga el backshell la salida del puerto, a lo largo del
    eje."""
    sh = shell_of(port)
    if sh is None:
        return 0.0
    h, grip = _shell_dims(port)
    return shell_extent(h, *sh, grip=grip)[0]


def spec_for(pn: str):
    cache = _lookup["cache"]
    if pn not in cache:
        try:
            part = _lookup["find"](pn) if pn else None
        except Exception:
            part = None
        cache[pn] = face_of(part, pn)
    return cache[pn]


def conn_len(pn: str, role: str = CABLE) -> float:
    """Largo del conector dibujado de lado."""
    if not pn or is_placeholder(pn):
        return PLACEHOLDER_LEN
    return side_length(spec_for(pn), pn, role=role)


def cable_pn(port) -> str:
    """Conector que lleva el cable en ese puerto."""
    return port.mate or port.part_number


def inline_pair(b: SystemBlock):
    """Macho y hembra de una unión en línea y cuánto entra uno en el otro:
    ((puerto, conector), (puerto, conector), acople, solape). None si no
    forman un par que se pueda dibujar enchufado."""
    if len(b.ports) != 2:
        return None
    male = female = None
    for q in b.ports:
        pn = cable_pn(q)
        spec = None if not pn or is_placeholder(pn) else spec_for(pn)
        if spec is None:
            return None
        if spec.gender == MALE:
            male = (q, pn)
        elif spec.gender == FEMALE:
            female = (q, pn)
    if male is None or female is None:
        return None
    (_, mpn), (_, fpn) = male, female
    ms = spec_for(mpn)
    kind = pair_coupling(ms, mpn, spec_for(fpn), fpn)
    # en los roscados la tuerca del hembra avanza sólo sobre la rosca del
    # frente del macho (no sobre su cuerpo)
    lap = {"thread": thread_cover(ms, mpn, conn_len(mpn), cable=True),
           "female-in": conn_len(mpn) * 0.46,
           "male-in": conn_len(fpn) * 0.2}.get(kind, 0.0)
    return male, female, kind, lap


def inline_back(b: SystemBlock, p) -> float:
    """Distancia del centro de la unión a la parte de atrás del conector
    ``p``: enchufados ocupan menos, y el conjunto queda centrado."""
    pair = inline_pair(b)
    if pair is None:
        return conn_len(cable_pn(p))
    (_, mpn), (_, fpn), _, lap = pair
    return (conn_len(mpn) + conn_len(fpn) - lap) / 2


def port_anchor(b: SystemBlock, p) -> tuple[float, float]:
    """Punto donde empieza el cable. En una unión en línea los dos
    conectores se enchufan en el centro del bloque y el cable sale por
    detrás de cada uno."""
    x, y = b.port_pos(p)
    if b.kind != BLOCK_INLINE:
        return x, y
    vx, vy = _side_vec(p.side)
    L = inline_back(b, p)
    if vx:
        return b.x + b.w / 2 + vx * L, y
    return x, b.y + b.h / 2 + vy * L


def port_stub(b: SystemBlock, p) -> float:
    """Tramo recto que sale del puerto: lo que ocupan los conectores."""
    if b.kind == BLOCK_INLINE:
        return 14.0
    if p.kind == PORT_GLAND:
        return gland_dims(p.part_number)[1] + 12.0
    if b.kind == BLOCK_FREE:
        return conn_len(cable_pn(p)) + shell_reach(p) + 12.0
    return (conn_len(p.part_number, DEVICE) + conn_len(cable_pn(p))
            + shell_reach(p) + 12.0)


def port_body(b: SystemBlock, p) -> float:
    """Largo de lo que hay en el puerto (prensaestopas o conectores),
    medido desde la pared: el cable pasa por detrás de eso."""
    if b.kind == BLOCK_INLINE:
        return 0.0
    return port_stub(b, p) - 12.0


def _ahead(c, s, v) -> bool:
    """¿El punto ``c`` queda por delante de ``s`` en la dirección ``v``?"""
    return (c[0] - s[0]) * v[0] + (c[1] - s[1]) * v[1] >= -0.01


def shell_side(port) -> float:
    """Cuánto se aparta hacia el costado la salida de un backshell a 90°
    (0 si es recto o no hay)."""
    sh = shell_of(port)
    if sh is None or sh[0] != 90:
        return 0.0
    h, grip = _shell_dims(port)
    return shell_extent(h, *sh, grip=grip)[1]


def elbow_turn(design: SystemDesign, b: SystemBlock, p) -> int:
    """Hacia qué costado dobla el codo del puerto (+1 a la izquierda de su
    salida, -1 a la derecha): hacia el otro extremo del cable."""
    v = _side_vec(p.side)
    x, y = port_anchor(b, p)
    for ln in design.links_at(b.id, p.id):
        mine = ln.a_block == b.id and ln.a_port == p.id
        ob, op = design.endpoint(ln, "b" if mine else "a")
        if ob is None or op is None:
            continue
        ox, oy = port_anchor(ob, op)
        return -1 if (-v[1] * (ox - x) + v[0] * (oy - y)) < 0 else 1
    return 1


def link_path(design: SystemDesign, ln: SystemLink) -> list:
    """Recorrido en ángulo recto entre los dos puertos: sale perpendicular
    de cada bloque (pasando por sus conectores) y se une por el medio."""
    pts = []
    ends = []
    for side in ("a", "b"):
        b, p = design.endpoint(ln, side)
        if b is None or p is None:
            return []
        pos = port_anchor(b, p)
        v = _side_vec(p.side)
        st = port_stub(b, p)
        bend = []
        aside = shell_side(p)
        if aside and b.kind != BLOCK_INLINE:
            # codo a 90°: el cable sale de costado, hacia el otro extremo
            t = elbow_turn(design, b, p)
            reach = st - 12.0
            bend = [(pos[0] + v[0] * reach, pos[1] + v[1] * reach)]
            v = (-v[1] * t, v[0] * t)
            pos2, st = bend[0], aside + 12.0
        else:
            pos2 = pos
        # el final del tramo de salida cae en la cuadrícula (hacia afuera),
        # así los cables se pueden alinear moviendo los bloques
        sx, sy = pos2[0] + v[0] * st, pos2[1] + v[1] * st
        if v[0]:
            sx = (math.ceil(sx / GRID) if v[0] > 0
                  else math.floor(sx / GRID)) * GRID
        else:
            sy = (math.ceil(sy / GRID) if v[1] > 0
                  else math.floor(sy / GRID)) * GRID
        ends.append((pos, (sx, sy), v, bend))
    (pa, sa, va, ka), (pb, sb, vb, kb) = ends
    pts = [pa, *ka, sa]
    if va[0] == 0 and vb[0] == 0:            # ambos verticales
        ym = _snap((sa[1] + sb[1]) / 2) if va != vb else (
            min(sa[1], sb[1]) if va[1] < 0 else max(sa[1], sb[1]))
        if va != vb and ((ym - sa[1]) * va[1] < 0
                         or (ym - sb[1]) * vb[1] < 0):
            # puertos enfrentados pero cruzados: en S por el costado
            xm = _snap((sa[0] + sb[0]) / 2)
            pts += [(xm, sa[1]), (xm, sb[1])]
        else:
            pts += [(sa[0], ym), (sb[0], ym)]
    elif va[1] == 0 and vb[1] == 0:          # ambos horizontales
        xm = _snap((sa[0] + sb[0]) / 2) if va != vb else (
            min(sa[0], sb[0]) if va[0] < 0 else max(sa[0], sb[0]))
        if va != vb and ((xm - sa[0]) * va[0] < 0
                         or (xm - sb[0]) * vb[0] < 0):
            ym = _snap((sa[1] + sb[1]) / 2)
            pts += [(sa[0], ym), (sb[0], ym)]
        else:
            pts += [(xm, sa[1]), (xm, sb[1])]
    else:
        # una sola esquina; si queda detrás de un tramo de salida (el cable
        # volvería a pasar por el bloque), la otra
        c1 = (sa[0], sb[1]) if va[0] == 0 else (sb[0], sa[1])
        c2 = (sb[0], sa[1]) if va[0] == 0 else (sa[0], sb[1])
        ok1 = _ahead(c1, sa, va) and _ahead(c1, sb, vb)
        pts += [c1 if ok1 or not (_ahead(c2, sa, va)
                                  or _ahead(c2, sb, vb))
                else c2]
    pts += [sb, *kb, pb]
    out = [pts[0]]
    for q in pts[1:]:
        if math.dist(q, out[-1]) > 0.01:
            out.append(q)
    return out


def rounded_path(pts: list, radius: float = CORNER) -> QPainterPath:
    """Polilínea con las esquinas redondeadas (curvas del cable)."""
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(*pts[0])
    for i in range(1, len(pts) - 1):
        a, q, c = pts[i - 1], pts[i], pts[i + 1]
        da, dc = math.dist(a, q), math.dist(q, c)
        r = min(radius, da / 2, dc / 2)
        if r < 0.5:
            path.lineTo(*q)
            continue
        q1 = (q[0] + (a[0] - q[0]) * r / da, q[1] + (a[1] - q[1]) * r / da)
        q2 = (q[0] + (c[0] - q[0]) * r / dc, q[1] + (c[1] - q[1]) * r / dc)
        path.lineTo(*q1)
        path.quadTo(QPointF(*q), QPointF(*q2))
    path.lineTo(*pts[-1])
    return path


def _halo_text(p, rect: QRectF, flags, text: str, font: QFont,
               color: QColor, halo: QColor) -> None:
    """Texto con un borde del color del fondo, legible sobre los cables."""
    fm = QFontMetricsF(font)
    lines = text.split("\n")
    lh = fm.height()
    y0 = rect.top() + (rect.height() - lh * len(lines)) / 2
    if flags & Qt.AlignTop:
        y0 = rect.top()
    elif flags & Qt.AlignBottom:
        y0 = rect.bottom() - lh * len(lines)
    path = QPainterPath()
    for k, line in enumerate(lines):
        w = fm.horizontalAdvance(line)
        if flags & Qt.AlignRight:
            x = rect.right() - w
        elif flags & Qt.AlignLeft:
            x = rect.left()
        else:
            x = rect.center().x() - w / 2
        path.addText(QPointF(x, y0 + k * lh + fm.ascent()), font, line)
    p.save()
    p.setPen(QPen(halo, 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    p.restore()


# ===================================================================
#  Items
# ===================================================================
class BlockItem(QGraphicsItem):
    def __init__(self, design: SystemDesign, block: SystemBlock):
        super().__init__()
        self.design = design
        self.obj = block
        self.setFlags(QGraphicsItem.ItemIsSelectable
                      | QGraphicsItem.ItemIsMovable
                      | QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(block.x, block.y)
        # las cajas por debajo: los equipos de adentro se ven encima
        self.setZValue(4 if block.kind == BLOCK_ENCLOSURE else 10)

    def boundingRect(self) -> QRectF:
        b = self.obj
        return QRectF(-190, -110, b.w + 380, b.h + 220)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(QRectF(0, 0, self.obj.w, self.obj.h))
        return path

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange:
            return QPointF(_snap(value.x()), _snap(value.y()))
        if change == QGraphicsItem.ItemPositionHasChanged:
            b = self.obj
            dx, dy = self.pos().x() - b.x, self.pos().y() - b.y
            sc = self.scene()
            if b.kind == BLOCK_ENCLOSURE and (dx or dy) \
                    and isinstance(sc, SystemScene):
                # los equipos de adentro se mueven con la caja
                inside = [o for o in self.design.blocks
                          if enclosure_of(self.design, o) is b]
                b.x, b.y = self.pos().x(), self.pos().y()
                for o in inside:
                    o.x, o.y = o.x + dx, o.y + dy
                    it = sc.item_for(o.id)
                    if it is not None and not it.isSelected():
                        it.setFlag(QGraphicsItem.ItemSendsGeometryChanges,
                                   False)
                        it.setPos(o.x, o.y)
                        it.setFlag(QGraphicsItem.ItemSendsGeometryChanges,
                                   True)
            self.obj.x, self.obj.y = self.pos().x(), self.pos().y()
            if isinstance(sc, SystemScene):
                sc.block_moved()
        return super().itemChange(change, value)

    def mousePressEvent(self, e):
        self._press_at = (self.obj.x, self.obj.y)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        b = self.obj
        sc = self.scene()
        moved = getattr(self, "_press_at", None) not in (None, (b.x, b.y))
        self._press_at = None
        if b.kind != BLOCK_FREE or not isinstance(sc, SystemScene) \
                or e.button() != Qt.LeftButton or not moved:
            return
        # soltado encima de otro extremo de cable: se enchufan
        r = QRectF(b.x, b.y, b.w, b.h)
        for o in self.design.blocks:
            if o is not b and o.kind == BLOCK_FREE and \
                    r.intersects(QRectF(o.x, o.y, o.w, o.h)):
                sc.ends_dropped.emit(b, o)
                return
        # soltado sobre un puerto (un prensaestopas de una caja, el
        # conector libre de un equipo): el cable termina ahí
        near = r.adjusted(-14, -14, 14, 14)
        best = None
        for o in self.design.blocks:
            if o is b or o.kind in (BLOCK_FREE, BLOCK_INLINE):
                continue
            for q in o.ports:
                x, y = o.port_pos(q)
                if not near.contains(QPointF(x, y)):
                    continue
                if q.kind != PORT_GLAND and self.design.port_used(o.id,
                                                                  q.id):
                    continue
                d = (x - r.center().x()) ** 2 + (y - r.center().y()) ** 2
                if best is None or d < best[0]:
                    best = (d, o, q)
        if best is not None:
            sc.end_on_port.emit(b, best[1], best[2])

    def _find(self):
        return getattr(self.scene(), "find_part", None) or (lambda pn: None)

    def _spec(self, pn: str):
        return spec_for(pn)

    # ----------------------------------------------------------- dibujo
    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        b = self.obj
        if b.kind == BLOCK_INLINE:
            self._paint_inline(p)
            return
        r = QRectF(0, 0, b.w, b.h)
        sides = {q.side for q in b.ports}
        sel = self.isSelected()
        art = enclosure_art(b.part_number) \
            if b.kind == BLOCK_ENCLOSURE else None
        if art is not None:
            # dibujo del gabinete de la librería (SVG de Inkscape)
            if hasattr(art, "render"):
                art.render(p, r)
            else:
                p.drawPixmap(r, art, QRectF(art.rect()))
            ink = QColor("#212121")
        elif b.kind == BLOCK_ENCLOSURE:
            # orejas de montaje en los lados sin puertos
            for side in ("left", "right"):
                if side in sides:
                    continue
                fx = -15.0 if side == "left" else b.w + 1.0
                fy0, fy1 = b.h * 0.06, b.h * 0.94
                c = 4.0
                p.setPen(QPen(QColor("#2b2b2b"), 1.0))
                p.setBrush(QColor("#404040"))
                p.drawPolygon([QPointF(fx + c, fy0), QPointF(fx + 14 - c, fy0),
                               QPointF(fx + 14, fy0 + c),
                               QPointF(fx + 14, fy1 - c),
                               QPointF(fx + 14 - c, fy1),
                               QPointF(fx + c, fy1), QPointF(fx, fy1 - c),
                               QPointF(fx, fy0 + c)])
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#f5f5f5"))
                for t in (0.28, 0.72):
                    p.drawEllipse(QPointF(fx + 7, b.h * t), 3.2, 3.2)
            p.setPen(QPen(QColor("#9a999a"), 1.0))
            p.setBrush(QColor("#c4c3c4"))
            p.drawRect(r)
            ink = QColor("#212121")
        elif b.kind == BLOCK_FREE:
            p.setPen(QPen(QColor("#d9631a"), 1.0))
            p.setBrush(QColor("#ff7f2a"))
            rad = min(b.w, b.h) / 2
            p.drawRoundedRect(r, rad, rad)
            ink = QColor("#ffffff")
        elif paint_device_art(p, b.part_number, r):
            ink = QColor("#1a237e")        # equipo de la librería, su imagen
        else:
            p.setPen(QPen(QColor("#111111"), 1.2))
            p.setBrush(QColor("#3a3a3a"))
            p.drawRoundedRect(r, 10, 10)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#474747"))
            p.drawRoundedRect(r.adjusted(6, 6, -6, -6), 6, 6)
            ink = QColor("#eeeeee")
        if sel:
            p.setPen(QPen(QColor("#00b0ff"), 2.5))
            p.setBrush(Qt.NoBrush)
            rad = min(b.w, b.h) / 2 if b.kind == BLOCK_FREE else 6
            p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), rad, rad)
        for port in b.ports:
            self._paint_port(p, port)
        if b.kind != BLOCK_FREE:
            self._paint_port_labels(p, ink)
        f = QFont()
        if b.kind == BLOCK_FREE:
            f.setBold(True)
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(ink)
            if b.h > b.w:
                # girado: el texto a lo largo, como el bloque
                p.save()
                p.translate(r.center())
                p.rotate(-90)
                p.drawText(QRectF(-r.height() / 2, -r.width() / 2,
                                  r.height(), r.width()), Qt.AlignCenter,
                           b.name or b.ref)
                p.restore()
            else:
                p.drawText(r, Qt.AlignCenter, b.name or b.ref)
            if b.name:
                self._outer_label(p, b.ref, "", sides)
            return
        sub = ""
        if b.kind == BLOCK_ENCLOSURE and b.part_number:
            pre = panel_preset(b.part_number)
            sub = (QCoreApplication.translate("presets", pre[1]) if pre
                   else b.part_number)
        elif b.part_number:
            sub = b.part_number
        title = (b.name or b.ref).upper()
        small = b.ref if b.name else ""
        if sub:
            small = f"{small} · {sub}" if small else sub
        self._outer_label(p, title, small, sides)

    def _outer_label(self, p, title: str, small: str, sides: set) -> None:
        """Nombre del equipo en magenta, por fuera, del lado que no tenga
        puertos (como en los planos de instalación)."""
        b = self.obj
        f = QFont()
        f.setPixelSize(14)
        fs = QFont()
        fs.setPixelSize(10)
        fm, fms = QFontMetricsF(f), QFontMetricsF(fs)
        w = min(170.0, max(fm.horizontalAdvance(title),
                           fms.horizontalAdvance(small)) + 4)
        hh = fm.height() + (fms.height() if small else 0)
        ear = 16.0 if b.kind == BLOCK_ENCLOSURE else 0.0
        cands = {
            "right": (QRectF(b.w + ear + 8, b.h / 2 - hh / 2, w, hh),
                      Qt.AlignLeft),
            "left": (QRectF(-ear - 8 - w, b.h / 2 - hh / 2, w, hh),
                     Qt.AlignRight),
            "top": (QRectF(b.w / 2 - w / 2, -hh - 6, w, hh), Qt.AlignHCenter),
            "bottom": (QRectF(b.w / 2 - w / 2, b.h + 6, w, hh),
                       Qt.AlignHCenter)}
        order = [k for k in ("right", "left", "top", "bottom")
                 if k not in sides] or ["bottom"]
        segs = []
        for ln_ in self.design.links:
            pts = link_path(self.design, ln_)
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                segs.append(QRectF(min(x0, x1) - b.x - 4, min(y0, y1) - b.y - 4,
                                   abs(x1 - x0) + 8, abs(y1 - y0) + 8))
        box, al = next((cands[k] for k in order
                        if not any(r.intersects(cands[k][0]) for r in segs)),
                       cands[order[0]])
        bg = QColor(_bg())
        _halo_text(p, QRectF(box.left(), box.top(), box.width(),
                             fm.height()), al | Qt.AlignTop,
                   QFontMetricsF(f).elidedText(title, Qt.ElideRight, w), f,
                   QColor(LABEL_COLOR), bg)
        if small:
            _halo_text(p, QRectF(box.left(), box.top() + fm.height(),
                                 box.width(), fms.height()),
                       al | Qt.AlignTop,
                       fms.elidedText(small, Qt.ElideRight, w), fs,
                       QColor("#7a1f7a"), bg)

    def _paint_port(self, p, port) -> None:
        b = self.obj
        x, y = b.port_pos(port)
        pos = QPointF(x - b.x, y - b.y)
        vx, vy = _side_vec(port.side)
        if port.kind == PORT_GLAND:
            draw_gland_side(p, pos, (vx, vy), gland_family(port.part_number),
                            port.part_number, port.part_number)
            return
        if b.kind == BLOCK_FREE:
            # extremo al aire: solo el conector del cable, sin equipo
            cpn = cable_pn(port)
            draw_side(p, pos, (vx, vy), self._spec(cpn), cpn,
                      is_placeholder(cpn) or not cpn, length=conn_len(cpn),
                      flip=vx < 0)
            # encima del conector: lo abraza por detrás
            self._paint_shell(p, port, QPointF(pos.x() + vx * conn_len(cpn),
                                               pos.y() + vy * conn_len(cpn)))
            return
        used = self.design.port_used(b.id, port.id)
        # conector del equipo: atrás contra el bloque, el frente afuera
        pn = port.part_number
        ld = conn_len(pn, DEVICE)
        front = QPointF(pos.x() + vx * ld, pos.y() + vy * ld)
        # el del cable, enchufado de frente (enroscado si es roscado); el
        # cable sale por detrás
        cpn = cable_pn(port)
        back = draw_mated(p, front, (vx, vy), self._spec(pn), pn,
                          self._spec(cpn), cpn, ld, conn_len(cpn),
                          is_placeholder(pn) or not pn,
                          is_placeholder(cpn) or not cpn, used=used)
        if used:
            self._paint_shell(p, port, QPointF(front.x() + vx * back,
                                               front.y() + vy * back))

    def _paint_shell(self, p, port, start: QPointF) -> None:
        """Backshell detrás del conector del cable; el codo dobla hacia
        donde sigue el cable."""
        sh = shell_of(port)
        if sh is None:
            return
        b = self.obj
        vx, vy = _side_vec(port.side)
        turn = elbow_turn(self.design, b, port) if sh[0] == 90 else 1
        h, grip = _shell_dims(port)
        angle, boot, body = sh
        # donde lo espera el recorrido del cable; si el conector entra en
        # el del equipo termina antes y el cuerpo lo abraza un poco más
        x, y = b.port_pos(port)
        base = port_body(b, port) - shell_reach(port)
        at = QPointF(x - b.x + vx * base, y - b.y + vy * base)
        gap = max(0.0, (at.x() - start.x()) * vx + (at.y() - start.y()) * vy)
        draw_backshell(p, at, (vx, vy), h, angle, boot, turn=turn,
                       overlap=grip + gap, body=body, grip=grip)

    def _paint_port_labels(self, p, ink: QColor) -> None:
        """Nombre de cada puerto por dentro del bloque, junto a su salida;
        en los de arriba y abajo, de pie (como en los planos)."""
        b = self.obj
        f = QFont()
        f.setPixelSize(10)
        p.setFont(f)
        fm = QFontMetricsF(f)
        sides = {q.side for q in b.ports}
        both_v = {"top", "bottom"} <= sides
        both_h = {"left", "right"} <= sides
        for port in b.ports:
            # la pieza ya lleva su rótulo encima (Han 6E-M, PG13.5): aquí
            # solo el nombre del puerto, y nada en los prensaestopas
            if port.kind == PORT_GLAND:
                continue
            x, y = b.port_pos(port)
            x, y = x - b.x, y - b.y
            vx, vy = _side_vec(port.side)
            text = port.name
            ph = is_placeholder(port.part_number) or is_placeholder(port.mate)
            p.setPen(QColor(PLACEHOLDER_COLOR) if ph else ink)
            p.save()
            if vy:
                ln = max(20.0, min(b.h * (0.5 if both_v else 0.8) - 8,
                                   110.0))
                p.translate(x, y - vy * 5)
                p.rotate(-90)
                rect = (QRectF(0, -6.5, ln, 13) if vy > 0
                        else QRectF(-ln, -6.5, ln, 13))
                al = Qt.AlignLeft if vy > 0 else Qt.AlignRight
            else:
                ln = max(20.0, min(b.w * (0.5 if both_h else 0.8) - 8,
                                   130.0))
                rect = (QRectF(x + 5, y - 6.5, ln, 13) if vx < 0
                        else QRectF(x - 5 - ln, y - 6.5, ln, 13))
                al = Qt.AlignLeft if vx < 0 else Qt.AlignRight
            p.drawText(rect, al | Qt.AlignVCenter,
                       fm.elidedText(text, Qt.ElideRight, ln))
            p.restore()

    def _paint_inline(self, p) -> None:
        """Unión en línea: los dos conectores de los cables, enchufados de
        frente en el centro, sin caja."""
        b = self.obj
        cx, cy = b.w / 2, b.h / 2
        if not self._paint_inline_mated(p, cx, cy):
            for port in b.ports:
                x, y = b.port_pos(port)
                x, y = x - b.x, y - b.y
                vx, vy = _side_vec(port.side)
                front = QPointF(cx, y) if vx else QPointF(x, cy)
                cpn = cable_pn(port)
                draw_side(p, front, (vx, vy), self._spec(cpn), cpn,
                          is_placeholder(cpn) or not cpn,
                          length=conn_len(cpn), flip=vx < 0)
        if not b.ports:
            p.setPen(QPen(QColor("#616161"), 1.0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(0, 0, b.w, b.h), 8, 8)
        if self.isSelected():
            p.setPen(QPen(QColor("#00b0ff"), 1.6, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(0, 0, b.w, b.h), 8, 8)
        f = QFont()
        f.setPixelSize(11)
        vertical = any(q.side in ("top", "bottom") for q in b.ports)
        if vertical:
            # conectores de arriba a abajo: el rótulo al costado
            _halo_text(p, QRectF(cx + 14, cy - 7, 160, 14), Qt.AlignLeft,
                       b.name or b.ref, f, QColor(LABEL_COLOR),
                       QColor(_bg()))
        else:
            _halo_text(p, QRectF(0, cy - 34, b.w, 14), Qt.AlignHCenter,
                       b.name or b.ref, f, QColor(LABEL_COLOR),
                       QColor(_bg()))

    def _paint_inline_mated(self, p, cx: float, cy: float) -> bool:
        """Par macho/hembra enchufado como de verdad: en los roscados la
        tuerca del hembra avanza sobre la rosca del macho; en los a
        presión el de alojamientos entra en la boca del de pines."""
        b = self.obj
        pair = inline_pair(b)
        if pair is None:
            return False
        male, female, kind, _ = pair

        def draw(end, text=None):
            q, pn = end
            x, y = b.port_pos(q)
            x, y = x - b.x, y - b.y
            vx, vy = _side_vec(q.side)
            ln = conn_len(pn)
            d = inline_back(b, q) - ln           # del centro a su frente
            front = QPointF(cx + vx * d, y) if vx \
                else QPointF(x, cy + vy * d)
            # en espejo el que apunta al revés: las dos trabas arriba
            draw_side(p, front, (vx, vy), self._spec(pn), pn, False,
                      length=ln, text=text, flip=vx < 0 or vy < 0)

        # el que entra en el otro, primero y sin rótulo
        if kind == "female-in":
            draw(female, "")
            draw(male)
        else:
            draw(male, "" if kind == "male-in" else None)
            draw(female)
        return True

    def mouseDoubleClickEvent(self, e):
        sc = self.scene()
        if isinstance(sc, SystemScene):
            sc.open_block.emit(self.obj)
        e.accept()


class LinkItem(QGraphicsItem):
    def __init__(self, design: SystemDesign, link: SystemLink):
        super().__init__()
        self.design = design
        self.obj = link
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setZValue(5)

    def _pts(self):
        return link_path(self.design, self.obj)

    def refresh(self):
        self.prepareGeometryChange()
        self.update()

    def boundingRect(self) -> QRectF:
        pts = self._pts()
        if not pts:
            return QRectF()
        xs = [x for x, _ in pts]
        ys = [y for _, y in pts]
        return QRectF(min(xs) - 200, min(ys) - 40, max(xs) - min(xs) + 400,
                      max(ys) - min(ys) + 80)

    def shape(self) -> QPainterPath:
        pts = self._pts()
        if len(pts) < 2:
            return QPainterPath()
        st = QPainterPathStroker()
        st.setWidth(cable_od(self.obj) + 6)
        return st.createStroke(rounded_path(pts))

    def _behind_ports(self) -> QPainterPath | None:
        """Zona donde se dibuja el cable: todo menos el prensaestopas o los
        conectores de cada extremo, que lo tapan (el cable entra por
        detrás de ellos)."""
        cut = QPainterPath()
        half = (cable_od(self.obj) + 8) / 2
        for side in ("a", "b"):
            b, port = self.design.endpoint(self.obj, side)
            if b is None or port is None:
                continue
            L = port_body(b, port)
            if L <= 0:
                continue
            x, y = b.port_pos(port)
            vx, vy = _side_vec(port.side)
            x0, y0 = x - vx * 2, y - vy * 2
            x1, y1 = x + vx * L, y + vy * L
            cut.addRect(QRectF(QPointF(min(x0, x1) - abs(vy) * half,
                                       min(y0, y1) - abs(vx) * half),
                               QPointF(max(x0, x1) + abs(vy) * half,
                                       max(y0, y1) + abs(vx) * half)))
        if cut.isEmpty():
            return None
        area = QPainterPath()
        area.addRect(self.boundingRect())
        return area.subtracted(cut)

    def paint(self, p, opt, widget=None):
        pts = self._pts()
        if len(pts) < 2:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        path = rounded_path(pts)
        clip = self._behind_ports()
        if clip is not None:
            p.setClipPath(clip, Qt.IntersectClip)
        if self.isSelected():
            p.setPen(QPen(QColor(0, 176, 255, 150), cable_od(self.obj) + 7,
                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        if link_undefined(self.obj):
            pen = QPen(QColor(PLACEHOLDER_COLOR), cable_od(self.obj), Qt.CustomDashLine,
                       Qt.FlatCap, Qt.RoundJoin)
            pen.setDashPattern([3.0, 1.6])
        else:
            pen = QPen(cable_color(self.obj), cable_od(self.obj), Qt.SolidLine,
                       Qt.FlatCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def paint_label(self, p, placed: list | None = None) -> None:
        """Rótulo en magenta junto al tramo más largo. Lo dibuja la escena
        por encima de todos los cables, para que ninguno lo tape."""
        pts = self._pts()
        if len(pts) < 2:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        inner = list(range(1, len(pts) - 2)) or list(range(len(pts) - 1))
        segs = sorted(inner, key=lambda i: -math.dist(pts[i], pts[i + 1]))
        text = self.obj.label()
        if link_undefined(self.obj):
            text = QApplication_tr("Cable {0} · not defined").format(
                self.obj.ref)
        if self.obj.length_mm > 0:
            text += f"\n{self.obj.length_mm / 1000:.2f} m"
        f = QFont()
        f.setPixelSize(12)
        fm = QFontMetricsF(f)
        tw = max(fm.horizontalAdvance(t) for t in text.split("\n")) + 2
        th = fm.height() * (text.count("\n") + 1)
        gap = cable_od(self.obj) / 2 + 3
        cands = []
        for i in segs:
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            for t in (0.5, 0.3, 0.7):
                mx, my = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
                if abs(y1 - y0) < 1e-6:          # horizontal: encima/debajo
                    cands.append((QRectF(mx - tw / 2, my - gap - th, tw, th),
                                  Qt.AlignHCenter))
                    cands.append((QRectF(mx - tw / 2, my + gap, tw, th),
                                  Qt.AlignHCenter))
                else:                            # vertical: derecha/izquierda
                    cands.append((QRectF(mx + gap + 2, my - th / 2, tw, th),
                                  Qt.AlignLeft))
                    cands.append((QRectF(mx - gap - 2 - tw, my - th / 2, tw,
                                         th), Qt.AlignRight))
        if not cands:
            return
        taken = placed if placed is not None else []
        rect, al = next((c for c in cands
                         if not any(c[0].intersects(r) for r in taken)),
                        cands[0])
        taken.append(rect.adjusted(-3, -2, 3, 2))
        _halo_text(p, rect, al, text, f, QColor(LABEL_COLOR),
                   QColor(_bg()))

    def mouseDoubleClickEvent(self, e):
        sc = self.scene()
        if isinstance(sc, SystemScene):
            sc.open_link.emit(self.obj)
        e.accept()

class InnerLink:
    """Conector de adentro de un prensaestopas enchufado en un equipo de
    adentro de la caja (para seleccionarlo y borrarlo)."""

    def __init__(self, enclosure: SystemBlock, gland):
        self.enclosure = enclosure
        self.gland = gland
        self.id = f"inner:{gland.id}"


def inner_path(design: SystemDesign, enc: SystemBlock, gland) -> list:
    """Tramo de cable adentro de la caja, del prensaestopas al conector del
    equipo de adentro, en ángulo recto."""
    tb, tp = design.port_by_tag(gland.inner)
    if tp is None:
        return []
    gx, gy = enc.port_pos(gland)
    vx, vy = _side_vec(gland.side)
    s0 = (gx - vx * 14.0, gy - vy * 14.0)
    px, py = tb.port_pos(tp)
    ux, uy = _side_vec(tp.side)
    # llega por debajo de los conectores enchufados (lo tapan): no queda
    # hueco entre el cable y el de cable, sea cual sea su largo
    ld = conn_len(tp.part_number, DEVICE)
    e0 = (px + ux * ld * 0.5, py + uy * ld * 0.5)
    reach = ld + conn_len(cable_pn(tp)) + 10.0
    e1 = (px + ux * reach, py + uy * reach)
    # sale derecho del prensaestopas hacia adentro y dobla una vez
    mid = [(s0[0], e1[1])] if vx == 0 else [(e1[0], s0[1])]
    pts = [s0] + mid + [e1, e0]
    out = [pts[0]]
    for q in pts[1:]:
        if math.dist(q, out[-1]) > 0.5:
            out.append(q)
    return out


class InnerItem(QGraphicsItem):
    def __init__(self, design: SystemDesign, enc: SystemBlock, gland):
        super().__init__()
        self.design = design
        self.obj = InnerLink(enc, gland)
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setZValue(6)
        self.setToolTip(QApplication_tr(
            "Connector inside the enclosure plugged into a device inside "
            "the enclosure · Delete unplugs it"))

    def _pts(self):
        return inner_path(self.design, self.obj.enclosure, self.obj.gland)

    def refresh(self):
        self.prepareGeometryChange()
        self.update()

    def boundingRect(self) -> QRectF:
        pts = self._pts()
        if not pts:
            return QRectF()
        xs = [x for x, _ in pts]
        ys = [y for _, y in pts]
        m = self._od() + 6
        return QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m,
                      max(ys) - min(ys) + 2 * m)

    def _od(self) -> float:
        """Diámetro del cable que entra por ese prensaestopas."""
        return cable_od(next(iter(self.design.links_at(
            self.obj.enclosure.id, self.obj.gland.id)), None))

    def shape(self) -> QPainterPath:
        pts = self._pts()
        if len(pts) < 2:
            return QPainterPath()
        st = QPainterPathStroker()
        st.setWidth(self._od() + 6)
        return st.createStroke(rounded_path(pts, 8.0))

    def paint(self, p, opt, widget=None):
        pts = self._pts()
        if len(pts) < 2:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        path = rounded_path(pts, 8.0)
        if self.isSelected():
            p.setPen(QPen(QColor(0, 176, 255, 150), self._od() + 7,
                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        ln = next(iter(self.design.links_at(self.obj.enclosure.id,
                                            self.obj.gland.id)), None)
        col = cable_color(ln) if ln is not None else QColor("#6b6b6b")
        p.setPen(QPen(col, self._od(), Qt.SolidLine, Qt.FlatCap,
                      Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


# ===================================================================
#  Escena
# ===================================================================
class SystemScene(QGraphicsScene):
    changed = Signal()
    selection_info = Signal(object)
    status = Signal(str)
    open_block = Signal(object)
    open_link = Signal(object)
    link_requested = Signal(object, object, object, object)  # bA, pA, bB, pB
    # cable soltado sobre un bloque (puerto nuevo) o al aire (extremo libre)
    link_to_block = Signal(object, object, object, object)   # bA, pA, b, pos
    link_to_free = Signal(object, object, object)            # bA, pA, pos
    # extremo de cable arrastrado sobre otro extremo: se enchufan
    ends_dropped = Signal(object, object)                    # bA, bB
    end_on_port = Signal(object, object, object)       # extremo, bloque, p
    context_requested = Signal(object)

    TOOL_SELECT = "select"
    TOOL_CABLE = "cable"

    def __init__(self, design: SystemDesign):
        super().__init__()
        self.design = design
        self.find_part = lambda pn: None      # conector por PN (caras)
        self.tool = self.TOOL_SELECT
        self._items: dict = {}
        self._start = None
        self._press = None
        self._dragged = False
        self._rubber = QGraphicsPathItem()
        self._rubber.setZValue(50)
        self._rubber.setPen(QPen(QColor("#00b0ff"), 2, Qt.DashLine))
        self.selectionChanged.connect(self._on_selection)
        self.rebuild()

    def rebuild(self) -> None:
        _lookup["cache"] = {}
        sel = {k for k, it in self._items.items() if it.isSelected()}
        self.blockSignals(True)
        discard_all(self)
        self._items = {}
        self._rubber = QGraphicsPathItem()
        self._rubber.setZValue(50)
        self._rubber.setPen(QPen(QColor("#00b0ff"), 2, Qt.DashLine))
        self.addItem(self._rubber)
        for b in self.design.blocks:
            it = BlockItem(self.design, b)
            self._items[b.id] = it
            self.addItem(it)
        for ln in self.design.links:
            it = LinkItem(self.design, ln)
            self._items[ln.id] = it
            self.addItem(it)
        for b in self.design.blocks:
            for p in b.ports:
                if p.inner and self.design.port_by_tag(p.inner)[1]:
                    it = InnerItem(self.design, b, p)
                    self._items[it.obj.id] = it
                    self.addItem(it)
        self.blockSignals(False)
        for k in sel:
            if k in self._items:
                self._items[k].setSelected(True)
        self._on_selection()
        self._update_rect()

    def drawForeground(self, painter, rect) -> None:
        super().drawForeground(painter, rect)
        # todos los rótulos, en orden fijo, sin pisarse entre ellos ni
        # quedar encima de un cable o de un bloque
        placed: list = [QRectF(b.x, b.y, b.w, b.h)
                        for b in self.design.blocks]
        for ln in self.design.links:
            hw = cable_od(ln) / 2
            pts = link_path(self.design, ln)
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                placed.append(QRectF(min(x0, x1) - hw, min(y0, y1) - hw,
                                     abs(x1 - x0) + 2 * hw,
                                     abs(y1 - y0) + 2 * hw))
        for it in self._items.values():
            if isinstance(it, LinkItem):
                painter.save()
                it.paint_label(painter, placed)
                painter.restore()

    def paint_on_paper(self, p) -> None:
        """Dibuja el esquema para exportarlo. El cable va por detrás de los
        prensaestopas y conectores: en pantalla se recorta, pero un SVG no
        guarda recortes, así que se vuelven a dibujar encima."""
        def put(it, paint):
            p.save()
            p.translate(it.pos())
            paint()
            p.restore()

        _print["on"] = True
        try:
            its = list(self._items.values())
            blocks = [it for it in its if isinstance(it, BlockItem)]
            for it in blocks + [it for it in its if it not in blocks]:
                put(it, lambda it=it: it.paint(p, None))
            for it in blocks:
                if it.obj.kind == BLOCK_INLINE:
                    put(it, lambda it=it: it.paint(p, None))
                    continue
                for port in it.obj.ports:
                    put(it, lambda it=it, port=port: it._paint_port(p, port))
            self.drawForeground(p, QRectF())
        finally:
            _print["on"] = False

    def _update_rect(self) -> None:
        r = self.itemsBoundingRect()
        if r.isNull():
            r = QRectF(0, 0, 800, 500)
        self.setSceneRect(r.adjusted(-400, -300, 400, 300))

    def item_for(self, oid: str):
        return self._items.get(oid)

    def block_moved(self) -> None:
        for it in self._items.values():
            if isinstance(it, (LinkItem, InnerItem)):
                it.refresh()
        self.changed.emit()

    def refresh_all(self) -> None:
        for it in self._items.values():
            if isinstance(it, BlockItem):
                it.prepareGeometryChange()
                it.setPos(it.obj.x, it.obj.y)
            it.update()
            if isinstance(it, (LinkItem, InnerItem)):
                it.refresh()
        self._update_rect()

    def selected_objects(self) -> list:
        return [it.obj for it in self.selectedItems()
                if hasattr(it, "obj")]

    def _on_selection(self) -> None:
        sel = self.selected_objects()
        self.selection_info.emit(sel[0] if len(sel) == 1 else None)

    def select_object(self, oid: str) -> None:
        self.clearSelection()
        it = self._items.get(oid)
        if it is not None:
            it.setSelected(True)

    def port_at(self, pos: QPointF):
        best = None
        # tolerancia en pantalla: los puertos se pueden agarrar aunque la
        # vista esté alejada
        scale = self.views()[0].transform().m11() if self.views() else 1.0
        hit = max(PORT_HIT, 12.0 / max(scale, 0.05))
        for b in self.design.blocks:
            for p in b.ports:
                # todo el cuerpo de los conectores sirve para agarrarlo
                x, y = port_anchor(b, p)
                v = _side_vec(p.side)
                reach = max(0.0, port_stub(b, p) - 12.0)
                t = max(0.0, min(reach, (pos.x() - x) * v[0]
                                 + (pos.y() - y) * v[1]))
                d = math.hypot(pos.x() - (x + v[0] * t),
                               pos.y() - (y + v[1] * t))
                if d <= hit and (best is None or d < best[0]):
                    best = (d, b, p)
        return (best[1], best[2]) if best else (None, None)

    def block_at(self, pos: QPointF):
        for b in reversed(self.design.blocks):
            if QRectF(b.x, b.y, b.w, b.h).contains(pos):
                return b
        return None

    def link_at(self, pos: QPointF):
        for it in self.items(pos):
            if isinstance(it, LinkItem):
                return it.obj
        return None

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        self._cancel_cable()
        for it in self._items.values():
            if isinstance(it, BlockItem):
                it.setFlag(QGraphicsItem.ItemIsMovable,
                           tool == self.TOOL_SELECT)
        if tool == self.TOOL_CABLE:
            self.status.emit(QApplication_tr(
                "Cable: click a port (gland or connector) and then the port "
                "at the other end · Esc cancels"))

    # ----- cables: se arrastran desde cualquier puerto ---------------
    def _cancel_cable(self) -> None:
        self._start = None
        self._press = None
        self._dragged = False
        self._rubber.setPath(QPainterPath())

    def _finish_cable(self, pos: QPointF) -> None:
        """Donde se suelta decide: otro puerto → cable; un bloque → puerto
        nuevo en su lado más cercano; espacio vacío → extremo al aire."""
        sb, sp = self._start
        self._cancel_cable()
        b, p = self.port_at(pos)
        if p is not None:
            if p is not sp:
                self.link_requested.emit(sb, sp, b, p)
            return
        blk = self.block_at(pos)
        if blk is not None:
            if blk is not sb:
                self.link_to_block.emit(sb, sp, blk, pos)
            return
        self.link_to_free.emit(sb, sp, pos)

    def mousePressEvent(self, e):
        if self._start is not None:
            if e.button() == Qt.LeftButton:
                self._finish_cable(e.scenePos())       # segundo clic
            else:
                self._cancel_cable()
            e.accept()
            return
        if e.button() == Qt.LeftButton:
            b, p = self.port_at(e.scenePos())
            if p is not None:
                self._start = (b, p)
                self._press = e.scenePos()
                self._dragged = False
                e.accept()
                return
            if self.tool == self.TOOL_CABLE:
                self.status.emit(QApplication_tr("Click on a port"))
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._start is not None:
            if (e.scenePos() - self._press).manhattanLength() > 6:
                self._dragged = True
            b, p = self._start
            path = QPainterPath(QPointF(*b.port_pos(p)))
            path.lineTo(e.scenePos())
            self._rubber.setPath(path)
            e.accept()
            return
        if not e.buttons() and self.views():
            # sobre un puerto: cursor de cruz (de ahí sale un cable)
            vp = self.views()[0].viewport()
            if self.port_at(e.scenePos())[1] is not None:
                vp.setCursor(Qt.CrossCursor)
            else:
                vp.unsetCursor()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._start is not None and e.button() == Qt.LeftButton:
            if self._dragged:
                self._finish_cable(e.scenePos())
            else:
                self.status.emit(QApplication_tr(
                    "Now click the other end: a port, a block (it gets a new "
                    "port) or empty space (cable end in the air) · Esc "
                    "cancels"))
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self._start is not None:
            self._cancel_cable()
            e.accept()
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        it = self.itemAt(e.scenePos(), self.views()[0].transform()
                         if self.views() else e.widget().transform())
        if it is not None and hasattr(it, "obj") and not it.isSelected():
            self.clearSelection()
            it.setSelected(True)
        self.context_requested.emit(e.screenPos())
        e.accept()


def QApplication_tr(text: str) -> str:
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.translate("SystemScene", text)


class SystemView(QGraphicsView):
    def __init__(self, scene: SystemScene):
        super().__init__(scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor(_bg())))
        self._pan = None

    part_dropped = Signal(str, QPointF)          # pieza de la librería

    def wheelEvent(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat("application/x-rh-part"):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat("application/x-rh-part"):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasFormat("application/x-rh-part"):
            spec = bytes(e.mimeData().data("application/x-rh-part")).decode()
            self.part_dropped.emit(
                spec, self.mapToScene(e.position().toPoint()))
            e.acceptProposedAction()
        else:
            super().dropEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self._pan = e.position()
            self.setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(
                int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(
                int(self.verticalScrollBar().value() - d.y()))
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pan is not None and e.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def fit(self) -> None:
        r = self.scene().itemsBoundingRect()
        if r.isNull():
            return
        self.fitInView(r.adjusted(-60, -60, 60, 60), Qt.KeepAspectRatio)
        if self.transform().m11() > 1.6:
            self.resetTransform()
            self.scale(1.6, 1.6)
            self.centerOn(r.center())


# ===================================================================
#  Widget del modo
# ===================================================================
class SystemModeWidget(QWidget):
    changed = Signal()
    status = Signal(str)
    open_panel_requested = Signal(object)        # SystemBlock (caja)
    generate_requested = Signal()
    drc_requested = Signal()                # planchas y ensamblajes
    open_assembly_requested = Signal(object)     # SystemLink

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        # el host inyecta: listas de partes de las librerías
        self.list_cables = lambda: []            # [CablePart]
        self.list_connectors = lambda: []        # [Part]
        self.libraries = lambda: []              # [ComponentLibrary]
        self.find_part = lambda pn: None         # conector por PN
        self.find_mates = lambda pn: []          # parejas de un PN
        self.find_component = lambda spec: None  # pieza arrastrada
        self._last_cable = ""                    # PN del último cable
        self._loading = False
        self._sel = None
        self.design = SystemDesign()
        # deshacer / rehacer y portapapeles propios del esquema
        self._history = SnapshotHistory(self.design.to_dict())
        self._clip = None
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self._commit_snapshot)
        self.scene = SystemScene(self.design)
        self.view = SystemView(self.scene)
        self.view.part_dropped.connect(self.on_drop)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # la ventana la sube a su fila de barras (ancho completo)
        self.toolbar = self._build_toolbar()
        root.addWidget(self.toolbar)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.view)
        split.addWidget(self._build_props())
        split.setStretchFactor(0, 1)
        split.setSizes([900, 340])
        root.addWidget(split, 1)
        self._empty = QLabel(self.tr(
            "<h3>System</h3>Start the design here: add the enclosures "
            "(NEMA or IP cabinet, junction box, or just a mounting plate "
            "inside a machine) and the field devices, give them ports "
            "(cable glands, bulkhead or device connectors) and join them "
            "with cables: <b>drag from a port</b> to another port, onto a "
            "block (it gets a new port) or to empty space (a cable end in "
            "the air). Connectors and cables can also be dragged from the "
            "library onto a block, a port or a cable.<br><br>Connectors start as the auxiliary "
            "<b>AUX-CONN</b> so you can sketch everything first; replace "
            "it with the real part (the DRC flags it until you do).<br><br>"
            "The panel of each enclosure and the assembly of each cable "
            "are generated from here, and updated when you change them "
            "here. Double click an enclosure to lay out its panel; double "
            "click a cable to draw its assembly."), self.view)
        self._empty.setWordWrap(True)
        self._empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._empty.setStyleSheet("color:#455a64; background: transparent;")
        self._empty.setFixedWidth(420)
        self._empty.move(30, 30)
        self._connect_scene()

    # ----- construcción ---------------------------------------------
    def _act(self, tb, text, slot, tip="", shortcut=None,
             icon=None) -> QAction:
        a = QAction(text, self)
        if icon is not None:
            a.setIcon(icon)
        a.setToolTip(tip or text)
        if shortcut:
            a.setShortcut(shortcut)
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a.triggered.connect(slot)
        tb.addAction(a)
        # el atajo vale con el modo visible aunque la barra esté fuera
        self.addAction(a)
        return a

    def _build_toolbar(self) -> QToolBar:
        from . import icons
        tb = QToolBar(self.tr("System"))
        tb.setObjectName("system_toolbar")
        theme.style_mode_toolbar(tb)
        self.act_select = self._act(tb, self.tr("Select"),
                                    lambda: self.set_tool("select"),
                                    self.tr("Select and move (S)"), "S",
                                    icons.select_icon())
        self.act_cable = self._act(tb, self.tr("Cable"),
                                   lambda: self.set_tool("cable"),
                                   self.tr("Join two ports with a cable (C)"),
                                   "C", icons.cable_icon())
        for a in (self.act_select, self.act_cable):
            a.setCheckable(True)
        self.act_select.setChecked(True)
        tb.addSeparator()
        self.act_add_enclosure = self._act(
            tb, self.tr("Enclosure"), self.add_enclosure,
            self.tr("Add an enclosure / panel (it gets its own plate "
                    "in Installation mode)"), icon=icons.enclosure_icon())
        self.act_add_device = self._act(
            tb, self.tr("Field device"), self.add_device,
            self.tr("Add a device outside the enclosures (motor, "
                    "sensor, another machine…)"), icon=icons.device_icon())
        self.act_add_inline = self._act(
            tb, self.tr("Inline joint"), self.add_inline,
            self.tr("Connector pair between two cables (e.g. a "
                    "Deutsch DT04 plugged into a DT06): each cable "
                    "gets its half"), icon=icons.joint_icon())
        self.act_add_port = self._act(
            tb, self.tr("Port"), self.add_port_to_selection,
            self.tr("Add a port to the selected block: cable gland, "
                    "bulkhead connector or device connector"),
            icon=icons.port_icon())
        self.act_rotate = self._act(
            tb, self.tr("Rotate"), self.rotate_selected,
            self.tr("Rotate the selected blocks 90° (R): enclosures, "
                    "devices, cable ends and inline joints, with their "
                    "ports"), "R", icons.rotate_icon())
        self.act_delete = self._act(tb, self.tr("Delete"),
                                    self.delete_selected,
                                    self.tr("Delete selection"),
                                    icon=icons.delete_icon())
        tb.addSeparator()
        self.act_fit = self._act(tb, self.tr("Fit"), lambda: self.view.fit(),
                                 self.tr("Fit the system in the view"),
                                 icon=icons.fit_icon())
        # el flujo (bajar, generar, revisar) al extremo derecho
        tb.addWidget(theme.toolbar_spacer())
        self.act_open = self._act(
            tb, self.tr("Open ▸"), self.open_selected,
            self.tr("Go down: enclosure → its panel (Installation); "
                    "cable → its assembly (Diagram)"),
            icon=icons.open_down_icon())
        self.act_generate = self._act(
            tb, self.tr("Generate"), self.generate_requested.emit,
            self.tr("Generate panels and assemblies: a panel for each "
                    "enclosure and an assembly for each cable, updating the "
                    "ones that changed here (it also runs when you leave "
                    "this mode)"), icon=icons.generate_icon())
        # paso principal del modo: resaltado con el acento del tema
        w = tb.widgetForAction(self.act_generate)
        if w is not None:
            w.setObjectName("primary_action")
        self.act_drc = self._act(
            tb, self.tr("DRC"), self.drc_requested.emit,
            self.tr("Design Rules Checker: auxiliary connectors not "
                    "replaced, pins vs conductors, mates… (Ctrl+Shift+D)"),
            icon=icons.drc_icon())
        return tb

    def tool_actions(self) -> list:
        """Acciones de la barra, para el menú Colocar de la ventana."""
        return [self.act_add_enclosure, self.act_add_device,
                self.act_add_inline, self.act_add_port, None,
                self.act_select, self.act_cable, None, self.act_delete,
                self.act_fit, None, self.act_open, self.act_generate,
                self.act_drc]

    def _build_props(self) -> QWidget:
        self.props = QStackedWidget()
        self.props.setMinimumWidth(300)
        # 0: nada
        w0 = QLabel(self.tr("Select a block or a cable."))
        w0.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        w0.setWordWrap(True)
        w0.setContentsMargins(8, 8, 8, 8)
        self.summary = w0
        self.props.addWidget(w0)

        # 1: bloque
        bw = QWidget()
        v = QVBoxLayout(bw)
        f = QFormLayout()
        self.b_title = QLabel()
        v.addWidget(self.b_title)
        self.b_ref = QLineEdit()
        self.b_name = QLineEdit()
        self.b_size = QComboBox()
        self.b_size.setEditable(True)
        self.b_w = QDoubleSpinBox()
        self.b_h = QDoubleSpinBox()
        for sp in (self.b_w, self.b_h):
            sp.setRange(10, 5000)
            sp.setDecimals(1)
            sp.setSingleStep(10)
            sp.setSuffix(" mm")
        f.addRow(self.tr("Reference"), self.b_ref)
        f.addRow(self.tr("Name"), self.b_name)
        self.b_size_label = QLabel(self.tr("Enclosure"))
        f.addRow(self.b_size_label, self.b_size)
        f.addRow(self.tr("Block width"), self.b_w)
        f.addRow(self.tr("Block height"), self.b_h)
        v.addLayout(f)
        v.addWidget(QLabel(self.tr("Ports:")))
        # lista de puertos y, debajo, los datos del elegido uno sobre otro
        # (el panel es angosto: una tabla ancha no se alcanza a leer)
        self.b_ports = QTableWidget(0, 1)
        self.b_ports.horizontalHeader().setVisible(False)
        self.b_ports.setEditTriggers(QTableWidget.NoEditTriggers)
        self.b_ports.setSelectionBehavior(QTableWidget.SelectRows)
        self.b_ports.setSelectionMode(QTableWidget.SingleSelection)
        self.b_port_form = QWidget()
        self.b_port_rows = QFormLayout(self.b_port_form)
        self.b_port_rows.setContentsMargins(0, 0, 0, 0)
        self.b_port_form.setToolTip(self.tr(
            "On the block: gland size or connector of the device. Cable "
            "gets: the mating connector crimped on the cable (taken from "
            "the library, e.g. DT06-4S for a DT04-4P). On a gland it is the "
            "connector crimped on the cable inside the enclosure; empty = "
            "loose conductors landed on terminals."))
        self.b_ports.verticalHeader().setVisible(False)
        self.b_ports.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        v.addWidget(self.b_ports)
        v.addWidget(self.b_port_form)
        # vista previa del puerto elegido: el conector, no su pinout
        self.b_preview = QLabel()
        self.b_preview.setAlignment(Qt.AlignCenter)
        self.b_preview.setMinimumHeight(70)
        self.b_preview_text = QLabel()
        self.b_preview_text.setWordWrap(True)
        self.b_preview_text.setAlignment(Qt.AlignCenter)
        v.addWidget(self.b_preview)
        v.addWidget(self.b_preview_text)
        # backshell del conector del cable y el codo que va sobre él
        self.b_shell_box = QWidget()
        sf = QFormLayout(self.b_shell_box)
        sf.setContentsMargins(0, 0, 0, 0)
        self.b_shell_btn = QPushButton()
        self.b_shell_btn.clicked.connect(lambda: self._choose_port_shell())
        self.b_elbow_btn = QPushButton()
        self.b_elbow_btn.clicked.connect(
            lambda: self._choose_port_shell(adapter=True))
        for btn in (self.b_shell_btn, self.b_elbow_btn):
            btn.setStyleSheet("text-align:left; padding:3px 6px;")
        sf.addRow(self.tr("Backshell"), self.b_shell_btn)
        sf.addRow(self.tr("Backshell adapter"), self.b_elbow_btn)
        self.b_shell_box.hide()
        v.addWidget(self.b_shell_box)
        # prensaestopas elegido: el conector que se le crimpa al cable
        # adentro de la caja (la columna de la tabla suele quedar oculta)
        self.b_inner_box = QWidget()
        ib = QVBoxLayout(self.b_inner_box)
        ib.setContentsMargins(0, 0, 0, 0)
        ib.addWidget(QLabel(self.tr(
            "Connector crimped on the cable inside the enclosure:")))
        self.b_inner = None
        self.b_inner_pick = QPushButton(self.tr("Choose connector…"))
        self.b_inner_pick.clicked.connect(lambda: None)
        ib.addWidget(self.b_inner_pick)
        self.b_inner_box.hide()
        v.addWidget(self.b_inner_box)
        self.b_ports.currentCellChanged.connect(
            lambda *_: self._update_port_preview())
        row = QHBoxLayout()
        b_add = QPushButton(self.tr("+ Port"))
        b_add.clicked.connect(self.add_port_to_selection)
        b_del = QPushButton(self.tr("Remove port"))
        b_del.clicked.connect(self._remove_port)
        row.addWidget(b_add)
        row.addWidget(b_del)
        v.addLayout(row)
        self.b_open = QPushButton()
        self.b_open.clicked.connect(self.open_selected)
        v.addWidget(self.b_open)
        for wdg in (self.b_ref, self.b_name):
            wdg.editingFinished.connect(self._apply_block)
        self.b_size.activated.connect(self._apply_block)
        self.b_size.lineEdit().editingFinished.connect(self._apply_block)
        for sp in (self.b_w, self.b_h):
            sp.editingFinished.connect(self._apply_block)
        self.props.addWidget(bw)

        # 2: cable
        lw = QWidget()
        v = QVBoxLayout(lw)
        self.l_title = QLabel()
        self.l_title.setWordWrap(True)
        v.addWidget(self.l_title)
        f = QFormLayout()
        self.l_ref = QLineEdit()
        self.l_part = QPushButton()
        self.l_part.setToolTip(self.tr("Choose the cable from the libraries "
                                       "(also with right click on the cable)"))
        self.l_part.clicked.connect(lambda: self.assign_cable())
        self.l_len = QDoubleSpinBox()
        self.l_len.setRange(0, 100000)
        self.l_len.setDecimals(2)
        self.l_len.setSuffix(" m")
        self.l_len.setSpecialValueText(self.tr("not set"))
        f.addRow(self.tr("Reference"), self.l_ref)
        f.addRow(self.tr("Cable"), self.l_part)
        f.addRow(self.tr("Length"), self.l_len)
        self.l_od = QDoubleSpinBox()
        self.l_od.setRange(0, 200)
        self.l_od.setDecimals(1)
        self.l_od.setSuffix(" mm")
        self.l_od.setSpecialValueText(self.tr("not set"))
        self.l_od.setToolTip(self.tr("Outer diameter of the cable: it is "
                                     "drawn to scale with it and "
                                     "checked against the clamping range "
                                     "of the glands it goes through."))
        f.addRow(self.tr("Outer Ø"), self.l_od)
        v.addLayout(f)
        self.l_asm = QLabel()
        self.l_asm.setWordWrap(True)
        v.addWidget(self.l_asm)
        self.l_open = QPushButton(self.tr("Open cable assembly ▸"))
        self.l_open.clicked.connect(self.open_selected)
        v.addWidget(self.l_open)
        v.addStretch(1)
        self.l_ref.editingFinished.connect(self._apply_link)
        self.l_len.editingFinished.connect(self._apply_link)
        self.l_od.editingFinished.connect(self._apply_link)
        self.props.addWidget(lw)
        return self.props

    # ----- proyecto ---------------------------------------------------
    def set_project(self, project) -> None:
        self.project = project
        self.design = project.system if project is not None else SystemDesign()
        if project is not None:
            adopt_panels(project, enclosure_block_size)
            fit_enclosures(project)
        normalize_free_ends(self.design, self.find_mates)
        self.scene.selectionChanged.disconnect()
        self.scene = SystemScene(self.design)
        self.view.setScene(self.scene)
        self._connect_scene()
        self._update_empty()
        self.view.fit()
        self._reset_history()

    def _connect_scene(self) -> None:
        sc = self.scene
        sc.find_part = lambda pn: self.find_part(pn)
        set_part_lookup(lambda pn: self.find_part(pn), self._find_shell)
        sc.changed.connect(self._on_changed)
        sc.selection_info.connect(self._show_props)
        sc.status.connect(self.status.emit)
        sc.open_block.connect(self._open_block)
        sc.open_link.connect(self.open_assembly_requested.emit)
        sc.link_requested.connect(self._create_link)
        sc.link_to_block.connect(self._link_to_block)
        sc.link_to_free.connect(self._link_to_free)
        sc.ends_dropped.connect(
            lambda a, b: QTimer.singleShot(0, lambda: self.join_ends(a, b)))
        sc.end_on_port.connect(
            lambda f, b, p: QTimer.singleShot(
                0, lambda: self.attach_end(f, b, p)))
        sc.context_requested.connect(self._context_menu)

    def _update_empty(self) -> None:
        self._empty.setVisible(self.design.is_empty())

    def _on_changed(self) -> None:
        self._update_empty()
        self._snap_timer.start(300)
        self.changed.emit()

    # ----- deshacer / rehacer ------------------------------------------
    def _reset_history(self) -> None:
        self._snap_timer.stop()
        self._history.reset(self.design.to_dict())

    def _commit_snapshot(self) -> None:
        self._history.commit(self.design.to_dict())

    def _restore(self, state: dict) -> None:
        fresh = SystemDesign.from_dict(copy.deepcopy(state))
        # la plancha y el ensamblaje generados no se deshacen: si no, al
        # volver a generar saldría otra plancha para la misma caja
        panels = {b.id: b.panel_id for b in self.design.blocks}
        asms = {ln.id: ln.assembly for ln in self.design.links}
        for b in fresh.blocks:
            b.panel_id = panels.get(b.id) or b.panel_id
        for ln in fresh.links:
            ln.assembly = asms.get(ln.id) or ln.assembly
        # el mismo objeto (es el del proyecto): se cambia su contenido
        self.design.blocks = fresh.blocks
        self.design.links = fresh.links
        self.scene.rebuild()
        self._show_props(self._sel_after_restore())
        self._update_empty()
        self.changed.emit()

    def _sel_after_restore(self):
        sel = self.scene.selected_objects()
        return sel[0] if len(sel) == 1 else None

    def undo(self) -> bool:
        self._snap_timer.stop()
        state = self._history.undo(self.design.to_dict())
        if state is not None:
            self._restore(state)
        return state is not None

    def redo(self) -> bool:
        self._snap_timer.stop()
        state = self._history.redo(self.design.to_dict())
        if state is not None:
            self._restore(state)
        return state is not None

    # ----- copiar / cortar / pegar -------------------------------------
    def copy_selection(self) -> int:
        """Copia los bloques elegidos y los cables que van entre ellos."""
        blocks = [o for o in self.scene.selected_objects()
                  if isinstance(o, SystemBlock)]
        ids = {b.id for b in blocks}
        links = [ln for ln in self.design.links
                 if ln.a_block in ids and ln.b_block in ids]
        if not blocks:
            return 0
        self._clip = {"blocks": [b.to_dict() for b in blocks],
                      "links": [ln.to_dict() for ln in links]}
        self.status.emit(self.tr("{0} items copied").format(len(blocks)))
        return len(blocks)

    def cut_selection(self) -> None:
        if self.copy_selection():
            self.delete_selected()

    def paste(self) -> int:
        """Pega lo copiado, corrido un poco, con referencias e ids nuevos;
        cada caja pegada tendrá su propia plancha y cada cable su propio
        ensamblaje al generar."""
        if not self._clip:
            return 0
        n = getattr(self, "_paste_count", 0) + 1
        self._paste_count = n
        off = GRID * 4 * n
        bmap, pmap = {}, {}
        new_ids = []
        for bd in self._clip["blocks"]:
            b = SystemBlock.from_dict(copy.deepcopy(bd))
            new = new_id()
            bmap[b.id] = new
            b.id = new
            for p in b.ports:
                new_p = new_id()
                pmap[(bd["id"], p.id)] = new_p
                p.id = new_p
            b.ref = self.design.next_ref(b.kind)
            b.panel_id = ""
            b.x, b.y = b.x + off, b.y + off
            self.design.add_block(b)
            new_ids.append(b.id)
        for ld in self._clip["links"]:
            ln = SystemLink.from_dict(copy.deepcopy(ld))
            ln.id = new_id()
            ln.ref = self.design.next_link_ref()
            ln.assembly = ""
            ln.a_port = pmap[(ln.a_block, ln.a_port)]
            ln.b_port = pmap[(ln.b_block, ln.b_port)]
            ln.a_block, ln.b_block = bmap[ln.a_block], bmap[ln.b_block]
            self.design.add_link(ln)
            new_ids.append(ln.id)
        self.scene.rebuild()
        self.scene.clearSelection()
        for i in new_ids:
            it = self.scene.item_for(i)
            if it is not None:
                it.setSelected(True)
        self._on_changed()
        self.status.emit(self.tr("{0} items pasted").format(len(new_ids)))
        return len(new_ids)

    def refresh(self) -> None:
        if self.project is not None:
            fit_enclosures(self.project)   # la plancha pudo cambiar
        self.scene.rebuild()
        self._update_empty()

    def set_tool(self, tool: str) -> None:
        self.scene.set_tool(tool)
        self.act_select.setChecked(tool == "select")
        self.act_cable.setChecked(tool == "cable")

    # ----- altas ------------------------------------------------------
    def _free_spot(self, w: float, h: float) -> tuple[float, float]:
        if not self.design.blocks:
            return 0.0, 0.0
        right = max(b.x + b.w for b in self.design.blocks)
        top = min(b.y for b in self.design.blocks)
        return _snap(right + 120), _snap(top)

    def add_enclosure(self) -> SystemBlock:
        ref = self.design.next_ref(BLOCK_ENCLOSURE)
        x, y = self._free_spot(220, 160)
        w, h = enclosure_block_size("nema-24x20")
        b = SystemBlock(ref, BLOCK_ENCLOSURE, name=self.tr("Control panel"),
                        part_number="nema-24x20", x=x, y=y, w=w, h=h)
        b.add_port("gland", "PG13.5", "bottom")
        self._add_block(b)
        return b

    def add_device(self) -> SystemBlock:
        ref = self.design.next_ref(BLOCK_DEVICE)
        x, y = self._free_spot(140, 90)
        b = SystemBlock(ref, BLOCK_DEVICE, name=self.tr("Device"), x=x,
                        y=y + 220, w=140, h=90)
        b.add_port("connector", "", "top")
        self._add_block(b)
        return b

    def add_inline(self) -> SystemBlock | None:
        """Unión en línea: par de conectores pareja entre dos cables."""
        dlg = QDialog(self)
        dlg.setWindowTitle(self.tr("Inline joint"))
        f = QFormLayout(dlg)
        cb = QComboBox()
        cb.setEditable(True)
        seen: set = set()
        for c in self.list_connectors():
            for m in self.find_mates(c.part_number):
                key = frozenset((c.part_number, m))
                if key in seen:
                    continue
                seen.add(key)
                cb.addItem(f"{c.part_number}  ↔  {m}", (c.part_number, m))
        f.addRow(QLabel(self.tr("Connector of the first cable and its mate "
                                "on the second cable:")))
        f.addRow(self.tr("Pair"), cb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return None
        data = cb.currentData() if cb.currentIndex() >= 0 and \
            cb.currentText() == cb.itemText(cb.currentIndex()) else None
        if data:
            pn, mate = data
        else:
            pn = cb.currentText().strip()
            mate = suggest_mate(pn, self.find_mates)
        return self._make_inline(pn, mate)

    def _make_inline(self, pn: str, mate: str) -> SystemBlock:
        ref = self.design.next_ref(BLOCK_INLINE)
        x, y = self._free_spot(110, 60)
        b = SystemBlock(ref, BLOCK_INLINE, x=x, y=y + 120, w=120, h=60)
        # cada lado: el conector del bloque es la pareja del que lleva el
        # cable de ese lado
        b.add_port(PORT_CONNECTOR, mate or pn, "left", name="A").mate = pn
        b.add_port(PORT_CONNECTOR, pn, "right", name="B").mate = mate or pn
        self._add_block(b)
        return b

    def _add_block(self, b: SystemBlock) -> None:
        self.design.add_block(b)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._on_changed()
        self.view.fit()

    def add_port_to_selection(self) -> None:
        b = self._sel if isinstance(self._sel, SystemBlock) else None
        if b is None:
            self.status.emit(self.tr("Select an enclosure or a device first"))
            return
        kind = "gland" if b.kind == BLOCK_ENCLOSURE else "connector"
        b.add_port(kind, "PG13.5" if kind == "gland" else "",
                   "bottom" if b.kind == BLOCK_ENCLOSURE else "top")
        self.scene.refresh_all()
        self._show_props(b)
        self._on_changed()

    def _remove_port(self) -> None:
        b = self._sel if isinstance(self._sel, SystemBlock) else None
        row = self.b_ports.currentRow()
        if b is None or not (0 <= row < len(b.ports)):
            return
        self.design.remove_port(b, b.ports[row].id)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._on_changed()

    def _free_gland(self, b, p):
        """Un prensaestopas lleva un solo cable: si ya tiene uno, la caja
        recibe otro igual en el mismo lado."""
        if p.kind == PORT_GLAND and self.design.links_at(b.id, p.id):
            return b.add_port(PORT_GLAND, p.part_number, p.side), True
        return p, False

    def _inside_pair(self, ba, pa, bb, pb):
        """(caja, prensaestopas, equipo, puerto) si uno de los extremos es un
        prensaestopas de una caja y el otro un puerto de un equipo que está
        dentro de esa caja; None si no."""
        for e, g, d, q in ((ba, pa, bb, pb), (bb, pb, ba, pa)):
            if e.kind == BLOCK_ENCLOSURE and g.kind == PORT_GLAND \
                    and d.kind == BLOCK_DEVICE \
                    and enclosure_of(self.design, d) is e:
                return e, g, d, q
        return None

    def _plug_inside(self, enc, gland, dev, port) -> None:
        """Del prensaestopas al equipo de adentro de la caja no va un cable
        nuevo: el conector crimpado adentro del cable se enchufa en él."""
        for b, g in self.design.glands_into(dev.id, port.id):
            if g is not gland:
                g.inner = ""
        plug_inside(self.design, gland, dev, port, self.find_mates)
        self.scene.rebuild()
        self.scene.select_object(enc.id)
        self._on_changed()
        self.status.emit(self.tr(
            "{0}: the cable gets {1} inside the enclosure, plugged into "
            "{2}:{3}").format(gland.name, gland.mate or "?", dev.ref,
                              port.name))

    def _create_link(self, ba, pa, bb, pb, join: bool = True):
        pair = self._inside_pair(ba, pa, bb, pb)
        if pair is not None:
            self._plug_inside(*pair)
            return None
        if (join and ba is not bb and ba.kind == BLOCK_FREE
                and bb.kind == BLOCK_FREE):
            # de un extremo de cable a otro: se enchufan sus conectores
            self.join_ends(ba, bb)
            return None
        # se tira desde el extremo al aire hasta un prensaestopas: el cable
        # entra por ahí (desde el prensaestopas hasta el extremo, en cambio,
        # es un cable nuevo que se une en línea)
        if (join and ba.kind == BLOCK_FREE and pb.kind == PORT_GLAND
                and bb.kind != BLOCK_FREE and self.design.links_at(ba.id)):
            return self.attach_end(ba, bb, pb)
        # sale con el cable sin definir (como el conector auxiliar): el real
        # se asigna después con clic derecho → Asignar cable
        pa, new_a = self._free_gland(ba, pa)
        pb, new_b = self._free_gland(bb, pb)
        # a un extremo de cable le llega otro cable: es una unión en línea
        joined = []
        for which in ("a", "b"):
            blk = ba if which == "a" else bb
            if blk.kind == BLOCK_FREE and self.design.links_at(blk.id):
                port = free_to_joint(self.design, blk, self.find_mates)
                if port is not None:
                    joined.append(blk.ref)
                    if which == "a":
                        pa = port
                    else:
                        pb = port
        if new_a or new_b:
            self.status.emit(self.tr("That gland already has a cable: a new "
                                     "one was added to the enclosure"))
        ln = SystemLink(self.design.next_link_ref(), ba.id, pa.id, bb.id,
                        pb.id)
        self.design.add_link(ln)
        self.scene.rebuild()
        self.scene.select_object(ln.id)
        self._on_changed()
        self.status.emit(self.tr("Cable {0}: {1}").format(
            ln.ref, self.design.describe(ln)))
        if joined:
            self.status.emit(self.tr(
                "Two cables meet there: the cable end is now the inline "
                "joint {0}").format(", ".join(joined)))
        return ln

    def attach_end(self, free: SystemBlock, block: SystemBlock, port):
        """Lleva el extremo al aire de un cable a un puerto (un prensaestopas
        de una caja, el conector libre de un equipo)."""
        if free not in self.design.blocks or block not in self.design.blocks:
            return None
        port, new = self._free_gland(block, port)
        ref = free.ref
        ln = attach_free_end(self.design, free, block, port)
        if ln is None:
            if new:
                self.design.remove_port(block, port.id)
            self.status.emit(self.tr("{0} can't be taken to {1}:{2}").format(
                ref, block.ref, port.name))
            return None
        self.scene.rebuild()
        self.scene.select_object(ln.id)
        self._on_changed()
        self.status.emit(self.tr("Cable {0} now ends at {1}:{2}").format(
            ln.ref, block.ref, port.name))
        if new:
            self.status.emit(self.tr("That gland already has a cable: a new "
                                     "one was added to the enclosure"))
        return ln

    def join_ends(self, a: SystemBlock, b: SystemBlock):
        """Enchufa entre sí los conectores de dos extremos de cable: quedan
        como una unión en línea, sin cable nuevo."""
        ra, rb = a.ref, b.ref
        joint, ok = join_free_ends(self.design, a, b, self.find_mates)
        if joint is None:
            self.status.emit(self.tr(
                "Only two cable ends with one cable each can be plugged "
                "together"))
            return None
        ca, cb = (p.mate for p in joint.ports)
        ga, gb = spec_for(ca).gender, spec_for(cb).gender
        if ok and ga and ga == gb and not (is_placeholder(ca)
                                           or is_placeholder(cb)):
            ok = False
        self.scene.rebuild()
        self.scene.select_object(joint.id)
        self._on_changed()
        msg = self.tr("{0} and {1} plugged together: inline joint {2} "
                      "({3} ↔ {4})").format(ra, rb, joint.ref, ca, cb)
        if not ok:
            msg += " · " + self.tr("warning: {0} and {1} are not a mating "
                                   "pair").format(ca, cb)
        self.status.emit(msg)
        return joint

    def _link_to_block(self, ba, pa, blk, pos) -> None:
        """Cable soltado sobre un bloque: puerto nuevo en su lado más
        cercano (prensaestopas en una caja, conector en un equipo)."""
        if blk.kind in (BLOCK_FREE, BLOCK_INLINE):
            # extremo: se vuelve unión; unión: al puerto libre más cercano
            free = [q for q in blk.ports
                    if not self.design.links_at(blk.id, q.id)]
            if blk.kind == BLOCK_FREE or not free:
                self._create_link(ba, pa, blk, blk.ports[0])
                return
            port = min(free, key=lambda q: (
                (blk.port_pos(q)[0] - pos.x()) ** 2
                + (blk.port_pos(q)[1] - pos.y()) ** 2))
            self._create_link(ba, pa, blk, port)
            return
        kind = PORT_GLAND if blk.kind == BLOCK_ENCLOSURE else PORT_CONNECTOR
        port = blk.add_port(kind, "PG13.5" if kind == PORT_GLAND else "",
                            nearest_side(blk, pos.x(), pos.y()))
        if self._inside_pair(ba, pa, blk, port) is not None:
            self._plug_inside(*self._inside_pair(ba, pa, blk, port))
            return
        if self._create_link(ba, pa, blk, port) is None:
            blk.ports.remove(port)
            self.scene.refresh_all()

    def _link_to_free(self, ba, pa, pos) -> None:
        """Cable soltado al aire: termina en un extremo libre con el
        conector auxiliar, para elegir después su conector real."""
        blk = free_end_block(self.design, pos.x(), pos.y(),
                             ba.port_pos(pa), self.tr("Cable end"))
        self.scene.rebuild()
        if self._create_link(ba, pa, blk, blk.ports[0], join=False) is None:
            self.design.remove_block(blk.id)
            self.scene.rebuild()
            return
        self.status.emit(self.tr(
            "Cable end {0}: choose its connector in the ports table, or "
            "drop one from the library on it; drag from its connector to "
            "another cable end to plug them together").format(blk.ref))

    # ----- soltar piezas de la librería ------------------------------
    def on_drop(self, spec: str, pos) -> None:
        part = self.find_component(spec)
        if part is None:
            return
        kind = getattr(part, "kind", "")
        if kind == "cable":
            ln = self.scene.link_at(pos)
            if ln is None:
                self.status.emit(self.tr(
                    "Drop the cable on a cable of the system (to join two "
                    "ports, drag from one port to the other)"))
                return
            self._set_link_part(ln, part)
            self._last_cable = part.part_number
            self.scene.refresh_all()
            self.scene.select_object(ln.id)
            self._show_props(ln)
            self._on_changed()
            return
        if kind == "enclosure":
            self._drop_enclosure(part, pos)
            return
        if kind == "fielddevice":
            self._drop_device(part, pos)
            return
        if kind != "connector":
            return
        if getattr(part, "library", "") == BUILTIN_PANEL_DEVICES:
            self.status.emit(self.tr(
                "{0} is a panel device: it goes on the plate of an enclosure "
                "(Installation mode)").format(part.part_number))
            return
        pn = part.part_number
        loose = added = False
        b, p = self.scene.port_at(pos)
        if p is None:
            b = self.scene.block_at(pos)
            if b is None:
                # en el vacío: el conector suelto (extremo de cable), para
                # jalar desde él el cable hasta donde va
                b = free_end_block(self.design, pos.x(), pos.y(),
                                   (pos.x() + 1, pos.y()),
                                   self.tr("Cable end"))
                self.scene.rebuild()
                p = b.ports[0]
                loose = True
            elif b.kind in (BLOCK_FREE, BLOCK_INLINE) and b.ports:
                # el extremo o la unión ya tienen sus conectores
                p = min(b.ports, key=lambda q: (
                    (b.port_pos(q)[0] - pos.x()) ** 2
                    + (b.port_pos(q)[1] - pos.y()) ** 2))
            else:
                p = b.add_port(
                    PORT_BULKHEAD if b.kind == BLOCK_ENCLOSURE
                    else PORT_CONNECTOR, "",
                    nearest_side(b, pos.x(), pos.y()))
                added = True
        elif p.kind == PORT_GLAND:
            if not is_wall(part):
                self.status.emit(self.tr(
                    "{0} is a cable connector: the wall of an enclosure "
                    "takes a panel one").format(pn))
                return
            # un conector sobre un prensaestopas lo vuelve pasamuros
            p.kind = PORT_BULKHEAD
            p.part_number, p.mate = PLACEHOLDER_PN, ""
        # en una unión se cambia el del cable de ese lado
        field = "mate" if b.kind == BLOCK_INLINE else "part_number"
        place = connector_place(b, p, field)
        if not fits_place(part, place):
            if loose:
                self.design.remove_block(b.id)
            elif added:
                self.design.remove_port(b, p.id)
            self.scene.rebuild()
            from ..model.compat import MOUNT_SURFACE, mount_class
            if place == PLACE_PANEL:
                msg = self.tr("{0} is a cable connector: the wall of an "
                              "enclosure takes a panel one").format(pn)
            elif mount_class(part) == MOUNT_SURFACE:
                msg = self.tr("{0} is a fixed (surface-mounted) connector: "
                              "it goes on a device, not on a cable").format(pn)
            else:
                msg = self.tr("{0} is a panel connector: it goes on the "
                              "wall of an enclosure or on a device, not on a "
                              "cable").format(pn)
            self.status.emit(msg)
            return
        self._set_port(p, **{field: pn})
        self.scene.refresh_all()
        self.scene.select_object(b.id)
        self._show_props(b)
        if loose:
            self.status.emit(self.tr(
                "Connector {0} ({1}): drag from its port to where the cable "
                "goes").format(pn, b.ref))
            return
        self.status.emit(self.tr("{0}:{1} → {2}").format(b.ref, p.name, pn)
                         + (f" · ↔ {p.mate}" if p.mate else ""))

    def _drop_enclosure(self, enc, pos) -> None:
        """Gabinete de la librería: sobre un gabinete lo cambia de tipo; en
        el vacío crea uno nuevo con sus salidas de cable."""
        b = self.scene.block_at(pos)
        if b is not None and b.kind != BLOCK_ENCLOSURE:
            self.status.emit(self.tr(
                "Drop the enclosure on an enclosure or on empty space"))
            return
        if b is None:
            w, h = enclosure_block_size(enc.part_number) or (220.0, 160.0)
            b = SystemBlock(self.design.next_ref(BLOCK_ENCLOSURE),
                            BLOCK_ENCLOSURE, name=self.tr("Control panel"),
                            x=_snap(pos.x() - w / 2), y=_snap(pos.y() - h / 2),
                            w=w, h=h)
            if not enc.ports:
                b.add_port(PORT_GLAND, "PG13.5", "bottom")
            self.design.add_block(b)
        else:
            size = enclosure_block_size(enc.part_number)
            if size:
                resize_block(self.design, b, *size)
        apply_enclosure(self.design, b, enc)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._show_props(b)
        self._on_changed()
        self.status.emit(self.tr("{0}: {1}").format(b.ref, enc.label()))

    def _drop_device(self, part, pos) -> None:
        """Equipo de la librería: sobre un equipo lo cambia por ese; en el
        vacío o dentro de una caja, uno nuevo con sus conectores."""
        b = self.scene.block_at(pos)
        if b is None or b.kind != BLOCK_DEVICE:
            b = self.design.add_block(SystemBlock(
                self.design.next_ref(BLOCK_DEVICE), BLOCK_DEVICE,
                name=part.description or part.part_number,
                x=_snap(pos.x() - part.width / 2),
                y=_snap(pos.y() - part.height / 2)))
        apply_device(self.design, b, part, self.find_mates)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._show_props(b)
        self._on_changed()
        self.status.emit(self.tr("{0}: {1}").format(b.ref, part.part_number))

    def _ask_cable(self, current: str = "", title: str = ""):
        """Selector visual del cable de la librería. None = sin definir,
        False = cancelado."""
        from .cablepicker import CablePickerDialog
        dlg = CablePickerDialog(self.list_cables(),
                                current or self._last_cable, self, title)
        if dlg.exec() != QDialog.Accepted:
            return False
        return dlg.choice()

    def ask_connector(self, current: str = "", title: str = "",
                      mate_with: str = "", empty_label: str = "",
                      place: str = "any"):
        """Selector visual del conector (sólo los que van en ``place``:
        panel, cable o cualquiera). Devuelve el PN ("" = la opción vacía)
        o None si se cancela."""
        from .connpicker import ConnectorPickerDialog
        dlg = ConnectorPickerDialog(
            self.list_connectors(), current, self, title,
            mate_with=mate_with, find_mates=self.find_mates,
            find_part=self.find_part, empty_label=empty_label, place=place)
        if dlg.exec() != QDialog.Accepted:
            return None
        return dlg.choice()

    def _connector_target(self, b: SystemBlock, port):
        """(campo, actual, con qué se enchufa, título, opción vacía) del
        conector que se elige en ese puerto."""
        if port.kind == PORT_GLAND:
            inside = self.design.port_by_tag(port.inner)[1] \
                if port.inner else None
            return ("mate", port.mate,
                    inside.part_number if inside is not None else "", self.tr(
                "Connector of the cable inside the enclosure ({0})").format(
                    port.name), self.tr("Loose conductors"))
        if b.kind == BLOCK_INLINE:
            lns = self.design.links_at(b.id, port.id)
            ref = lns[0].ref if lns else port.name
            return ("mate", port.mate, port.part_number,
                    self.tr("Connector of cable {0} at {1}").format(
                        ref, b.ref), "")
        if b.kind == BLOCK_FREE:
            return ("part_number", port.part_number, "",
                    self.tr("Connector of {0}").format(b.ref), "")
        return ("part_number", port.part_number, port.mate,
                self.tr("Connector {0} of {1}").format(port.name, b.ref), "")

    def change_connector(self, b: SystemBlock, port) -> bool:
        """Elige con el selector visual el conector de ese puerto (en una
        unión, el del cable de ese lado: el otro lado lo acompaña)."""
        field, cur, mate_with, title, empty = self._connector_target(b, port)
        pn = self.ask_connector(cur, title, mate_with, empty,
                                connector_place(b, port, field))
        if pn is None:
            return False
        if field == "part_number" and not pn:
            pn = PLACEHOLDER_PN
        if pn == cur:
            return False
        self._set_port(port, **{field: pn})
        if self._sel is b:
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self.status.emit(self.tr("{0}: {1}").format(b.ref, pn or empty))
        return True

    def rotate_selected(self) -> int:
        blocks = [o for o in self.scene.selected_objects()
                  if isinstance(o, SystemBlock)]
        for b in blocks:
            rotate_block(self.design, b)
        if blocks:
            ids = [b.id for b in blocks]
            self.scene.rebuild()
            for i in ids:
                it = self.scene.item_for(i)
                if it is not None:
                    it.setSelected(True)
            self._on_changed()
        return len(blocks)

    def selected_links(self) -> list:
        return [o for o in self.scene.selected_objects()
                if isinstance(o, SystemLink)]

    def assign_cable(self, links=None) -> None:
        """Asigna un cable de la librería (o lo deja sin definir) a los
        cables seleccionados."""
        links = list(links) if links is not None else self.selected_links()
        if not links:
            return
        title = (self.tr("Assign cable to {0}").format(links[0].ref)
                 if len(links) == 1 else
                 self.tr("Assign cable to {0} cables").format(len(links)))
        part = self._ask_cable(links[0].part_number, title)
        if part is False:
            return
        for ln in links:
            if part is None:
                self._clear_link_part(ln)
            else:
                self._set_link_part(ln, part)
        if part is not None:
            self._last_cable = part.part_number
        self.scene.refresh_all()
        if len(links) == 1:
            self._show_props(links[0])
        self._on_changed()
        self.status.emit(
            self.tr("{0}: cable {1}").format(
                ", ".join(ln.ref for ln in links), part.part_number)
            if part is not None else
            self.tr("{0}: cable not defined yet").format(
                ", ".join(ln.ref for ln in links)))

    @staticmethod
    def _clear_link_part(ln: SystemLink) -> None:
        ln.part_number = ln.library = ln.cable_type = ""
        ln.gauge = "22"
        ln.conductor_colors = []
        ln.od_mm = 0.0
        ln.core_od_mm = 0.0

    @staticmethod
    def _set_link_part(ln: SystemLink, part) -> None:
        ln.part_number = part.part_number
        ln.library = getattr(part, "library", "")
        ln.cable_type = part.type_label()
        ln.gauge = part.gauge
        ln.conductor_colors = list(part.conductor_colors)
        if getattr(part, "od_mm", 0):
            ln.od_mm = part.od_mm
        ln.core_od_mm = float(getattr(part, "core_od_mm", 0) or 0)

    # ----- borrar / abrir ---------------------------------------------
    def delete_selected(self) -> int:
        objs = self.scene.selected_objects()
        for o in objs:
            if isinstance(o, SystemBlock):
                self.design.remove_block(o.id)
            elif isinstance(o, SystemLink):
                self.design.remove_link(o.id)
            elif isinstance(o, InnerLink):
                o.gland.inner = ""
        if objs:
            self.scene.rebuild()
            self._on_changed()
        return len(objs)

    def open_selected(self) -> None:
        o = self._sel
        if isinstance(o, SystemBlock):
            self._open_block(o)
        elif isinstance(o, SystemLink):
            self.open_assembly_requested.emit(o)

    def _open_block(self, b: SystemBlock) -> None:
        if b.kind == BLOCK_ENCLOSURE:
            self.open_panel_requested.emit(b)
        else:
            self.b_name.setFocus()

    def _context_menu(self, screen_pos) -> None:
        objs = self.scene.selected_objects()
        m = QMenu(self)
        if len(objs) == 1 and isinstance(objs[0], SystemBlock):
            b = objs[0]
            if b.kind == BLOCK_ENCLOSURE:
                m.addAction(self.tr("Open panel ▸"), self.open_selected)
            m.addAction(self.tr("Add port"), self.add_port_to_selection)
            ports = [q for q in b.ports
                     if q.kind != PORT_GLAND or b.kind == BLOCK_ENCLOSURE]
            if ports:
                m.addSeparator()
            for q in ports:
                field, cur, _, title, empty = self._connector_target(b, q)
                shown = (cur if not is_placeholder(cur) else
                         self.tr("auxiliary")) if cur else (empty or "—")
                if b.kind == BLOCK_FREE:
                    text = self.tr("Change connector ({0})…").format(shown)
                else:
                    text = title + f": {shown}…"
                m.addAction(text, lambda q=q: self.change_connector(b, q))
            if ports:
                m.addSeparator()
        if any(isinstance(o, SystemBlock) for o in objs):
            m.addAction(self.tr("Rotate 90°") + "\tR", self.rotate_selected)
        ends = [o for o in objs if isinstance(o, SystemBlock)
                and o.kind == BLOCK_FREE]
        if len(objs) == 2 and len(ends) == 2:
            m.addAction(self.tr("Plug the two cable ends together"),
                        lambda: self.join_ends(*ends))
        links = [o for o in objs if isinstance(o, SystemLink)]
        if links:
            m.addAction(self.tr("Assign cable…"),
                        lambda: self.assign_cable(links))
        if len(objs) == 1 and isinstance(objs[0], SystemLink):
            m.addAction(self.tr("Open cable assembly ▸"), self.open_selected)
        if objs:
            m.addSeparator()
            m.addAction(self.tr("Delete"), self.delete_selected)
        else:
            m.addAction(self.tr("Enclosure"), self.add_enclosure)
            m.addAction(self.tr("Field device"), self.add_device)
        m.exec(screen_pos if screen_pos is not None else QCursor.pos())

    # ----- propiedades --------------------------------------------------
    def _show_props(self, obj) -> None:
        self._loading = True
        try:
            if isinstance(obj, SystemBlock):
                self._load_block(obj)
                self.props.setCurrentIndex(1)
            elif isinstance(obj, SystemLink):
                self._load_link(obj)
                self.props.setCurrentIndex(2)
            else:
                self._load_summary()
                self.props.setCurrentIndex(0)
        finally:
            self._loading = False
        self._sel = obj

    def _load_summary(self) -> None:
        d = self.design
        n_enc = sum(1 for b in d.blocks if b.kind == BLOCK_ENCLOSURE)
        n_dev = len(d.blocks) - n_enc
        total = sum(ln.length_mm for ln in d.links) / 1000
        self.summary.setText(
            "<b>" + self.tr("System") + "</b><br>"
            + self.tr("{0} enclosures · {1} devices · {2} cables ({3:.1f} m)")
            .format(n_enc, n_dev, len(d.links), total)
            + "<br><br>" + self.tr("Select a block or a cable."))

    def _load_block(self, b: SystemBlock) -> None:
        enc = b.kind == BLOCK_ENCLOSURE
        title = (self.tr("Enclosure / panel") if enc
                 else self.tr("Cable end") if b.kind == BLOCK_FREE
                 else self.tr("Inline joint") if b.kind == BLOCK_INLINE
                 else self.tr("Field device"))
        self.b_title.setText("<b>" + title + "</b>")
        self.b_ref.setText(b.ref)
        self.b_name.setText(b.name)
        self.b_size.clear()
        if enc:
            self.b_size_label.setText(self.tr("Enclosure"))
            self.b_size.addItem(self.tr("Custom size / no enclosure"), "")
            for key, label, *_ in panel_presets():
                self.b_size.addItem(
                    QCoreApplication.translate("presets", label), key)
            i = self.b_size.findData(b.part_number)
            if i >= 0:
                self.b_size.setCurrentIndex(i)
            else:
                self.b_size.setEditText(b.part_number)
        else:
            self.b_size_label.setText(self.tr("Part number"))
            for d in all_devices():
                self.b_size.addItem(d.part_number, d.part_number)
            self.b_size.setEditText(b.part_number)
        self.b_w.setValue(b.w)
        self.b_h.setValue(b.h)
        # una caja con plancha o de un tipo conocido ya tiene sus medidas
        known = real_size(self.project, b) is not None or (
            b.kind == BLOCK_DEVICE
            and find_device(b.part_number) is not None)
        for sp in (self.b_w, self.b_h):
            sp.setEnabled(not known)
            sp.setToolTip(self.tr("Real size: it comes from the library "
                                  "or from its panel") if known else "")
        self.b_open.setVisible(enc)
        self.b_open.setText(self.tr("Open panel of {0} ▸").format(b.ref))
        self._load_ports(b)

    def _port_kinds(self):
        return ((self.tr("Cable gland"), PORT_GLAND),
                (self.tr("Bulkhead connector"), PORT_BULKHEAD),
                (self.tr("Device connector"), PORT_CONNECTOR))

    def _port_caption(self, p) -> str:
        kind = dict((v, k) for k, v in self._port_kinds()).get(p.kind, "")
        pn = "" if is_placeholder(p.part_number) else p.part_number
        return " · ".join(x for x in (p.name, kind, pn) if x)

    def _load_ports(self, b: SystemBlock) -> None:
        self._ports_block = b
        t = self.b_ports
        keep = t.currentRow()
        t.blockSignals(True)
        t.setRowCount(len(b.ports))
        for r, p in enumerate(b.ports):
            t.setItem(r, 0, QTableWidgetItem(self._port_caption(p)))
        if b.ports:
            t.setCurrentCell(min(max(keep, 0), len(b.ports) - 1), 0)
        t.blockSignals(False)
        # alto justo para sus filas (hasta 5; luego se desplaza)
        rows = min(max(len(b.ports), 1), 5)
        t.setFixedHeight(rows * t.verticalHeader().defaultSectionSize()
                         + 2 * t.frameWidth())
        self._update_port_preview()

    def port_field(self, name: str):
        """El control de un dato del puerto elegido: "name", "kind",
        "part_number", "mate" o "side"."""
        return getattr(self, "_port_fields", {}).get(name)

    def _fill_port_form(self, b, p) -> None:
        """Los datos del puerto elegido, uno debajo del otro."""
        f = self.b_port_rows
        while f.rowCount():
            f.removeRow(0)
        self._port_fields = {}
        if p is None:
            self.b_port_form.hide()
            return
        self.b_port_form.show()
        row = self.b_ports.currentRow()
        name = QLineEdit(p.name)

        def renamed(p=p, w=name, row=row):
            self._set_port(p, name=w.text().strip())
            it = self.b_ports.item(row, 0)
            if it is not None:
                it.setText(self._port_caption(p))
        name.editingFinished.connect(renamed)
        kc = QComboBox()
        for label, val in self._port_kinds():
            kc.addItem(label, val)
        kc.setCurrentIndex(max(0, kc.findData(p.kind)))
        kc.currentIndexChanged.connect(
            lambda _=0, p=p, w=kc: self._set_port(p, kind=w.currentData()))
        if p.kind == PORT_GLAND:
            pc = QComboBox()
            pc.setEditable(True)
            self._fill_glands(pc)
            pc.setEditText(p.part_number)
            pc.activated.connect(
                lambda _=0, p=p, w=pc: self._set_port(
                    p, part_number=w.currentText().strip()))
            pc.lineEdit().editingFinished.connect(
                lambda p=p, w=pc: self._set_port(
                    p, part_number=self.combo_pn(w)))
        else:
            pc = self._connector_button(b, p, "part_number")
        mate = self._connector_button(b, p, "mate")
        side_labels = {"left": self.tr("Left"), "right": self.tr("Right"),
                       "top": self.tr("Top"), "bottom": self.tr("Bottom")}
        sc = QComboBox()
        for side in SIDES:
            sc.addItem(side_labels[side], side)
        sc.setCurrentIndex(max(0, sc.findData(p.side)))
        sc.currentIndexChanged.connect(
            lambda _=0, p=p, w=sc: self._set_port(p, side=w.currentData()))
        for key, label, w in (("name", self.tr("Name"), name),
                              ("kind", self.tr("Type"), kc),
                              ("part_number", self.tr("On the block"), pc),
                              ("mate", self.tr("Cable gets"), mate),
                              ("side", self.tr("Side"), sc)):
            self._port_fields[key] = w
            f.addRow(label, w)

    def _connector_button(self, b: SystemBlock, p, field: str):
        """Botón con el dibujo y el PN del conector: abre el selector
        visual (en vez de una lista desplegable)."""
        pn = getattr(p, field) or ""
        btn = QPushButton()
        btn.setStyleSheet("text-align: left; padding: 2px 6px;")
        btn.setIconSize(QSize(44, 20))
        if pn:
            ph = is_placeholder(pn)
            btn.setIcon(QIcon(side_pixmap(spec_for(pn), pn, 44, 20,
                                          placeholder=ph)))
            btn.setText(self.tr("auxiliary") if ph else pn)
        else:
            btn.setText(self.tr("loose conductors") if p.kind == PORT_GLAND
                        else "—")
        if b.kind == BLOCK_FREE and field == "mate":
            btn.setEnabled(False)          # el extremo no tiene equipo
            btn.setText("")
            return btn
        if b.kind == BLOCK_INLINE:
            # cada lado de la unión se elige por el conector de su cable
            target = p if field == "mate" else next(
                (q for q in b.ports if q is not p), p)
        else:
            target = p
        btn.setToolTip(self.tr("Click to choose the connector"))

        def pick(_=False, b=b, target=target, field=field):
            if b.kind == BLOCK_INLINE or field != "mate" \
                    or target.kind == PORT_GLAND:
                self.change_connector(b, target)
                return
            # el del cable que llega a un equipo
            pn = self.ask_connector(
                target.mate, self.tr("Connector of the cable at {0}:{1}")
                .format(b.ref, target.name), target.part_number,
                place="cable")
            if pn is not None and pn != target.mate:
                self._set_port(target, mate=pn)
                self.scene.rebuild()
                self.scene.select_object(b.id)
        btn.clicked.connect(pick)
        return btn

    def _update_port_preview(self) -> None:
        """Dibujo del puerto elegido en la tabla, con el nombre de cada
        conector."""
        b = getattr(self, "_ports_block", None)
        r = self.b_ports.currentRow()
        if not isinstance(b, SystemBlock) or not (0 <= r < len(b.ports)):
            self.b_preview.clear()
            self.b_preview_text.clear()
            self.b_inner_box.hide()
            self.b_shell_box.hide()
            self._fill_port_form(None, None)
            return
        port = b.ports[r]
        self._fill_port_form(b, port)
        self._show_inner_connector(b, port)
        self._show_port_shell(port)
        ratio = self.devicePixelRatioF() or 1.0
        if port.kind == PORT_GLAND:
            pm = gland_pixmap(port.part_number, gland_family(
                port.part_number), 120, 64)
            rng = gland_range(port.part_number)
            txt = port.part_number + (
                " · " + self.tr("Clamps cables of {0}–{1} mm").format(
                    f"{rng[0]:g}", f"{rng[1]:g}") if rng else "")
        else:
            dpn, cpn = port.part_number, cable_pn(port)
            used = bool(self.design.links_at(b.id, port.id))
            pm = mated_pixmap(spec_for(dpn), dpn, spec_for(cpn),
                              cpn if used or port.mate else "",
                              280, 70, ratio, shell=shell_of(port),
                              dev_placeholder=is_placeholder(dpn) or not dpn,
                              cab_placeholder=is_placeholder(cpn) or not cpn)
            lines = []
            for label, pn in ((self.tr("On the block"), dpn),
                              (self.tr("Cable gets"), cpn)):
                part = None
                try:
                    part = self.find_part(pn)
                except Exception:
                    pass
                desc = getattr(part, "description", "") if part else ""
                lines.append(f"<b>{label}:</b> {pn}"
                             + (f" — {desc}" if desc else ""))
            txt = "<br>".join(lines)
        self.b_preview.setPixmap(pm)
        self.b_preview_text.setText(txt)

    # ----- backshell del conector del cable ---------------------------
    def _find_shell(self, pn: str):
        return next((x for lib in self.libraries()
                     for x in [lib.find_backshell(pn)] if x), None)

    def _current_port(self):
        b = getattr(self, "_ports_block", None)
        r = self.b_ports.currentRow()
        if isinstance(b, SystemBlock) and 0 <= r < len(b.ports):
            return b.ports[r]
        return None

    def _set_shell_button(self, btn: QPushButton, pn: str) -> None:
        from .librarypanel import thumbnail
        part = next((x for lib in self.libraries()
                     for x in [lib.find_backshell(pn)] if x), None) \
            if pn else None
        btn.setIcon(QIcon())
        if part is None:
            btn.setText(pn or self.tr("None"))
            return
        btn.setText(f"{part.part_number} · {part.angle}°")
        btn.setIcon(QIcon(thumbnail(part, "backshell", 32,
                                    btn.devicePixelRatioF() or 1.0)))
        btn.setIconSize(QSize(32, 32))
        btn.setToolTip(part.description)

    def _show_port_shell(self, port) -> None:
        """Botones del backshell y del codo, si el conector del cable lleva
        alguno."""
        libs = self.libraries()
        pn = cable_connector_pn(port)
        ok = backshells_for(pn, libs) if pn and not is_placeholder(pn) \
            else []
        show = bool(ok or port.backshell)
        self.b_shell_box.setVisible(show)
        if not show:
            return
        self._set_shell_button(self.b_shell_btn, port.backshell)
        elbows = adapters_for(port.backshell, libs) if port.backshell else []
        lay = self.b_shell_box.layout()
        lay.setRowVisible(self.b_elbow_btn,
                          bool(elbows or port.backshell_adapter))
        self._set_shell_button(self.b_elbow_btn, port.backshell_adapter)

    def _pick_port_shell(self, compatible, others, current, title):
        """Selector visual; el PN elegido ("" = ninguno) o None."""
        from .backshellpicker import BackshellPickerDialog
        libs = self.libraries()
        dlg = BackshellPickerDialog(
            compatible, current, self, title, others,
            lambda pn: connectors_for_backshell(pn, libs))
        return dlg.choice() if dlg.exec() == QDialog.Accepted else None

    def _choose_port_shell(self, adapter: bool = False) -> None:
        port = self._current_port()
        if port is None:
            return
        libs = self.libraries()
        every = [x for lib in libs for x in getattr(lib, "backshells", [])
                 if x.is_adapter == adapter]
        if adapter:
            pn = self._pick_port_shell(
                adapters_for(port.backshell, libs) if port.backshell else [],
                every, port.backshell_adapter,
                self.tr("Backshell adapter of {0}").format(port.name))
        else:
            pn = self._pick_port_shell(
                backshells_for(cable_connector_pn(port), libs), every,
                port.backshell,
                self.tr("Backshell of {0}").format(port.name))
        if pn is None:
            return
        if adapter:
            port.backshell_adapter = pn
        else:
            port.backshell = pn
            takes = [x.part_number for x in adapters_for(pn, libs)]
            if not pn or port.backshell_adapter not in takes:
                port.backshell_adapter = ""
        self.scene.refresh_all()
        self._on_changed()
        self._update_port_preview()

    def _show_inner_connector(self, b: SystemBlock, port) -> None:
        """Campo del conector crimpado adentro, solo para un prensaestopas
        de una caja (se arma de nuevo por puerto: el buscador del combo
        queda atado a él)."""
        if self.b_inner is not None:
            self.b_inner.hide()
            self.b_inner.deleteLater()
            self.b_inner = None
        if port.kind != PORT_GLAND or b.kind != BLOCK_ENCLOSURE:
            self.b_inner_box.hide()
            return
        cb = QComboBox()
        cb.setEditable(True)
        self.fill_connectors(
            cb, self.list_connectors(),
            on_pick=lambda pn, p=port: self._set_inner(p, pn))
        cb.setEditText(port.mate)
        cb.lineEdit().setPlaceholderText(self.tr("loose conductors"))
        cb.setToolTip(self.tr(
            "Connector crimped on the cable inside the enclosure "
            "(empty = loose conductors landed on terminals)"))
        cb.activated.connect(
            lambda _=0, p=port, w=cb: self._set_inner(p, w.currentText().strip()))
        cb.lineEdit().editingFinished.connect(
            lambda p=port, w=cb: self._set_inner(p, self.combo_pn(w)))
        self.b_inner = cb
        self.b_inner_box.layout().addWidget(cb)
        # el mismo selector con dibujos del menú del puerto
        self.b_inner_pick.clicked.disconnect()
        self.b_inner_pick.clicked.connect(
            lambda _=False, blk=b, p=port: self.change_connector(blk, p))
        self.b_inner_box.show()

    def _set_inner(self, port, pn: str) -> None:
        if self._loading or pn == port.mate:
            return
        self._set_port(port, mate=pn)
        b = getattr(self, "_ports_block", None)
        if isinstance(b, SystemBlock):
            r = self.b_ports.currentRow()
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
            if 0 <= r < self.b_ports.rowCount():
                self.b_ports.setCurrentCell(r, 0)
        self.status.emit(
            self.tr("{0}: the cable gets {1} inside the enclosure").format(
                port.name, pn) if pn else
            self.tr("{0}: loose conductors inside the enclosure").format(
                port.name))

    def fill_connectors(self, combo: QComboBox, parts,
                         on_pick=None) -> None:
        """Conectores con su dibujo (visto de lado, como se ve en el
        esquema) y un buscador: al escribir se filtra por número de parte,
        nombre, categoría o fabricante."""
        combo.setIconSize(QSize(44, 20))
        combo.addItem("")
        cache = self.__dict__.setdefault("_side_icons", {})
        search = QStandardItemModel(combo)
        combo._search_keys = keys = {}
        # el auxiliar primero: es el punto de partida
        for c in sorted(parts, key=lambda c: (not is_placeholder(
                c.part_number), c.category, c.part_number)):
            pn = c.part_number
            icon = cache.get(pn)
            if icon is None:
                icon = cache[pn] = QIcon(side_pixmap(
                    face_of(c), pn, 44, 20, placeholder=is_placeholder(pn)))
            combo.addItem(icon, pn)
            tip = " · ".join(t for t in (c.description, c.category,
                                         c.manufacturer) if t)
            combo.setItemData(combo.count() - 1, tip, Qt.ToolTipRole)
            it = QStandardItem(icon, f"{pn} — {c.description}"
                               if c.description else pn)
            it.setData(pn, Qt.UserRole)
            # se busca también por categoría y fabricante
            it.setData(f"{pn} {c.description} {c.category} "
                       f"{c.manufacturer}", Qt.UserRole + 1)
            keys[it.text()] = pn
            it.setToolTip(tip)
            search.appendRow(it)
        # filtro por palabras, en cualquier orden («han hembra», «dt 4»)
        proxy = QSortFilterProxyModel(combo)
        proxy.setSourceModel(search)
        proxy.setFilterRole(Qt.UserRole + 1)
        proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        comp = QCompleter(proxy, combo)
        comp.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setMaxVisibleItems(14)
        pop = comp.popup()
        pop.setIconSize(QSize(44, 20))
        pop.setMinimumWidth(460)
        combo.setCompleter(comp)
        comp.popup().setIconSize(QSize(44, 20))
        le = combo.lineEdit()
        if le is not None:
            le.setPlaceholderText(self.tr("Search by part number or name…"))

            def typed(text, proxy=proxy, comp=comp):
                words = text.split()
                proxy.setFilterRegularExpression(QRegularExpression(
                    "".join(f"(?=.*(?<![\\w]){re.escape(w)})"
                            for w in words) + ".*",
                    QRegularExpression.CaseInsensitiveOption))
                if words and proxy.rowCount():
                    comp.complete()
                else:
                    comp.popup().hide()
            le.textEdited.connect(typed)

        def picked(index, combo=combo):
            pn = index.data(Qt.UserRole)
            if not pn:
                return
            # el completador escribe su clave: se cambia por el PN después
            QTimer.singleShot(0, lambda: (combo.setEditText(pn),
                                          on_pick(pn) if on_pick else None))
        comp.activated[QModelIndex].connect(picked)

    @staticmethod
    def combo_pn(combo: QComboBox) -> str:
        """Número de parte escrito en el combo (si quedó el texto de
        búsqueda del completador, el PN que le corresponde)."""
        t = combo.currentText().strip()
        return getattr(combo, "_search_keys", {}).get(t, t)

    def _fill_glands(self, combo: QComboBox) -> None:
        """Prensaestopas agrupados por tipo de rosca, con su rango de
        sujeción del cable y su dibujo a escala."""
        titles = {"PG": self.tr("PG thread (DIN 40430)"),
                  "M": self.tr("Metric thread (EN 62444)"),
                  "NPT": self.tr("NPT thread (conduit)")}
        combo.setIconSize(QSize(30, 22))
        model = combo.model()
        for fam, sizes in GLAND_TYPES.items():
            combo.addItem("— " + titles.get(fam, fam) + " —")
            if isinstance(model, QStandardItemModel):
                model.item(combo.count() - 1).setEnabled(False)
            for name, lo, hi in sizes:
                combo.addItem(QIcon(gland_pixmap(name, fam)), name)
                combo.setItemData(
                    combo.count() - 1,
                    self.tr("Clamps cables of {0}–{1} mm").format(
                        f"{lo:g}", f"{hi:g}"), Qt.ToolTipRole)

    def _set_port(self, port, **kw) -> None:
        if self._loading:
            return
        if port.kind != PORT_GLAND and kw.get("part_number") == "":
            kw["part_number"] = PLACEHOLDER_PN
        changed_kind = "kind" in kw and kw["kind"] != port.kind
        old_pn, old_mate = port.part_number, port.mate
        for k, v in kw.items():
            if v is not None and (v or k in ("part_number", "mate")):
                setattr(port, k, v)
        if changed_kind:
            port.part_number = ("PG13.5" if port.kind == PORT_GLAND
                                else PLACEHOLDER_PN)
            port.mate = ""
        # en un extremo al aire no hay equipo: el conector es el del cable
        owner = next((b for b in self.design.blocks if port in b.ports), None)
        if owner is not None and "side" in kw and straighten_inline(
                owner, port):
            changed_kind = True          # recarga la tabla con el otro lado
        if owner is not None and owner.kind == BLOCK_INLINE \
                and len(owner.ports) == 2:
            # cada lado de la unión: el conector de su cable (mate) es el
            # que tiene enfrente el otro lado (part_number)
            other = owner.ports[1] if port is owner.ports[0] \
                else owner.ports[0]
            if "mate" in kw:
                other.part_number = port.mate
            if "part_number" in kw:
                other.mate = port.part_number
            changed_kind = True
        elif owner is not None and owner.kind == BLOCK_FREE:
            port.mate = ""
        # al cambiar el conector del bloque se propone su pareja
        elif "part_number" in kw and port.kind != PORT_GLAND \
                and port.part_number != old_pn \
                and (not old_mate
                     or old_mate == suggest_mate(old_pn, self.find_mates)):
            port.mate = suggest_mate(port.part_number, self.find_mates)
            changed_kind = True          # recarga la tabla para mostrarla
        # el conector del puerto define los hilos del cable que llega
        self.scene.refresh_all()
        self._on_changed()
        if changed_kind and isinstance(self._sel, SystemBlock):
            self._loading = True
            try:
                self._load_ports(self._sel)
            finally:
                self._loading = False

    def _apply_block(self, *_) -> None:
        b = self._sel
        if self._loading or not isinstance(b, SystemBlock):
            return
        b.ref = self.b_ref.text().strip() or b.ref
        b.name = self.b_name.text().strip()
        old_pn = b.part_number
        if b.kind == BLOCK_ENCLOSURE:
            b.part_number = (self.b_size.currentData()
                             if self.b_size.currentText()
                             == self.b_size.itemText(
                                 self.b_size.currentIndex())
                             else self.b_size.currentText().strip()) or ""
        else:
            b.part_number = self.b_size.currentText().strip()
        if self.b_w.isEnabled():
            b.w, b.h = self.b_w.value(), self.b_h.value()
        size = enclosure_block_size(b.part_number) \
            if b.kind == BLOCK_ENCLOSURE and b.part_number != old_pn else None
        if size:
            # otro tipo de gabinete: el bloque toma su tamaño a escala
            resize_block(self.design, b, *size)
            self._loading = True
            try:
                self.b_w.setValue(b.w)
                self.b_h.setValue(b.h)
            finally:
                self._loading = False
        dev = find_device(b.part_number) \
            if b.kind == BLOCK_DEVICE and b.part_number != old_pn else None
        if dev is not None:
            apply_device(self.design, b, dev, self.find_mates)
            self._loading = True
            try:
                self._load_block(b)
            finally:
                self._loading = False
        enc = find_enclosure(b.part_number) \
            if b.kind == BLOCK_ENCLOSURE and b.part_number != old_pn else None
        if enc is not None:
            # sus salidas de cable, donde las define la librería
            apply_enclosure(self.design, b, enc)
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
        self.scene.refresh_all()
        self._on_changed()

    def _load_link(self, ln: SystemLink) -> None:
        self.l_title.setText(f"<b>{ln.ref}</b><br>{self.design.describe(ln)}")
        self.l_ref.setText(ln.ref)
        self.l_part.setText(
            (f"{ln.part_number} · {ln.cable_type}" if ln.cable_type
             else ln.part_number) + " …" if ln.part_number
            else self.tr("Not defined yet — assign…"))
        self.l_len.setValue(ln.length_mm / 1000.0)
        self.l_od.setSpecialValueText(self.tr("≈ {0} mm (estimated)").format(
            f"{estimated_od(ln):g}"))
        self.l_od.setValue(getattr(ln, "od_mm", 0.0))
        if ln.assembly:
            self.l_asm.setText(self.tr("Assembly: {0}").format(ln.assembly))
            self.l_open.setText(self.tr("Open cable assembly ▸"))
        else:
            self.l_asm.setText(self.tr(
                "No assembly yet: it is created with the cable and the "
                "connectors of each end when you open it."))
            self.l_open.setText(self.tr("Create and open assembly ▸"))

    def _apply_link(self, *_) -> None:
        ln = self._sel
        if self._loading or not isinstance(ln, SystemLink):
            return
        ln.ref = self.l_ref.text().strip() or ln.ref
        ln.length_mm = self.l_len.value() * 1000.0
        ln.od_mm = self.l_od.value()
        self.scene.refresh_all()
        self._on_changed()
        self._loading = True
        try:
            self._load_link(ln)
        finally:
            self._loading = False
