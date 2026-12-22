"""Lienzo del modo Sistema: geometría de puertos y cables, los elementos
dibujados (bloques, cables, uniones internas), la escena y la vista.

El widget del modo (barra, edición, panel) está en ``systemmode`` y el panel
de propiedades en ``system_props``."""

from __future__ import annotations

import math
import os
import zlib

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QPainter,
                           QPainterPath, QPainterPathStroker, QPen)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem,
                               QGraphicsScene, QGraphicsView)

from ..model.library import find_enclosure
from ..model.cablesize import cable_od
from ..model.install import enclosure_outer, panel_preset
from .deviceart import paint_device_art
from .discard import discard_all
from .connface import FEMALE, MALE, face_of
from .connside import (CABLE, DEVICE, PLACEHOLDER_LEN, dims, draw_backshell,
                       draw_gland_side, draw_mated, shell_extent, shell_grip,
                       draw_side, gland_dims, pair_coupling, side_length,
                       thread_cover)
from ..model.system import (BLOCK_ENCLOSURE, BLOCK_INLINE, BLOCK_FREE,
                            gland_family, GRID, is_placeholder,
                            PLACEHOLDER_COLOR, PORT_GLAND, SystemBlock,
                            SystemDesign, SystemLink, enclosure_of)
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


def snap_grid(v: float) -> float:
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


def side_vec(side: str) -> tuple[float, float]:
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


def find_part(pn: str):
    """La pieza de librería de un número de parte (None si no hay)."""
    try:
        return _lookup["find"](pn) if pn else None
    except Exception:
        return None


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
    vx, vy = side_vec(p.side)
    L = inline_back(b, p)
    if vx:
        return b.x + b.w / 2 + vx * L, y
    return x, b.y + b.h / 2 + vy * L


def port_stub(b: SystemBlock, p) -> float:
    """Tramo recto que sale del puerto: lo que ocupan los conectores."""
    if b.kind == BLOCK_INLINE:
        # el cable sale de atrás del conector: pasa por debajo del backshell
        return 14.0 + shell_reach(p)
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
    v = side_vec(p.side)
    x, y = port_anchor(b, p)
    for ln in design.links_at(b.id, p.id):
        mine = ln.a_block == b.id and ln.a_port == p.id
        ob, op = design.endpoint(ln, "b" if mine else "a")
        if ob is None or op is None:
            continue
        ox, oy = port_anchor(ob, op)
        return -1 if (-v[1] * (ox - x) + v[0] * (oy - y)) < 0 else 1
    return 1


def _crosses(pts: list, rects: list) -> bool:
    """¿Algún tramo (horizontal o vertical) atraviesa uno de los bloques?"""
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        lo_x, hi_x = sorted((x1, x2))
        lo_y, hi_y = sorted((y1, y2))
        for (rx, ry, rw, rh) in rects:
            if lo_x < rx + rw - 1 and hi_x > rx + 1 \
                    and lo_y < ry + rh - 1 and hi_y > ry + 1:
                return True
    return False


def _around(sa, sb, va, rects: list) -> list:
    """Esquinas para rodear los bloques cuando los dos puertos miran al
    mismo lado: por arriba o por abajo (por izquierda o derecha si salen
    verticales), lo que quede más cerca."""
    if va[1] == 0:
        top = min(r[1] for r in rects) - 2 * GRID
        bot = max(r[1] + r[3] for r in rects) + 2 * GRID
        y = top if abs(sa[1] - top) + abs(sb[1] - top) <= \
            abs(sa[1] - bot) + abs(sb[1] - bot) else bot
        y = snap_grid(y)
        return [(sa[0], y), (sb[0], y)]
    left = min(r[0] for r in rects) - 2 * GRID
    right = max(r[0] + r[2] for r in rects) + 2 * GRID
    x = left if abs(sa[0] - left) + abs(sb[0] - left) <= \
        abs(sa[0] - right) + abs(sb[0] - right) else right
    x = snap_grid(x)
    return [(x, sa[1]), (x, sb[1])]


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
        v = side_vec(p.side)
        st = port_stub(b, p)
        bend = []
        aside = shell_side(p)
        if aside:
            # codo a 90°: el cable sale de costado, hacia el otro extremo
            t = elbow_turn(design, b, p)
            reach = (shell_reach(p) if b.kind == BLOCK_INLINE
                     else st - 12.0)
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
    rects = [(b.x, b.y, b.w, b.h) for b in
             (design.endpoint(ln, "a")[0], design.endpoint(ln, "b")[0])
             if b.kind != BLOCK_INLINE]
    if len(ln.bend) == 2:
        # doblado a mano: pasa por el punto fijado, en ángulo recto
        bx, by = ln.bend
        if va[1] == 0 and vb[1] == 0:
            pts += [(bx, sa[1]), (bx, sb[1])]
        elif va[0] == 0 and vb[0] == 0:
            pts += [(sa[0], by), (sb[0], by)]
        elif va[1] == 0:                     # sale horizontal, llega vertical
            pts += [(bx, sa[1]), (bx, by), (sb[0], by)]
        else:
            pts += [(sa[0], by), (bx, by), (bx, sb[1])]
    elif va[0] == 0 and vb[0] == 0:          # ambos verticales
        ym = snap_grid((sa[1] + sb[1]) / 2) if va != vb else (
            min(sa[1], sb[1]) if va[1] < 0 else max(sa[1], sb[1]))
        if va != vb and ((ym - sa[1]) * va[1] < 0
                         or (ym - sb[1]) * vb[1] < 0):
            # puertos enfrentados pero cruzados: en S por el costado
            xm = snap_grid((sa[0] + sb[0]) / 2)
            pts += [(xm, sa[1]), (xm, sb[1])]
        elif va == vb and rects and _crosses(
                [sa, (sa[0], ym), (sb[0], ym), sb], rects):
            pts += _around(sa, sb, va, rects)
        else:
            pts += [(sa[0], ym), (sb[0], ym)]
    elif va[1] == 0 and vb[1] == 0:          # ambos horizontales
        xm = snap_grid((sa[0] + sb[0]) / 2) if va != vb else (
            min(sa[0], sb[0]) if va[0] < 0 else max(sa[0], sb[0]))
        if va != vb and ((xm - sa[0]) * va[0] < 0
                         or (xm - sb[0]) * vb[0] < 0):
            ym = snap_grid((sa[1] + sb[1]) / 2)
            pts += [(sa[0], ym), (sb[0], ym)]
        elif va == vb and rects and _crosses(
                [sa, (xm, sa[1]), (xm, sb[1]), sb], rects):
            pts += _around(sa, sb, va, rects)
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


# contornos de texto ya armados (addText es lo más caro de cada cuadro)
_HALO_PATHS: dict = {}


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
    key = (text, font.key(), int(flags), rect.x(), rect.y(), rect.width(),
           rect.height())
    path = _HALO_PATHS.get(key)
    if path is None:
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
        if len(_HALO_PATHS) > 4000:
            _HALO_PATHS.clear()
        _HALO_PATHS[key] = path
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
        # el dibujo del bloque (textos, conectores de lado) es caro: Qt lo
        # guarda como imagen y lo reusa al desplazar o mover; update() lo
        # rehace cuando algo cambia
        self.setCacheMode(QGraphicsItem.DeviceCoordinateCache)
        self._rect = self._calc_rect()

    # El rectángulo se guarda: Qt saca el item de su índice con el que el
    # item devuelve en ese momento. Si se calculara en vivo, un cambio del
    # modelo (deshacer, unión en línea…) lo movería antes de avisar y el
    # índice se quedaría con un item ya destruido.
    def _calc_rect(self) -> QRectF:
        b = self.obj
        return QRectF(-190, -110, b.w + 380, b.h + 220)

    def sync_geometry(self) -> None:
        self.prepareGeometryChange()
        self._rect = self._calc_rect()

    def boundingRect(self) -> QRectF:
        return self._rect

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(QRectF(0, 0, self.obj.w, self.obj.h))
        return path

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange:
            return QPointF(snap_grid(value.x()), snap_grid(value.y()))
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
            # el modelo de su conector debajo, para ver cuál quedó puesto
            pns = []
            for port in b.ports:
                pn = port.part_number
                if pn and not is_placeholder(pn) and pn not in pns:
                    pns.append(pn)
            if b.name or pns:
                self._outer_label(p, b.ref, " · ".join(pns), sides)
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
        vx, vy = side_vec(port.side)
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
        vx, vy = side_vec(port.side)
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
            vx, vy = side_vec(port.side)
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
                vx, vy = side_vec(port.side)
                front = QPointF(cx, y) if vx else QPointF(x, cy)
                cpn = cable_pn(port)
                draw_side(p, front, (vx, vy), self._spec(cpn), cpn,
                          is_placeholder(cpn) or not cpn,
                          length=conn_len(cpn), flip=vx < 0)
        for port in b.ports:
            self._paint_inline_shell(p, port, cx, cy)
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

    def _paint_inline_shell(self, p, port, cx: float, cy: float) -> None:
        """Backshell detrás del conector del cable de una unión en línea
        (empieza donde termina el conector, como en los equipos)."""
        sh = shell_of(port)
        if sh is None:
            return
        b = self.obj
        vx, vy = side_vec(port.side)
        x, y = b.port_pos(port)
        back = inline_back(b, port)
        at = (QPointF(cx + vx * back, y - b.y) if vx
              else QPointF(x - b.x, cy + vy * back))
        angle, boot, body = sh
        h, grip = _shell_dims(port)
        turn = elbow_turn(self.design, b, port) if angle == 90 else 1
        draw_backshell(p, at, (vx, vy), h, angle, boot, turn=turn,
                       overlap=grip, body=body, grip=grip)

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
            vx, vy = side_vec(q.side)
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
        self._rect = self._calc_rect()

    def _pts(self):
        return link_path(self.design, self.obj)

    # ----- arrastrar el cable: dobla su recorrido; con Mayús lo lleva
    # junto con sus extremos al aire -----------------------------------
    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self._drag = None
        if e.button() != Qt.LeftButton:
            return
        ln = self.obj
        loose = []
        sc = self.scene()
        for side in ("a", "b"):
            b, _ = self.design.endpoint(ln, side)
            it = sc.item_for(b.id) if (b is not None and isinstance(
                sc, SystemScene)) else None
            if b is not None and b.kind == BLOCK_FREE and it is not None:
                loose.append((it, it.pos()))
        self._drag = {"at": e.scenePos(), "bend": list(ln.bend),
                      "loose": loose, "moved": False,
                      "shift": bool(e.modifiers() & Qt.ShiftModifier)}

    def mouseMoveEvent(self, e):
        d = getattr(self, "_drag", None)
        if d is None:
            return super().mouseMoveEvent(e)
        delta = e.scenePos() - d["at"]
        if not d["moved"] and delta.manhattanLength() < 6:
            return
        sc = self.scene()
        if not d["moved"] and not d["shift"] and isinstance(sc, SystemScene):
            sc.status.emit(QApplication_tr(
                "Bending the cable · Shift + drag moves it with its loose "
                "ends · right click → Automatic route undoes the bend"))
        d["moved"] = True
        ln = self.obj
        if d["shift"]:
            for it, pos in d["loose"]:
                it.setPos(pos + delta)
            if len(d["bend"]) == 2:
                ln.bend = [snap_grid(d["bend"][0] + delta.x()),
                           snap_grid(d["bend"][1] + delta.y())]
        else:
            ln.bend = [snap_grid(e.scenePos().x()),
                       snap_grid(e.scenePos().y())]
        self.refresh()

    def mouseReleaseEvent(self, e):
        d = getattr(self, "_drag", None)
        self._drag = None
        super().mouseReleaseEvent(e)
        sc = self.scene()
        if d and d["moved"] and isinstance(sc, SystemScene):
            sc.block_moved()

    def refresh(self):
        # avisar antes de cambiar el rectángulo guardado (ver BlockItem)
        self.prepareGeometryChange()
        self._rect = self._calc_rect()
        self.update()

    def _calc_rect(self) -> QRectF:
        pts = self._pts()
        if not pts:
            return QRectF()
        xs = [x for x, _ in pts]
        ys = [y for _, y in pts]
        return QRectF(min(xs) - 200, min(ys) - 40, max(xs) - min(xs) + 400,
                      max(ys) - min(ys) + 80)

    def boundingRect(self) -> QRectF:
        return self._rect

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
            vx, vy = side_vec(port.side)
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
    vx, vy = side_vec(gland.side)
    s0 = (gx - vx * 14.0, gy - vy * 14.0)
    px, py = tb.port_pos(tp)
    ux, uy = side_vec(tp.side)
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
        self._rect = self._calc_rect()

    def _pts(self):
        return inner_path(self.design, self.obj.enclosure, self.obj.gland)

    def refresh(self):
        # avisar antes de cambiar el rectángulo guardado (ver BlockItem)
        self.prepareGeometryChange()
        self._rect = self._calc_rect()
        self.update()

    def boundingRect(self) -> QRectF:
        return self._rect

    def _calc_rect(self) -> QRectF:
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
    grid_step = GRID                   # paso de las flechas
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
        # sin índice espacial: muchas piezas calculan su tamaño en vivo desde
        # el modelo y, si cambia antes de avisar, el índice de Qt se queda
        # con piezas ya destruidas (caída al hacer clic o redibujar). Con
        # los pocos cientos de piezas de una escena no hace falta.
        self.setItemIndexMethod(QGraphicsScene.NoIndex)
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
                it.sync_geometry()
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
                v = side_vec(p.side)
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
        # sobre el conector de un bloque manda el bloque (su conector y los
        # compatibles), aunque el cable que sale de ahí quede encima
        b, p = self.port_at(e.scenePos())
        it = self.item_for(b.id) if p is not None else None
        if it is None:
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
