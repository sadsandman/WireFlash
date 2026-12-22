"""Lienzo interactivo del modo Instalación (escena en milímetros).

Items: plancha (fondo), rieles DIN/canaletas, equipos (con sus bornes),
hilos borne a borne y cables jalados del diagrama. El dibujo lo hace
``installdraw`` (el mismo que usa la exportación). Herramientas:

- *Seleccionar*: mover equipos/rieles (con imán a la rejilla y al riel DIN),
  editar quiebres de hilos y cables (asas), doble clic en un hilo agrega
  un quiebre, doble clic en un asa lo quita.
- *Hilo*: clic en un borne, clics en la plancha para los quiebres (en
  ángulo recto; Mayús = libre) y clic en otro borne para terminar.
  Retroceso quita el último quiebre, Esc cancela.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
)

from ..model.install import (
    clean_bends,
    PadRef,
    Panel,
    PanelCable,
    PanelDevice,
    PanelJumper,
    PanelWire,
    Rail,
)
from ..model.cablesize import UNKNOWN_OD, cable_od
from . import installdraw as D
from .discard import discard, discard_all

GRID = 5.0          # rejilla de la plancha (mm)
PAD_HIT = 4.5       # radio de captura de un borne (mm)
RAIL_SNAP = 22.0    # distancia (mm) a la que un equipo se "engancha" al riel
NEIGHBOR_SNAP = 3.0  # imán (mm) contra el borde del equipo vecino en el riel


def _tr(text: str) -> str:
    return QCoreApplication.translate("installscene", text)


def _snap(v: float, step: float = GRID) -> float:
    return round(v / step) * step


def _stroke_shape(pts, width: float) -> QPainterPath:
    st = QPainterPathStroker()
    st.setWidth(width)
    st.setCapStyle(Qt.RoundCap)
    st.setJoinStyle(Qt.RoundJoin)
    return st.createStroke(D.rounded_path(pts))


# ===================================================================
#  Items
# ===================================================================
class PlateItem(QGraphicsItem):
    def __init__(self, panel: Panel, pixmap=None):
        super().__init__()
        self.panel = panel
        self.pixmap = pixmap
        self.setZValue(-100)

    def boundingRect(self) -> QRectF:
        from ..model.install import enclosure_frame
        x0, y0, x1, y1 = enclosure_frame(self.panel)
        return QRectF(x0 - 3, y0 - 3, x1 - x0 + 6, y1 - y0 + 6)

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        D.paint_enclosure(p, self.panel)
        D.paint_plate(p, self.panel, self.pixmap)


CABLE_STUB = 40.0           # mm de cable dibujados afuera de cada salida


class ExitItem(QGraphicsItem):
    """Salida de cable del gabinete en el borde de la plancha: el
    prensaestopas o el conector de panel que el esquema del Sistema le dio,
    con el mismo dibujo. Solo se muestra (no se mueve aquí)."""

    def __init__(self, panel: Panel, exit_: dict):
        super().__init__()
        self.panel = panel
        self.exit = exit_
        # encima de la chaqueta del cable, que pasa por adentro del
        # prensaestopas o del conector, también cuando el cable es el del
        # paso actual de la secuencia (que sube a 35)
        self.setZValue(38)
        self.setAcceptedMouseButtons(Qt.NoButton)
        pn = exit_.get("part_number", "")
        tip = f"{exit_.get('name', '')}  {pn}".strip()
        if exit_.get("mate"):
            tip += f"  ↔ {exit_['mate']}"
        if exit_.get("used"):
            tip += "\n" + QCoreApplication.translate(
                "installscene", "Double-click: pull its cable into the panel")
        self.setToolTip(tip)

    def hit(self, pos: QPointF) -> bool:
        """¿``pos`` cae sobre la salida (prensaestopas y lo que asoma del
        cable a cada lado de la pared)?"""
        base, (vx, vy) = self._geom()
        dx, dy = pos.x() - base.x(), pos.y() - base.y()
        along = dx * vx + dy * vy            # + hacia afuera de la pared
        across = abs(dx * vy - dy * vx)
        return -40.0 <= along <= 60.0 and across <= 18.0

    def _geom(self):
        from ..model.install import wall_point
        e = self.exit
        (bx, by), vec = wall_point(self.panel, e.get("side", "bottom"),
                                   float(e.get("frac", 0.5)))
        return QPointF(bx, by), vec

    def boundingRect(self) -> QRectF:
        base, _ = self._geom()
        return QRectF(base.x() - 320, base.y() - 320, 640, 640)

    def paint(self, p, opt, widget=None):
        from .connside import (DEVICE, draw_cable_stub, draw_gland_side,
                               draw_mated)
        from ..model.system import PORT_GLAND, gland_family, is_placeholder
        from .systemscene import cable_pn, conn_len, spec_for
        p.setRenderHint(QPainter.Antialiasing, True)
        e = self.exit
        base, (vx, vy) = self._geom()
        pn = e.get("part_number", "")
        if e.get("kind") == PORT_GLAND:
            # la rosca da el tamaño en mm: ya está a escala
            L = draw_gland_side(p, base, (vx, vy), gland_family(pn), pn, pn)
        else:
            # lo que queda afuera de la pared (frente del conector de panel
            # y el del cable enchufado): los dibujos de lado ya están en mm,
            # así se ve igual que el crimpado adentro de la caja
            spec = spec_for(pn)
            ph = is_placeholder(pn) or not pn
            p.save()
            p.translate(base)
            ld = conn_len(pn, DEVICE)
            front = QPointF(vx * ld, vy * ld)
            L = ld
            class _P:              # puerto mínimo para cable_pn
                part_number, mate = pn, e.get("mate", "")
            cpn = cable_pn(_P)
            lc = conn_len(cpn)
            L += draw_mated(p, front, (vx, vy), spec, pn, spec_for(cpn),
                            cpn, ld, lc, ph, is_placeholder(cpn) or not cpn,
                            used=bool(e.get("used")))
            p.restore()
        if e.get("used"):
            # el cable que sale hacia el equipo de campo
            p.save()
            p.translate(base)
            p.rotate(math.degrees(math.atan2(vy, vx)))
            draw_cable_stub(p, L - 1, L + CABLE_STUB,
                            float(e.get("od") or 0) or UNKNOWN_OD)
            p.restore()
            L += CABLE_STUB
        # nombre de la salida, más afuera, en una etiqueta que se lee tanto
        # sobre el fondo oscuro como en el papel
        name = e.get("name", "")
        if not name:
            return
        f = QFont()
        f.setPixelSize(9)
        f.setBold(True)
        p.setFont(f)
        w = QFontMetricsF(f).horizontalAdvance(name) + 6
        d = L + 4
        c = QPointF(base.x() + vx * d, base.y() + vy * d)
        if vy:
            r = QRectF(c.x() - w / 2, c.y() - (12 if vy < 0 else 0), w, 12)
        else:
            r = QRectF(c.x() - (w if vx < 0 else 0), c.y() - 6, w, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#37474f"))
        p.drawRoundedRect(r, 2, 2)
        p.setPen(QColor("#ffffff"))
        p.drawText(r, Qt.AlignCenter, name)


class _MovableMixin:
    """Mueve el objeto del modelo junto con el item (posición = esquina)."""

    def _sync_model_pos(self):
        self.obj.x = float(self.pos().x())
        self.obj.y = float(self.pos().y())


class RailItem(_MovableMixin, QGraphicsItem):
    def __init__(self, rail: Rail):
        super().__init__()
        self.obj = rail
        self._carry: list = []          # equipos montados durante el arrastre
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable
                      | QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(rail.x, rail.y)
        self.setZValue(-50)

    def refresh(self):
        # valores escritos a mano: sin rejilla
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.snap_enabled = False
        try:
            self.prepareGeometryChange()
            self.setPos(self.obj.x, self.obj.y)
            self.update()
        finally:
            if isinstance(sc, InstallScene):
                sc.snap_enabled = True

    def boundingRect(self) -> QRectF:
        # incluye la cota (va del borde de la plancha al riel)
        sc = self.scene()
        _, _, w, h = self.obj.rect()
        r = QRectF(-2, -2, w + 4, h + 4)
        if isinstance(sc, InstallScene) and self.obj.show_dim:
            pn = sc.panel
            r = r.united(QRectF(-self.obj.x - 20, -self.obj.y - 20,
                                pn.width + 40, pn.height + 40))
        return r

    def shape(self) -> QPainterPath:
        _, _, w, h = self.obj.rect()
        path = QPainterPath()
        path.addRect(QRectF(0, 0, w, h))
        return path

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        p.translate(-self.obj.x, -self.obj.y)
        D.paint_rail(p, self.obj, self.isSelected())
        sc = self.scene()
        if isinstance(sc, InstallScene):
            D.paint_rail_dimension(p, sc.panel, self.obj,
                                   D.label_size(sc.panel))

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.scene():
            sc = self.scene()
            if isinstance(sc, InstallScene):
                # al empezar a moverse, recuerda qué equipos lleva montados
                self._carry = self.obj.mounted(sc.panel.devices)
                if not sc.snap_enabled:
                    return value
            # rejilla sobre el EJE del riel (alturas redondas) y el inicio
            h = self.obj.thickness / 2
            if self.obj.vertical:
                return QPointF(_snap(value.x() + h) - h, _snap(value.y()))
            return QPointF(_snap(value.x()), _snap(value.y() + h) - h)
        if change == QGraphicsItem.ItemPositionHasChanged:
            dx = self.pos().x() - self.obj.x
            dy = self.pos().y() - self.obj.y
            self._sync_model_pos()
            sc = self.scene()
            if isinstance(sc, InstallScene):
                sc.carry_devices(self._carry, dx, dy)
                sc.node_moved()
        return super().itemChange(change, value)


class DeviceItem(_MovableMixin, QGraphicsItem):
    def __init__(self, dev: PanelDevice):
        super().__init__()
        self.obj = dev
        self.hover_pin = ""
        self.used: set = set()
        flags = (QGraphicsItem.ItemIsSelectable
                 | QGraphicsItem.ItemSendsGeometryChanges)
        # el conector de panel va donde lo puso el modo Sistema (en la pared)
        if not (dev.port and dev.footprint.mount == "wall"):
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.setAcceptHoverEvents(True)
        self.setPos(dev.x, dev.y)
        self.setZValue(-10)

    def boundingRect(self) -> QRectF:
        w, h = self.obj.size()
        r = QRectF(-6, -10, w + 12, h + 16)
        # los conectores que salen del cuerpo, con el del cable enchufado
        for q in self._connectors(80.0):
            r = r.united(q)
        return r

    def _connectors(self, beyond: float):
        """Zona de cada conector de un equipo de campo, hasta ``beyond`` mm
        más allá de su frente."""
        w, h = self.obj.size()
        for name in self.obj.face:
            loc = self.obj.socket_local(name)
            if loc is None:
                continue
            vx, vy = self.obj.face_out(name)
            a = QPointF(min(max(loc[0], 0.0), w), min(max(loc[1], 0.0), h))
            b = QPointF(loc[0] + vx * beyond, loc[1] + vy * beyond)
            m = 10.0 if beyond <= 0 else 30.0
            yield QRectF(a, b).normalized().adjusted(
                -m * abs(vy), -m * abs(vx), m * abs(vy), m * abs(vx))

    def shape(self) -> QPainterPath:
        w, h = self.obj.size()
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addRect(QRectF(-2, -2, w + 4, h + 4))
        for q in self._connectors(0.0):
            path.addRect(q)
        return path

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.translate(-self.obj.x, -self.obj.y)
        sc = self.scene()
        ref_mm = D.label_size(sc.panel) if isinstance(sc, InstallScene) else 4.2
        D.paint_device(p, self.obj, selected=self.isSelected(),
                       hover_pin=self.hover_pin, used_pins=self.used,
                       ref_mm=ref_mm,
                       mates=D.face_mates(sc.panel, self.obj)
                       if isinstance(sc, InstallScene) else None)

    def pin_at(self, scene_pt: QPointF) -> str:
        best, best_d = "", PAD_HIT
        for pin in self.obj.pins:
            pos = self.obj.pad_pos(pin)
            if pos is None:
                continue
            d = math.hypot(pos[0] - scene_pt.x(), pos[1] - scene_pt.y())
            if d <= best_d:
                best, best_d = pin, d
        return best

    def hoverMoveEvent(self, e):
        pin = self.pin_at(e.scenePos())
        if pin != self.hover_pin:
            self.hover_pin = pin
            self.update()
            if pin:
                self.setToolTip(f"{self.obj.ref}:{pin}")
            else:
                self.setToolTip(self.obj.description or self.obj.part_number)
        super().hoverMoveEvent(e)

    def hoverLeaveEvent(self, e):
        if self.hover_pin:
            self.hover_pin = ""
            self.update()
        super().hoverLeaveEvent(e)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.scene():
            sc = self.scene()
            x, y = _snap(value.x(), 1.0), _snap(value.y(), 1.0)
            if isinstance(sc, InstallScene) and sc.snap_enabled:
                y = sc.rail_snap_y(self.obj, x, y)
                x = sc.neighbor_snap_x(self.obj, value.x(), y)
            return QPointF(x, y)
        if change == QGraphicsItem.ItemPositionHasChanged:
            self._sync_model_pos()
            sc = self.scene()
            if isinstance(sc, InstallScene):
                sc.node_moved()
        return super().itemChange(change, value)

    def refresh(self):
        self.prepareGeometryChange()
        self.setPos(self.obj.x, self.obj.y)
        self.update()


class HandleItem(QGraphicsItem):
    """Asa de un quiebre (de hilo o de cable): arrastrable. Tiene tamaño fijo
    en pantalla para poder tomarla con cualquier zoom."""

    SIZE = 7.0        # px (radio de captura)

    def __init__(self, owner, index: int):
        super().__init__()
        self.owner = owner
        self.index = index
        self.setFlags(QGraphicsItem.ItemIsMovable
                      | QGraphicsItem.ItemSendsGeometryChanges
                      | QGraphicsItem.ItemIgnoresTransformations)
        self.setZValue(50)
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip(_tr("Drag to move the bend · double click removes it"))

    def boundingRect(self) -> QRectF:
        s = self.SIZE
        return QRectF(-s, -s, 2 * s, 2 * s)

    def paint(self, p, opt, widget=None):
        s = 4.5
        p.setPen(QPen(QColor("#01579b"), 1.5))
        p.setBrush(QColor("#ffffff"))
        p.drawRect(QRectF(-s, -s, 2 * s, 2 * s))

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.scene():
            return QPointF(_snap(value.x()), _snap(value.y()))
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.owner.handle_moved(self.index, self.pos())
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, e):
        self.owner.remove_point(self.index)
        e.accept()

    def mousePressEvent(self, e):
        start = getattr(self.owner, "begin_handle", None)
        if start is not None and e.button() == Qt.LeftButton:
            start(self)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        done = getattr(self.owner, "handle_released", None)
        if done is not None:
            # después del evento: el dueño puede rehacer sus asas
            QTimer.singleShot(0, lambda i=self.index: done(i))


class _RouteItem(QGraphicsObject):
    """Base de hilos y cables: ruta editable con asas al seleccionarse."""

    def __init__(self, obj):
        super().__init__()
        self.obj = obj
        self.state = D.STATE_FULL
        self._handles: list[HandleItem] = []
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setZValue(10)

    # --- a implementar -------------------------------------------------
    def route(self) -> list:
        raise NotImplementedError

    def editable_range(self) -> tuple[int, int]:
        """Índices de ``obj.points`` editables con asas."""
        return 0, len(self.obj.points)

    def _width(self) -> float:
        return 6.0

    # --- geometría -----------------------------------------------------
    def boundingRect(self) -> QRectF:
        pts = self.route()
        if not pts:
            return QRectF()
        xs = [x for x, _ in pts]
        ys = [y for _, y in pts]
        m = self._width() + 12
        return QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m,
                      max(ys) - min(ys) + 2 * m)

    def shape(self) -> QPainterPath:
        pts = self.route()
        if len(pts) < 2:
            return QPainterPath()
        return _stroke_shape(pts, self._width() + 3)

    def refresh(self):
        self.prepareGeometryChange()
        self._place_handles()
        self.update()

    # --- asas ----------------------------------------------------------
    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            self._rebuild_handles()
        return super().itemChange(change, value)

    def _rebuild_handles(self):
        sc = self.scene()
        for h in self._handles:
            discard(h)
        self._handles = []
        if not self.isSelected() or sc is None:
            return
        lo, hi = self.editable_range()
        for i in range(lo, hi):
            h = HandleItem(self, i)
            sc.addItem(h)
            self._handles.append(h)
        self._place_handles()

    def _place_handles(self):
        for h in self._handles:
            if 0 <= h.index < len(self.obj.points):
                x, y = self.obj.points[h.index]
                h.setFlag(QGraphicsItem.ItemSendsGeometryChanges, False)
                h.setPos(x, y)
                h.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)

    # --- quiebres en ángulo recto (hilos y conductores) -----------------
    ORTHO = False

    def _tail(self) -> int:
        """Puntos finales de ``route()`` que no están en ``obj.points``
        (1 si termina en un borne, 0 si la punta va suelta; -1 si no
        cuadra)."""
        t = len(self.route()) - self.fixed_head() - len(self.obj.points)
        return t if t in (0, 1) else -1

    def begin_handle(self, handle) -> None:
        if not self.ORTHO:
            return
        self.begin_drag()
        if self._tail() < 0:
            return
        self._hdrag = {"handle": handle,
                       "k": handle.index + self.fixed_head(),
                       "route": list(self.route()), "moved": False}
        for h in self._handles:
            h.setVisible(h is handle)

    def _ortho_moved(self, pos: QPointF) -> None:
        d = self._hdrag
        handle, k, R0 = d["handle"], d["k"], d["route"]
        if tuple(R0[k]) == (pos.x(), pos.y()) and not d["moved"]:
            return
        d["moved"] = True
        new, nk = orthogonal_move(R0, k, (pos.x(), pos.y()))
        head = self.fixed_head()
        tail = len(R0) - head - len(self.obj.points)
        self.prepareGeometryChange()
        self.obj.points[:] = [[round(x, 2), round(y, 2)]
                              for x, y in new[head:len(new) - tail]]
        handle.index = nk - head
        self.update()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_edited(self)

    def handle_released(self, index: int):
        d = getattr(self, "_hdrag", None)
        self._hdrag = None
        if d is None:
            return
        if not d["moved"]:
            self._rebuild_handles()      # vuelven a verse las demás asas
            return
        R = self.route()
        head, tail = self.fixed_head(), self._tail()
        # las esquinas que quedaron alineadas con sus vecinas se borran
        bends = clean_bends(R[head - 1], R[head:-1], R[-1])
        self.obj.points[:] = bends if tail == 1 else bends + [list(R[-1])]
        self._rebuild_handles()
        self.refresh()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_edited(self)

    def handle_moved(self, index: int, pos: QPointF):
        if getattr(self, "_hdrag", None) is not None:
            self._ortho_moved(pos)
            return
        if 0 <= index < len(self.obj.points):
            self.obj.points[index] = [pos.x(), pos.y()]
            self.prepareGeometryChange()
            self.update()
            sc = self.scene()
            if isinstance(sc, InstallScene):
                sc.route_edited(self)

    def remove_point(self, index: int):
        self._hdrag = None
        lo, hi = self.editable_range()
        if lo <= index < hi and len(self.obj.points) > self.min_points():
            del self.obj.points[index]
            self._rebuild_handles()
            self.refresh()
            sc = self.scene()
            if isinstance(sc, InstallScene):
                sc.route_edited(self)

    def min_points(self) -> int:
        return 0

    # --- arrastrar un tramo (como en KiCad): se mueve en perpendicular y
    #     los extremos fijos (bornes, chaqueta) quedan unidos con un quiebre
    def fixed_head(self) -> int:
        """Puntos iniciales de ``route()`` que no se mueven."""
        return 1

    def _segment_at(self, pos: QPointF) -> int:
        pts = self.route()
        best_i, best_d = -1, float("inf")
        for i in range(len(pts) - 1):
            d = _seg_dist((pos.x(), pos.y()), pts[i], pts[i + 1])
            if d < best_d:
                best_i, best_d = i, d
        return best_i

    def begin_drag(self) -> None:
        """Antes de editar (los conductores fijan sus quiebres automáticos)."""

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        sc = self.scene()
        self._drag = None
        if (e.button() == Qt.LeftButton and isinstance(sc, InstallScene)
                and sc.tool == sc.TOOL_SELECT
                and not (e.modifiers() & (Qt.ControlModifier
                                          | Qt.ShiftModifier))):
            self._drag = {"pos": e.scenePos(), "seg": self._segment_at(
                e.scenePos()), "route": list(self.route()), "moved": False}
            e.accept()

    def mouseMoveEvent(self, e):
        d = getattr(self, "_drag", None)
        if d is None:
            super().mouseMoveEvent(e)
            return
        delta = e.scenePos() - d["pos"]
        if not d["moved"] and math.hypot(delta.x(), delta.y()) < 1.0:
            return
        if not d["moved"]:
            d["moved"] = True
            self.begin_drag()
        self.drag_by(d, delta.x(), delta.y())
        self.prepareGeometryChange()
        self._place_handles()
        self.update()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_dragging(self)

    def mouseReleaseEvent(self, e):
        d = getattr(self, "_drag", None)
        self._drag = None
        super().mouseReleaseEvent(e)
        if d is not None and d["moved"]:
            self.finish_drag()
            self._rebuild_handles()
            self.refresh()
            sc = self.scene()
            if isinstance(sc, InstallScene):
                sc.route_edited(self)

    def drag_by(self, d: dict, dx: float, dy: float) -> None:
        """Mueve el tramo ``d['seg']`` de la ruta original."""
        R = [tuple(p) for p in d["route"]]
        i = d["seg"]
        head = self.fixed_head()
        if i < 0 or i >= len(R) - 1 or i < head - 1:
            return
        a, b = R[i], R[i + 1]
        horizontal = abs(b[0] - a[0]) >= abs(b[1] - a[1])
        if horizontal:
            v = _snap(a[1] + dy, 1.0)
            na, nb = (a[0], v), (b[0], v)
        else:
            v = _snap(a[0] + dx, 1.0)
            na, nb = (v, a[1]), (v, b[1])
        # los extremos fijos se quedan y se unen con un quiebre nuevo
        new = R[:i] + ([a, na] if i < head else [na])
        if i + 1 >= len(R) - 1:
            new += [nb, b]
        else:
            new += [nb] + R[i + 2:]
        self.set_route(new)

    def set_route(self, full: list) -> None:
        """Guarda los quiebres a partir de la ruta completa."""
        head = self.fixed_head()
        self.obj.points[:] = [[round(x, 2), round(y, 2)]
                              for x, y in full[head:-1]]

    def finish_drag(self) -> None:
        """Quita quiebres alineados o repetidos tras arrastrar."""
        R = self.route()
        head = self.fixed_head()
        if len(R) < head + 1:
            return
        bends = clean_bends(R[head - 1], R[head:-1], R[-1])
        self.obj.points[:] = bends

    def mouseDoubleClickEvent(self, e):
        """Doble clic sobre la ruta: agrega un quiebre en ese punto (en los
        de ángulo recto, sobre la línea, sin dejar diagonal)."""
        if self.ORTHO and self._tail() >= 0:
            self._ortho_insert(e)
            return
        pos = e.scenePos()
        pts = self.route()
        best_i, best_d = 0, float("inf")
        for i in range(len(pts) - 1):
            d = _seg_dist((pos.x(), pos.y()), pts[i], pts[i + 1])
            if d < best_d:
                best_i, best_d = i, d
        insert_at = self._route_index_to_points(best_i)
        self.obj.points.insert(insert_at, [_snap(pos.x()), _snap(pos.y())])
        self._rebuild_handles()
        self.refresh()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_edited(self)
        e.accept()

    def _route_index_to_points(self, seg_index: int) -> int:
        return seg_index

    def _ortho_insert(self, e) -> None:
        pos = (e.scenePos().x(), e.scenePos().y())
        R = self.route()
        lo = self.fixed_head() - 1          # el tramo de salida fijo, no
        i = min(range(lo, len(R) - 1),
                key=lambda k: _seg_dist(pos, R[k], R[k + 1]))
        (ax, ay), (bx, by) = R[i], R[i + 1]
        if ay == by:
            q = [_snap(pos[0]), ay]
        elif ax == bx:
            q = [ax, _snap(pos[1])]
        else:
            q = [_snap(pos[0]), _snap(pos[1])]
        self.obj.points.insert(i - lo, q)
        self._rebuild_handles()
        self.refresh()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_edited(self)
        e.accept()


def _seg_dist(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


class WireItem(_RouteItem):
    ORTHO = True

    def __init__(self, panel: Panel, wire: PanelWire):
        super().__init__(wire)
        self.panel = panel

    def route(self):
        return self.panel.wire_path(self.obj)

    def _width(self) -> float:
        return D.wire_width(self.obj.gauge) + 2

    def _route_index_to_points(self, seg_index: int) -> int:
        # la ruta incluye el borne inicial: el segmento i va antes del
        # punto intermedio i
        return seg_index


def orthogonal_move(route: list, k: int, p: tuple) -> tuple[list, int]:
    """Mueve el punto ``k`` de la ruta a ``p`` y mantiene los dos tramos que
    lo tocan en ángulo recto: si quedarían en diagonal, se agrega un codo
    que conserva la dirección (horizontal o vertical) que tenía ese tramo.
    Devuelve la ruta nueva y el índice del punto movido."""
    R = [tuple(q) for q in route]
    old = R[k]
    out = R[:k]
    if k > 0:
        a = R[k - 1]
        if a[0] != p[0] and a[1] != p[1]:
            horizontal = abs(old[0] - a[0]) >= abs(old[1] - a[1])
            out.append((a[0], p[1]) if horizontal else (p[0], a[1]))
    nk = len(out)
    out.append(tuple(p))
    if k + 1 < len(R):
        c = R[k + 1]
        if c[0] != p[0] and c[1] != p[1]:
            horizontal = abs(c[0] - old[0]) >= abs(c[1] - old[1])
            out.append((c[0], p[1]) if horizontal else (p[0], c[1]))
    out += R[k + 1:]
    return out, nk

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        w = self.obj
        D.paint_wire_path(p, self.route(), w.color, w.gauge,
                          terminal=w.terminal_a, terminal_b=w.terminal_b,
                          state=self.state,
                          label=D.fmt_length(self.panel.wire_length(w)),
                          selected=self.isSelected(),
                          label_mm=D.label_size(self.panel))


class CableItem(_RouteItem):
    def __init__(self, panel: Panel, cable: PanelCable):
        super().__init__(cable)
        self.panel = panel
        self.setZValue(20)

    def route(self):
        return list(self.panel.cable_path(self.obj))

    def boundingRect(self) -> QRectF:
        pts = list(self.panel.cable_path(self.obj))
        # incluye el abanico y las colas sueltas para la caja envolvente
        for i in range(len(self.obj.conductor_colors)):
            for side in ("A", "B"):
                pts += self.panel.breakout_path(self.obj, i, side)
                pts += self.panel.free_tail(self.obj, i, side)
        path = self.panel.cable_path(self.obj)
        for side in self.obj.crimped:
            if len(path) < 2:
                break
            (ex, ey), (qx, qy) = ((path[0], path[1]) if side == "A"
                                  else (path[-1], path[-2]))
            d = math.hypot(ex - qx, ey - qy) or 1.0
            L, hh = D.crimp_size(self.obj.crimped[side])
            k = (L + hh) / d
            pts.append((ex + (ex - qx) * k, ey + (ey - qy) * k))
        if not pts:
            return QRectF()
        xs = [x for x, _ in pts]
        ys = [y for _, y in pts]
        m = cable_od(self.obj) + 12
        return QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m,
                      max(ys) - min(ys) + 2 * m)

    def mouseDoubleClickEvent(self, e):
        pos = e.scenePos()
        pts = self.panel.cable_path(self.obj)
        best_i, best_d = 0, float("inf")
        for i in range(len(pts) - 1):
            d = _seg_dist((pos.x(), pos.y()), pts[i], pts[i + 1])
            if d < best_d:
                best_i, best_d = i, d
        self.obj.points.insert(best_i + 1, [_snap(pos.x()), _snap(pos.y())])
        self._rebuild_handles()
        self.refresh()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_edited(self)
        e.accept()

    def min_points(self) -> int:
        return 2

    def _width(self) -> float:
        return cable_od(self.obj)

    # --- cable que entra por un prensaestopas: queda anclado a la pared y
    #     lo que se mueve es su punta de adentro (con su conector crimpado)
    def _inner_index(self):
        """Índice en ``obj.points`` de la punta de adentro, o None si el
        cable no entra por la pared."""
        out = self.panel.outer_side(self.obj)
        if not out:
            return None
        return len(self.obj.points) - 1 if out == "A" else 0

    def editable_range(self) -> tuple[int, int]:
        i = self._inner_index()
        if i is None:
            return super().editable_range()
        if ("A" if i == 0 else "B") in self.obj.plugs:
            return 0, 0              # enchufado: se mueve con su equipo
        return i, i + 1

    def _move_inner(self, pos) -> int:
        self.panel.reroute_inner(self.obj, (_snap(pos[0], 1.0),
                                            _snap(pos[1], 1.0)))
        return self._inner_index()

    def handle_moved(self, index: int, pos: QPointF):
        if index != self._inner_index():
            super().handle_moved(index, pos)
            return
        new = self._move_inner((pos.x(), pos.y()))
        for h in self._handles:
            if h.index == index:
                h.index = new
        self.prepareGeometryChange()
        self.update()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.route_edited(self)

    def shape(self) -> QPainterPath:
        path = super().shape()
        pts = self.panel.cable_path(self.obj)
        for side in self.obj.crimped:
            if len(pts) < 2:
                break
            (ex, ey), (qx, qy) = ((pts[0], pts[1]) if side == "A"
                                  else (pts[-1], pts[-2]))
            if side in self.obj.plugs:
                continue
            n = math.hypot(ex - qx, ey - qy) or 1.0
            L, hh = D.crimp_size(self.obj.crimped[side])
            k = L / n
            path.addPath(_stroke_shape(
                [(ex, ey), (ex + (ex - qx) * k, ey + (ey - qy) * k)], hh))
        return path

    # arrastrar la chaqueta mueve el cable entero (los bornes quedan); si
    # entra por un prensaestopas, mueve su punta de adentro
    def drag_by(self, d: dict, dx: float, dy: float) -> None:
        i = self._inner_index()
        if i is not None and ("A" if i == 0 else "B") in self.obj.plugs:
            return
        if i is not None:
            x0, y0 = d.setdefault("inner", tuple(self.obj.points[i]))
            self._move_inner((x0 + dx, y0 + dy))
            return
        dx, dy = _snap(dx, 1.0), _snap(dy, 1.0)
        done = d.setdefault("done", (0.0, 0.0))
        self.panel.move_cable(self.obj, dx - done[0], dy - done[1])
        d["done"] = (dx, dy)

    def finish_drag(self) -> None:
        i = self._inner_index()
        if i is not None:
            side = "A" if i == 0 else "B"
            if side in self.obj.crimped and side not in self.obj.plugs:
                self._plug_crimped(side)

    PLUG_SNAP = 9.0      # mm: una punta soltada tan cerca de una toma entra

    def handle_released(self, index: int):
        if self.scene() is None or not (0 <= index < len(self.obj.points)):
            return
        pos = QPointF(*self.obj.points[index])
        n = len(self.obj.points)
        side = "A" if index == 0 else ("B" if index == n - 1 else "")
        if not side or side in self.obj.plugs:
            return
        if side in self.obj.crimped:
            # el conector crimpado: entra si su frente queda sobre la toma
            self._plug_crimped(side)
            return
        if self.obj.plugged(side):
            return
        best, bd = None, self.PLUG_SNAP
        for dev, name in self.panel.free_sockets(exclude=self.obj):
            sp = dev.socket_pos(name)
            if sp is None:
                continue
            d = math.hypot(sp[0] - pos.x(), sp[1] - pos.y())
            if d < bd:
                best, bd = (dev, name), d
        if best is None:
            return
        dev, name = best
        self.panel.plug_cable(self.obj, side, dev, name)
        self._rebuild_handles()
        self.refresh()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.refresh_object(self.obj)
            sc.status.emit(_tr("{0} end {1} plugged into {2} {3}").format(
                self.obj.ref, side, dev.ref, name))
            sc.selection_info.emit(self.obj)
            sc.changed.emit()

    CRIMP_SNAP = 25.0    # mm: el frente del conector soltado así de cerca

    def _plug_crimped(self, side: str) -> bool:
        """Enchufa el conector crimpado de la punta ``side`` en la toma más
        cercana a su frente (o a la punta de la chaqueta)."""
        pts = self.panel.cable_path(self.obj)
        if len(pts) < 2:
            return False
        (ex, ey), (qx, qy) = ((pts[0], pts[1]) if side == "A"
                              else (pts[-1], pts[-2]))
        n = math.hypot(ex - qx, ey - qy) or 1.0
        L = D.crimp_size(self.obj.crimped.get(side, ""))[0]
        fx, fy = ex + (ex - qx) / n * L, ey + (ey - qy) / n * L
        best, bd = None, self.CRIMP_SNAP
        for dev, name in self.panel.free_sockets(exclude=self.obj):
            sp = dev.socket_pos(name)
            if sp is None:
                continue
            d = min(math.hypot(sp[0] - fx, sp[1] - fy),
                    math.hypot(sp[0] - ex, sp[1] - ey))
            if name in dev.face and d >= self.CRIMP_SNAP:
                # soltado encima del equipo de campo: a su conector libre
                # más cercano
                w, h = dev.size()
                if any(dev.x <= x <= dev.x + w and dev.y <= y <= dev.y + h
                       for x, y in ((fx, fy), (ex, ey))):
                    d = self.CRIMP_SNAP - 1.0 / (1.0 + d)
            if d < bd:
                best, bd = (dev, name), d
        if best is None:
            return False
        dev, name = best
        self.panel.plug_cable(self.obj, side, dev, name)
        self._rebuild_handles()
        self.refresh()
        sc = self.scene()
        if isinstance(sc, InstallScene):
            sc.refresh_object(self.obj)
            sc.status.emit(_tr("{0}: {1} plugged into {2} {3}").format(
                self.obj.ref, self.obj.crimped.get(side, ""), dev.ref, name))
            sc.plug_changed.emit(self.obj)
            sc.selection_info.emit(self.obj)
            sc.changed.emit()
        return True

    # puntas de los conductores: se arrastran hasta un borne. Las sueltas
    # se pueden tomar siempre (aunque el cable no esté seleccionado); las
    # aterrizadas, solo con el cable seleccionado (si no, taparían bornes)
    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSceneHasChanged and value is not None:
            self._rebuild_handles()
        elif change == QGraphicsItem.ItemVisibleHasChanged:
            for t in getattr(self, "_tips", []):
                t.place()
        return super().itemChange(change, value)

    def _rebuild_handles(self):
        super()._rebuild_handles()
        for t in getattr(self, "_tips", []):
            discard(t)
        self._tips = []
        sc = self.scene()
        if sc is None:
            return
        sel = self.isSelected()
        for i in range(len(self.obj.conductor_colors)):
            for side in ("A", "B"):
                if not sel and not self.panel.free_tail(self.obj, i, side):
                    continue
                t = TipHandle(self, i, side)
                sc.addItem(t)
                self._tips.append(t)
        self._place_handles()

    def _place_handles(self):
        super()._place_handles()
        for t in getattr(self, "_tips", []):
            t.place()

    def tip_pos(self, idx: int, side: str):
        if self.obj.plugged(side):
            return None                  # enchufado: no hay puntas sueltas
        pr = self.obj.end(idx, side)
        if pr is not None:
            return self.panel.pad_pos(pr)
        tail = self.panel.free_tail(self.obj, idx, side)
        return tail[-1] if tail else None

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        D.paint_cable(p, self.panel, self.obj, state=self.state,
                      selected=self.isSelected())


class TipHandle(QGraphicsItem):
    """Punta de un conductor de cable: se arrastra hasta un borne para
    aterrizarlo; soltada lejos de un borne lo deja suelto."""

    R = 6.5   # px

    def __init__(self, owner: "CableItem", idx: int, side: str):
        super().__init__()
        self.owner = owner
        self.idx = idx
        self.side = side
        self.setFlags(QGraphicsItem.ItemIgnoresTransformations)
        self.setZValue(55)
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        code = owner.obj.conductor_colors[idx]
        self.setToolTip(_tr("Conductor {0} ({1}), end {2}: drag it onto a "
                            "terminal").format(idx + 1, code, side))
        self._drag = False

    def place(self):
        pos = self.owner.tip_pos(self.idx, self.side)
        self.setVisible(pos is not None and self.owner.isVisible())
        if pos is not None and not self._drag:
            self.setPos(*pos)

    def boundingRect(self) -> QRectF:
        r = self.R + 2
        return QRectF(-r, -r, 2 * r, 2 * r)

    def paint(self, p, opt, widget=None):
        if not (self.owner.isSelected() or self._drag):
            return          # cable sin seleccionar: la punta ya la dibuja él
        p.setRenderHint(QPainter.Antialiasing, True)
        code = self.owner.obj.conductor_colors[self.idx]
        landed = self.owner.obj.end(self.idx, self.side) is not None
        dot = QPainterPath()
        dot.addEllipse(QPointF(0, 0), self.R, self.R)
        from .wirecolor import fill_shape
        fill_shape(p, dot, code)
        p.setPen(QPen(QColor("#00b0ff" if not landed else "#2e7d32"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(dot)

    def mousePressEvent(self, e):
        self._drag = True
        self.update()
        e.accept()

    def mouseMoveEvent(self, e):
        sc = self.scene()
        pos = e.scenePos()
        pad = sc.pad_at(pos) if isinstance(sc, InstallScene) else None
        if pad is not None:
            pp = sc.panel.pad_pos(pad)
            if pp is not None:
                pos = QPointF(*pp)
        self.setPos(pos)
        if isinstance(sc, InstallScene):
            start = sc.panel.fan_start(self.owner.obj, self.idx, self.side)
            path = QPainterPath()
            if start is not None:
                path.moveTo(QPointF(*start))
                path.lineTo(pos)
            sc._rubber.setPath(path)
            sc.status.emit(sc.panel.pad_label(pad) if pad is not None
                           else _tr("Drop it on a terminal"))

    def mouseReleaseEvent(self, e):
        self._drag = False
        sc = self.scene()
        if not isinstance(sc, InstallScene):
            return
        sc._rubber.setPath(QPainterPath())
        owner = self.owner
        if not owner.isSelected():
            # se tomó la punta sin seleccionar el cable: queda seleccionado
            # (después de aterrizar, que reconstruye las puntas)
            def select_owner():
                if owner.scene() is sc:
                    sc.clearSelection()
                    owner.setSelected(True)
            QTimer.singleShot(0, select_owner)
        pad = sc.pad_at(e.scenePos())
        c = self.owner.obj
        if pad is not None:
            sc.land_end(c, self.idx, self.side, pad)
        elif c.end(self.idx, self.side) is not None:
            start = sc.panel.pad_pos(c.end(self.idx, self.side))
            if start is not None and math.dist(
                    start, (e.scenePos().x(), e.scenePos().y())) > 8:
                sc.unland_end(c, self.idx, self.side)
            else:
                self.place()
        else:
            self.place()


class _EndRoute:
    """Vista de los quiebres de un conductor de cable (``end_points``) con
    la interfaz de un hilo para reusar las asas de edición."""

    def __init__(self, panel: Panel, cable: PanelCable, idx: int, side: str):
        self.panel = panel
        self.cable = cable
        self.idx = idx
        self.side = side
        self.key = f"{idx}:{side}"

    @property
    def id(self) -> str:
        return f"{self.cable.id}#{self.key}"

    @property
    def step(self) -> str:
        return self.cable.step

    @property
    def points(self) -> list:
        if self.key in self.cable.end_points:
            return self.cable.end_points[self.key]
        return self.panel.auto_breakout(self.cable, self.idx, self.side)

    def materialize(self) -> None:
        """Al editarlo a mano, los quiebres automáticos pasan a ser propios."""
        if self.key not in self.cable.end_points:
            self.cable.end_points[self.key] = [
                list(p) for p in
                self.panel.auto_breakout(self.cable, self.idx, self.side)]


class ConductorItem(_RouteItem):
    """Tramo de un conductor desde la chaqueta hasta su borne: se dibuja con
    el cable; este item solo permite seleccionarlo y editar sus quiebres."""

    ORTHO = True

    def __init__(self, panel: Panel, cable: PanelCable, idx: int, side: str):
        super().__init__(_EndRoute(panel, cable, idx, side))
        self.panel = panel
        self.setZValue(40)

    def route(self):
        return self.panel.breakout_path(self.obj.cable, self.obj.idx,
                                        self.obj.side)

    def _width(self) -> float:
        return D.wire_width(self.obj.cable.gauge) + 2

    def _route_index_to_points(self, seg_index: int) -> int:
        # la ruta es [chaqueta, salida del abanico, quiebres…, borne]
        return max(0, seg_index - 1)

    def fixed_head(self) -> int:
        return 2

    def begin_drag(self) -> None:
        self.obj.materialize()

    def handle_moved(self, index, pos):
        self.obj.materialize()
        super().handle_moved(index, pos)

    def remove_point(self, index):
        self.obj.materialize()
        super().remove_point(index)

    def mouseDoubleClickEvent(self, e):
        self.obj.materialize()
        super().mouseDoubleClickEvent(e)

    def paint(self, p, opt, widget=None):
        if not self.isSelected():
            return
        pts = self.route()
        if len(pts) < 2:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(0, 176, 255, 150), self._width() + 2,
                      Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(D.rounded_path(pts, 3.0))


# ===================================================================
#  Escena
# ===================================================================
class JumperItem(QGraphicsItem):
    """Puente enchufable: seleccionable y borrable; se mueve con los
    equipos (su forma sale de las posiciones de los bornes)."""

    def __init__(self, panel: Panel, jumper: PanelJumper):
        super().__init__()
        self.panel = panel
        self.obj = jumper
        self.state = D.STATE_FULL
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setZValue(40)

    def _pts(self):
        return [pt for pt in (self.panel.pad_pos(pr) for pr in self.obj.pads)
                if pt is not None]

    def boundingRect(self) -> QRectF:
        pts = self._pts()
        if not pts:
            return QRectF()
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        return QRectF(min(xs) - 5, min(ys) - 5, max(xs) - min(xs) + 10,
                      max(ys) - min(ys) + 10)

    def shape(self) -> QPainterPath:
        pts = self._pts()
        if len(pts) < 2:
            return QPainterPath()
        pts.sort()
        return _stroke_shape(pts, 5.0)

    def refresh(self):
        self.prepareGeometryChange()
        self.update()

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing, True)
        D.paint_jumper(p, self.panel, self.obj, state=self.state,
                       selected=self.isSelected())


class DrcOverlay(QGraphicsItem):
    """Anillos rojos (error) / naranjas (aviso) sobre los bornes con
    problemas del DRC."""

    def __init__(self, panel: Panel):
        super().__init__()
        self.panel = panel
        self.marks: list[tuple[tuple, str]] = []   # ((dev_id, pin), sev)
        self.setZValue(70)
        self.setAcceptedMouseButtons(Qt.NoButton)

    def boundingRect(self) -> QRectF:
        return D.panel_bounds(self.panel).adjusted(-20, -20, 20, 20)

    def paint(self, p, opt, widget=None):
        if not self.marks:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        for (did, pin), sev in self.marks:
            pos = self.panel.pad_pos(PadRef(did, pin))
            if pos is None:
                continue
            col = QColor("#d50000") if sev == "error" else QColor("#ff9100")
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(col, 1.2))
            p.drawEllipse(QPointF(*pos), 5.2, 5.2)
            p.setPen(QPen(col, 0.6, Qt.DashLine))
            p.drawEllipse(QPointF(*pos), 7.0, 7.0)


class InstallScene(QGraphicsScene):
    grid_step = GRID                   # paso de las flechas (mm)
    changed = Signal()                 # cambio del modelo (para guardar/undo)
    selection_info = Signal(object)    # objeto del modelo seleccionado o None
    status = Signal(str)               # mensajes para la barra de estado
    context_requested = Signal(object)  # QPoint de pantalla (menú contextual)
    exit_activated = Signal(str)       # id del puerto del Sistema (doble clic)
    plug_changed = Signal(object)      # cable enchufado/desenchufado a mano
    landing_changed = Signal(bool)     # aterrizando conductores con clic

    TOOL_SELECT = "select"
    TOOL_WIRE = "wire"
    TOOL_JUMPER = "jumper"

    def __init__(self, panel: Panel):
        super().__init__()
        # sin índice espacial: ver HarnessScene (scene.py)
        self.setItemIndexMethod(QGraphicsScene.NoIndex)
        self.panel = panel
        self.current_step: int | None = None
        self.tool = self.TOOL_SELECT
        self.snap_enabled = True
        # valores por defecto de los hilos nuevos (los fija el widget)
        self.wire_defaults = {"color": "BK", "gauge": "14", "terminal": ""}
        self.default_step = ""
        # hilos sin quiebres: se enrutan solos en ángulo recto / canaleta
        self.auto_route = True
        # aterrizar conductores de un cable con clic: [(cable, idx, lado), …]
        self._land_queue: list = []
        self._items: dict[str, QGraphicsItem] = {}
        self._drawing: dict | None = None
        self._jumper_start: PadRef | None = None
        self._drc_marks: list = []
        self._drc = None
        self._rubber = QGraphicsPathItem()
        self._rubber.setZValue(60)
        self._rubber.setPen(QPen(QColor("#00b0ff"), 1.2, Qt.DashLine))
        self.selectionChanged.connect(self._on_selection)
        self.rebuild()

    # ----- construcción ------------------------------------------------
    def rebuild(self) -> None:
        self._drawing = None
        self._jumper_start = None
        sel = {k for k, it in self._items.items() if it.isSelected()}
        self.blockSignals(True)
        discard_all(self)
        self._items = {}
        self._rubber = QGraphicsPathItem()
        self._rubber.setZValue(60)
        self._rubber.setPen(QPen(QColor("#00b0ff"), 1.2, Qt.DashLine))
        self.addItem(self._rubber)
        self.addItem(PlateItem(self.panel, D.panel_background(self.panel)))
        provider = getattr(self, "exits_provider", None)
        for ex in (provider() if provider else []):
            self.addItem(ExitItem(self.panel, ex))
        for r in self.panel.rails:
            self._add(r.id, RailItem(r))
        for d in self.panel.devices:
            self._add(d.id, DeviceItem(d))
        for w in self.panel.wires:
            self._add(w.id, WireItem(self.panel, w))
        for c in self.panel.cables:
            self._add(c.id, CableItem(self.panel, c))
            self._add_conductors(c)
        for j in self.panel.jumpers:
            self._add(j.id, JumperItem(self.panel, j))
        self._drc = DrcOverlay(self.panel)
        self._drc.marks = list(self._drc_marks)
        self.addItem(self._drc)
        self.blockSignals(False)
        for k in sel:
            if k in self._items:
                self._items[k].setSelected(True)
        # el clear() se hizo con señales bloqueadas: se informa la selección
        # real para que el panel de propiedades no siga apuntando a un objeto
        # borrado
        self._on_selection()
        self.apply_step()
        self._update_used()
        self._update_rect()

    def _add(self, key: str, item: QGraphicsItem) -> None:
        self._items[key] = item
        self.addItem(item)

    def _add_conductors(self, c: PanelCable) -> None:
        """Un item por cada extremo de conductor aterrizado (quiebres).
        Los que estaban elegidos lo siguen estando: si no, al editar el
        cable la selección pasaba a la plancha."""
        chosen = set()
        self._rebuilding_conductors = True
        try:
            self._swap_conductors(c, chosen)
        finally:
            self._rebuilding_conductors = False
        # si alguno elegido ya no existe, la selección sí cambió
        if chosen and not all(k in self._items and self._items[k].isSelected()
                              for k in chosen):
            self._on_selection()

    def _swap_conductors(self, c: PanelCable, chosen: set) -> None:
        for k in [k for k, it in self._items.items()
                  if isinstance(it, ConductorItem) and it.obj.cable is c]:
            it = self._items.pop(k)
            if it.isSelected():
                chosen.add(k)
            for h in it._handles:
                if h.scene() is self:
                    discard(h)
            it._handles = []
            discard(it)
        for i in range(len(c.conductor_colors)):
            for side in ("A", "B"):
                if c.end(i, side) is not None:
                    ci = ConductorItem(self.panel, c, i, side)
                    self._add(ci.obj.id, ci)
                    if ci.obj.id in chosen:
                        ci.setSelected(True)

    def item_for(self, obj_id: str):
        return self._items.get(obj_id)

    def _update_rect(self) -> None:
        b = D.panel_bounds(self.panel)
        self.setSceneRect(b.adjusted(-150, -150, 150, 150))

    def _update_used(self) -> None:
        used = D.used_pins(self.panel)
        for it in self._items.values():
            if isinstance(it, DeviceItem):
                it.used = used.get(it.obj.id, set())
                it.update()

    # ----- pasos ---------------------------------------------------------
    def set_step(self, index: int | None) -> None:
        self.current_step = index
        self.apply_step()

    def set_drc_marks(self, marks) -> None:
        """``marks``: [((device_id, pin), severidad), …] de esta plancha."""
        self._drc_marks = list(marks)
        if self._drc is not None:
            self._drc.marks = list(marks)
            self._drc.update()

    def apply_step(self) -> None:
        for it in self._items.values():
            if isinstance(it, JumperItem):
                si = self.panel.step_index(it.obj.step)
                st = D.step_state(si, self.current_step)
                it.state = st
                it.setVisible(st != D.STATE_HIDDEN)
                it.update()
                continue
            if isinstance(it, _RouteItem):
                si = self.panel.step_index(it.obj.step)
                st = D.step_state(si, self.current_step)
                it.state = st
                it.setVisible(st != D.STATE_HIDDEN)
                it.setZValue((30 if st == D.STATE_CURRENT else 10)
                             + (5 if isinstance(it, CableItem) else 0))
                it.update()

    # ----- notificaciones de items ---------------------------------------
    def node_moved(self) -> None:
        # latiguillos cuyo equipo se movió: se vuelven a doblar en escuadra
        for c in self.panel.cables:
            if c.plugs and self.panel.patch_stale(c):
                self.panel.route_patch(c)
                it = self._items.get(c.id)
                if it is not None:
                    it._rebuild_handles()
        for it in self._items.values():
            if isinstance(it, (_RouteItem, JumperItem)):
                it.refresh()
        if self._drc is not None:
            self._drc.update()
        self.changed.emit()

    def route_dragging(self, item) -> None:
        """Durante el arrastre: repinta lo que depende de esa ruta."""
        obj = getattr(item.obj, "cable", item.obj)
        if isinstance(obj, PanelCable):
            for it in self._items.values():
                if (it is not item and isinstance(it, (CableItem, ConductorItem))
                        and getattr(it.obj, "cable", it.obj) is obj):
                    it.prepareGeometryChange()
                    it._place_handles()
                    it.update()

    def land_end(self, c: PanelCable, idx: int, side: str,
                 pad: PadRef) -> None:
        key = f"{idx}:{side}"
        c.ends[key] = PadRef(pad.device, pad.pin)
        c.auto_ends = [k for k in c.auto_ends if k != key]
        c.end_points.pop(key, None)
        self._after_land(c)
        self.status.emit(_tr("{0} conductor {1} ({2}) → {3}").format(
            c.ref, idx + 1, c.conductor_colors[idx], self.panel.pad_label(pad)))

    def unland_end(self, c: PanelCable, idx: int, side: str) -> None:
        key = f"{idx}:{side}"
        c.ends.pop(key, None)
        c.auto_ends = [k for k in c.auto_ends if k != key]
        c.end_points.pop(key, None)
        self._after_land(c)

    def _after_land(self, c: PanelCable) -> None:
        def later():
            self.refresh_object(c)
            it = self._items.get(c.id)
            if it is not None:
                it._rebuild_handles()
            self.changed.emit()
            self.selection_info.emit(c)
        # se difiere: la punta que se suelta se borra al reconstruir
        QTimer.singleShot(0, later)

    def route_edited(self, item) -> None:
        obj = item.obj
        if isinstance(obj, _EndRoute):
            obj = obj.cable
        # la chaqueta y sus conductores se repintan juntos
        if isinstance(obj, PanelCable):
            for it in self._items.values():
                if (it is not item and isinstance(it, (CableItem, ConductorItem))
                        and getattr(it.obj, "cable", it.obj) is obj):
                    it.refresh()
        self.changed.emit()
        self.selection_info.emit(obj)

    def carry_devices(self, devices, dx: float, dy: float) -> None:
        """Mueve los equipos montados junto con su riel."""
        if not devices or (dx == 0 and dy == 0):
            return
        self.snap_enabled = False
        try:
            for d in devices:
                d.x += dx
                d.y += dy
                it = self._items.get(d.id)
                if it is not None:
                    it.setFlag(QGraphicsItem.ItemSendsGeometryChanges, False)
                    it.setPos(d.x, d.y)
                    it.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        finally:
            self.snap_enabled = True

    def neighbor_snap_x(self, dev: PanelDevice, x: float, y: float) -> float:
        """En la misma fila (riel), pega el equipo al borde del vecino si
        queda a menos de NEIGHBOR_SNAP mm y evita solaparlo."""
        w, h = dev.size()
        best = None
        for o in self.panel.devices:
            if o is dev:
                continue
            ow, oh = o.size()
            # misma fila: se solapan en vertical
            if min(y + h, o.y + oh) - max(y, o.y) <= 0.5:
                continue
            for cand in (o.x + ow, o.x - w):      # a su derecha / izquierda
                d = abs(x - cand)
                if d <= NEIGHBOR_SNAP and (best is None or d < best[0]):
                    best = (d, cand)
        if best is not None:
            x = best[1]
        else:
            x = _snap(x, 1.0)
        # sin solapes con equipos de la misma fila
        for o in self.panel.devices:
            if o is dev:
                continue
            ow, oh = o.size()
            if min(y + h, o.y + oh) - max(y, o.y) <= 0.5:
                continue
            if min(x + w, o.x + ow) - max(x, o.x) > 0.05:
                # se empuja al lado más cercano
                left, right = o.x - w, o.x + ow
                x = left if abs(x - left) < abs(x - right) else right
        return round(x, 2)

    def rail_snap_y(self, dev: PanelDevice, x: float, y: float) -> float:
        """Si el equipo queda sobre un riel DIN horizontal, centra su
        altura en el riel (como al encajarlo)."""
        # solo los equipos de riel DIN se encajan (un conector de arnés no)
        if not dev.footprint.din_mountable():
            return y
        w, _ = dev.size()
        # el clip puede no estar al medio (fuentes de 24 V…): offset de riel
        _, ly = dev.rail_local()
        cy = y + ly
        for r in self.panel.rails:
            if r.kind != "din" or r.vertical:
                continue
            rcy = r.y + r.thickness / 2
            if (abs(cy - rcy) < RAIL_SNAP and r.x - w / 2 <= x <= r.x + r.length
                    - w / 2):
                return rcy - ly
        return y

    # ----- selección -----------------------------------------------------
    def _on_selection(self) -> None:
        if getattr(self, "_rebuilding_conductors", False):
            return
        sel = self.selected_objects()
        self.selection_info.emit(sel[0] if len(sel) == 1 else None)

    def selected_objects(self) -> list:
        out = []
        for it in self.selectedItems():
            obj = getattr(it, "obj", None)
            if isinstance(obj, _EndRoute):
                obj = obj.cable
            if obj is not None and not any(o is obj for o in out):
                out.append(obj)
        return out

    def selected_conductors(self) -> list:
        """(cable, índice, lado) de los conductores seleccionados."""
        return [(it.obj.cable, it.obj.idx, it.obj.side)
                for it in self.selectedItems()
                if isinstance(it, ConductorItem)]

    def select_object(self, obj_id: str) -> None:
        self.clearSelection()
        it = self._items.get(obj_id)
        if it is not None:
            it.setSelected(True)

    # ----- altas / bajas -------------------------------------------------
    def add_device(self, dev: PanelDevice) -> None:
        self.panel.add_device(dev)
        self._add(dev.id, DeviceItem(dev))
        self._update_rect()
        self.select_object(dev.id)
        self.changed.emit()

    def add_rail(self, rail: Rail) -> None:
        self.panel.add_rail(rail)
        self._add(rail.id, RailItem(rail))
        self.select_object(rail.id)
        self.changed.emit()

    def add_cable(self, cab: PanelCable) -> None:
        if cab not in self.panel.cables:
            self.panel.add_cable(cab)
        self._add(cab.id, CableItem(self.panel, cab))
        self._add_conductors(cab)
        self.apply_step()
        self._update_used()
        self._update_rect()
        self.select_object(cab.id)
        self.changed.emit()

    def delete_selected(self) -> int:
        objs = self.selected_objects()
        for obj in objs:
            if isinstance(obj, PanelDevice):
                self.panel.remove_device(obj.id)
            elif isinstance(obj, PanelWire):
                self.panel.remove_wire(obj.id)
            elif isinstance(obj, PanelCable):
                self.panel.remove_cable(obj.id)
            elif isinstance(obj, Rail):
                self.panel.remove_rail(obj.id)
            elif isinstance(obj, PanelJumper):
                self.panel.remove_jumper(obj.id)
        if objs:
            self.rebuild()
            self.changed.emit()
        return len(objs)

    def rotate_selected(self) -> None:
        devs = [o for o in self.selected_objects() if isinstance(o, PanelDevice)]
        rails = [o for o in self.selected_objects() if isinstance(o, Rail)]
        for d in devs:
            d.rotation = (d.rotation + 90) % 360
        for r in rails:
            r.vertical = not r.vertical
        if devs or rails:
            for it in self._items.values():
                if isinstance(it, (DeviceItem, RailItem)):
                    it.refresh()
            self.node_moved()

    def refresh_object(self, obj) -> None:
        """Repinta tras editar propiedades del objeto."""
        if isinstance(obj, PanelCable) and obj in self.panel.cables:
            self._add_conductors(obj)
        it = self._items.get(getattr(obj, "id", ""))
        if it is not None and hasattr(it, "refresh"):
            it.refresh()
        for other in self._items.values():
            if isinstance(other, (_RouteItem, JumperItem)):
                other.refresh()
        self.apply_step()
        self._update_used()
        self.update()

    # ----- aterrizar conductores con clic ---------------------------------
    def start_landing(self, cable: PanelCable, side: str,
                      first: int = 0) -> None:
        """Clic en bornes para aterrizar los conductores ``first``… del lado
        ``side`` en orden; Esc o clic derecho termina."""
        n = len(cable.conductor_colors)
        self._land_queue = [(cable, i, side) for i in range(first, n)]
        self._prompt_landing()

    def stop_landing(self) -> None:
        if self._land_queue:
            self._land_queue = []
            self.status.emit(_tr("Landing finished"))
            self.landing_changed.emit(False)

    def is_landing(self) -> bool:
        return bool(self._land_queue)

    def _prompt_landing(self) -> None:
        if not self._land_queue:
            self.landing_changed.emit(False)
            return
        c, i, side = self._land_queue[0]
        self.landing_changed.emit(True)
        self.status.emit(_tr("{0} end {1}: click the terminal for conductor "
                             "{2} ({3}) · Esc ends").format(
            c.ref, side, i + 1, c.conductor_colors[i]))

    def _land_next(self, pad: PadRef) -> None:
        c, i, side = self._land_queue.pop(0)
        key = f"{i}:{side}"
        c.ends[key] = PadRef(pad.device, pad.pin)
        c.auto_ends = [k for k in c.auto_ends if k != key]
        c.end_points.pop(key, None)
        self.refresh_object(c)
        self.changed.emit()
        self.selection_info.emit(c)
        self._prompt_landing()

    def reroute_selected(self) -> int:
        """Enrutado automático de los hilos y conductores seleccionados (o
        de todos los conductores de los cables seleccionados)."""
        n = 0
        conds = self.selected_conductors()
        for it in self.selectedItems():
            obj = getattr(it, "obj", None)
            if isinstance(obj, PanelWire):
                obj.points = self.panel.auto_route_wire(obj)
                n += 1
            elif isinstance(obj, PanelCable):
                obj.end_points.clear()
                self.panel.route_patch(obj)
                n += 1
        for c, i, side in conds:
            c.end_points.pop(f"{i}:{side}", None)
            n += 1
        if n:
            self._refresh_routes()
        return n

    def straighten_selected(self) -> int:
        """Quita los quiebres (tramo recto) de lo seleccionado."""
        n = 0
        for it in self.selectedItems():
            obj = getattr(it, "obj", None)
            if isinstance(obj, PanelWire):
                obj.points = []
                n += 1
            elif isinstance(obj, PanelCable):
                for i in range(len(obj.conductor_colors)):
                    for side in ("A", "B"):
                        if obj.end(i, side) is not None:
                            obj.end_points[f"{i}:{side}"] = []
                n += 1
        for c, i, side in self.selected_conductors():
            c.end_points[f"{i}:{side}"] = []
            n += 1
        if n:
            self._refresh_routes()
        return n

    def _refresh_routes(self) -> None:
        for it in self._items.values():
            if isinstance(it, _RouteItem):
                it._rebuild_handles()
                it.refresh()
        self.changed.emit()
        sel = self.selected_objects()
        self.selection_info.emit(sel[0] if len(sel) == 1 else None)

    # ----- herramienta Hilo ------------------------------------------------
    def set_tool(self, tool: str) -> None:
        self.stop_landing()
        self.cancel_drawing()
        self._jumper_start = None
        self.tool = tool
        for it in self._items.values():
            if isinstance(it, (DeviceItem, RailItem)):
                it.setFlag(QGraphicsItem.ItemIsMovable, tool == self.TOOL_SELECT)
        if tool == self.TOOL_WIRE:
            self.status.emit(_tr("Wire: click a terminal, click on the plate "
                                 "to add bends (Shift = free angle), click "
                                 "another terminal to finish · Backspace "
                                 "undoes a bend · Esc cancels"))
        elif tool == self.TOOL_JUMPER:
            self.status.emit(_tr("Jumper: click the first terminal and then "
                                 "the last one of the row; every terminal in "
                                 "between is bridged · Esc cancels"))

    def pad_at(self, pt: QPointF) -> PadRef | None:
        for it in self.items(QRectF(pt.x() - PAD_HIT, pt.y() - PAD_HIT,
                                    2 * PAD_HIT, 2 * PAD_HIT)):
            if isinstance(it, DeviceItem):
                pin = it.pin_at(pt)
                if pin:
                    return PadRef(it.obj.id, pin)
        return None

    def cancel_drawing(self) -> None:
        self._drawing = None
        self._jumper_start = None
        self._rubber.setPath(QPainterPath())

    def pads_between(self, a: PadRef, b: PadRef) -> list[PadRef]:
        """Bornes alineados entre ``a`` y ``b`` (uno por equipo, el más
        cercano a la línea), en orden: los que une un puente peine."""
        pa, pb = self.panel.pad_pos(a), self.panel.pad_pos(b)
        if pa is None or pb is None:
            return []
        dx, dy = pb[0] - pa[0], pb[1] - pa[1]
        L = math.hypot(dx, dy)
        if L < 1e-6:
            return [a]
        ux, uy = dx / L, dy / L
        best: dict = {}
        for d in self.panel.devices:
            for pin in d.pins:
                pos = d.pad_pos(pin)
                if pos is None:
                    continue
                vx, vy = pos[0] - pa[0], pos[1] - pa[1]
                t = vx * ux + vy * uy
                off = abs(vx * uy - vy * ux)
                if -0.5 <= t <= L + 0.5 and off <= 2.0:
                    cur = best.get(d.id)
                    if cur is None or off < cur[0]:
                        best[d.id] = (off, t, PadRef(d.id, pin))
        out = sorted(best.values(), key=lambda v: v[1])
        return [v[2] for v in out]

    def _finish_jumper(self, end: PadRef) -> None:
        start = self._jumper_start
        self.cancel_drawing()
        if start is None:
            return
        pads = self.pads_between(start, end)
        if len(pads) < 2:
            self.status.emit(_tr("A jumper needs at least two aligned "
                                 "terminals on different devices"))
            return
        j = PanelJumper(pads=pads, step=self.default_step)
        self.panel.add_jumper(j)
        self._add(j.id, JumperItem(self.panel, j))
        self.apply_step()
        self._update_used()
        self.select_object(j.id)
        self.changed.emit()
        self.status.emit(_tr("Jumper {0}: {1} → {2}").format(
            j.label(), self.panel.pad_label(pads[0]),
            self.panel.pad_label(pads[-1])))

    def _next_point(self, pt: QPointF, free: bool) -> tuple[float, float]:
        x, y = _snap(pt.x()), _snap(pt.y())
        if free or not self._drawing:
            return x, y
        lx, ly = self._drawing["points"][-1] if self._drawing["points"] else \
            self._drawing["start_pos"]
        # en ángulo recto: se queda con el eje de mayor desplazamiento
        if abs(x - lx) >= abs(y - ly):
            return x, ly
        return lx, y

    def _update_rubber(self, cursor: QPointF | None) -> None:
        if not self._drawing:
            return
        pts = [self._drawing["start_pos"]] + [tuple(p) for p in
                                              self._drawing["points"]]
        if cursor is not None:
            pts.append((cursor.x(), cursor.y()))
        path = QPainterPath(QPointF(*pts[0]))
        for x, y in pts[1:]:
            path.lineTo(QPointF(x, y))
        self._rubber.setPath(path)

    def mousePressEvent(self, e):
        # clic derecho mientras se dibuja = cancelar
        if e.button() == Qt.RightButton and (self._drawing is not None
                                             or self._jumper_start is not None):
            self.cancel_drawing()
            self.status.emit(_tr("Cancelled"))
            e.accept()
            return
        if self._land_queue and e.button() == Qt.RightButton:
            self.stop_landing()
            e.accept()
            return
        if self._land_queue and e.button() == Qt.LeftButton:
            pad = self.pad_at(e.scenePos())
            if pad is None:
                self.status.emit(_tr("Click on a terminal"))
                return
            self._land_next(pad)
            e.accept()
            return
        if self.tool == self.TOOL_JUMPER and e.button() == Qt.LeftButton:
            pad = self.pad_at(e.scenePos())
            if pad is None:
                self.status.emit(_tr("Click on a terminal"))
                return
            if self._jumper_start is None:
                self._jumper_start = pad
                pos = self.panel.pad_pos(pad)
                self._drawing = None
                path = QPainterPath(QPointF(*pos))
                self._rubber.setPath(path)
                return
            if pad.key() != self._jumper_start.key():
                self._finish_jumper(pad)
            return
        if self.tool != self.TOOL_WIRE or e.button() != Qt.LeftButton:
            super().mousePressEvent(e)
            return
        pt = e.scenePos()
        pad = self.pad_at(pt)
        free = bool(e.modifiers() & Qt.ShiftModifier)
        if self._drawing is None:
            if pad is None:
                self.status.emit(_tr("Start the wire on a terminal"))
                return
            self._drawing = {"start": pad, "points": [],
                             "start_pos": self.panel.pad_pos(pad)}
            self._update_rubber(pt)
            return
        if pad is not None:
            if pad.key() == self._drawing["start"].key():
                return
            self._finish_wire(pad)
            return
        self._drawing["points"].append(list(self._next_point(pt, free)))
        self._update_rubber(pt)

    def contextMenuEvent(self, e):
        if self._drawing is not None or self._jumper_start is not None:
            e.accept()
            return
        it = self.itemAt(e.scenePos(), QTransform())
        while it is not None and getattr(it, "obj", None) is None:
            it = it.parentItem()
        if it is not None and not it.isSelected():
            self.clearSelection()
            it.setSelected(True)
        self.context_requested.emit(e.screenPos())
        e.accept()

    def mouseMoveEvent(self, e):
        if self._jumper_start is not None:
            a = self.panel.pad_pos(self._jumper_start)
            if a is not None:
                path = QPainterPath(QPointF(*a))
                path.lineTo(e.scenePos())
                self._rubber.setPath(path)
        if self.tool == self.TOOL_WIRE and self._drawing is not None:
            free = bool(e.modifiers() & Qt.ShiftModifier)
            x, y = self._next_point(e.scenePos(), free)
            pad = self.pad_at(e.scenePos())
            if pad is not None:
                pos = self.panel.pad_pos(pad)
                x, y = pos if pos else (x, y)
            self._update_rubber(QPointF(x, y))
        super().mouseMoveEvent(e)

    def _finish_wire(self, end: PadRef) -> None:
        d = self._drawing
        self.cancel_drawing()
        if d is None:
            return
        w = PanelWire(a=d["start"], b=end, points=d["points"],
                      color=self.wire_defaults.get("color", "BK"),
                      gauge=self.wire_defaults.get("gauge", "14"),
                      terminal_a=self.wire_defaults.get("terminal", ""),
                      terminal_b=self.wire_defaults.get("terminal", ""),
                      step=self.default_step)
        if not w.points and self.auto_route:
            w.points = self.panel.auto_route_wire(w)
        self.panel.add_wire(w)
        self._add(w.id, WireItem(self.panel, w))
        self.apply_step()
        self._update_used()
        self._update_rect()
        self.changed.emit()
        self.status.emit(_tr("Wire {0} → {1}: {2}").format(
            self.panel.pad_label(w.a), self.panel.pad_label(w.b),
            D.fmt_length(self.panel.wire_length(w))))

    def mouseDoubleClickEvent(self, e):
        # con la herramienta Hilo el doble clic no debe editar otros hilos
        # (agregar/quitar quiebres): se trata como un clic más
        if self.tool in (self.TOOL_WIRE, self.TOOL_JUMPER):
            self.mousePressEvent(e)
            return
        # doble clic en una salida usada del gabinete: jalar su cable
        pos = e.scenePos()
        on_item = any(it.flags() & it.GraphicsItemFlag.ItemIsSelectable
                      for it in self.items(pos))
        if not on_item:
            for it in self.items():
                if (isinstance(it, ExitItem) and it.exit.get("used")
                        and it.hit(pos)):
                    self.exit_activated.emit(it.exit.get("port", ""))
                    e.accept()
                    return
        super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e):
        if self._land_queue and e.key() == Qt.Key_Escape:
            self.stop_landing()
            e.accept()
            return
        if self._jumper_start is not None and e.key() == Qt.Key_Escape:
            self.cancel_drawing()
            e.accept()
            return
        if self.tool == self.TOOL_WIRE and self._drawing is not None:
            if e.key() == Qt.Key_Escape:
                self.cancel_drawing()
                e.accept()
                return
            if e.key() == Qt.Key_Backspace:
                if self._drawing["points"]:
                    self._drawing["points"].pop()
                    self._update_rubber(None)
                else:
                    self.cancel_drawing()
                e.accept()
                return
        super().keyPressEvent(e)


# ===================================================================
#  Vista
# ===================================================================
class InstallView(QGraphicsView):
    """Vista con zoom (rueda), paneo (botón central o Espacio+arrastre) y
    soltar componentes de la librería."""

    part_dropped = Signal(str, QPointF)

    def __init__(self, scene: InstallScene):
        super().__init__(scene)
        self.setRenderHints(QPainter.Antialiasing
                            | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setBackgroundBrush(QColor("#3c4046"))
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self._pan = None
        self._space = False
        self._fitted = False

    def fit(self) -> None:
        sc = self.scene()
        if isinstance(sc, InstallScene):
            self.fitInView(D.panel_bounds(sc.panel), Qt.KeepAspectRatio)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._fitted:
            self._fitted = True
            self.fit()

    def wheelEvent(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.setCursor(Qt.OpenHandCursor)
            e.accept()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
            if self._pan is None:
                self.unsetCursor()
            e.accept()
            return
        super().keyReleaseEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton or (
                self._space and e.button() == Qt.LeftButton):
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
        if self._pan is not None and e.button() in (Qt.MiddleButton,
                                                    Qt.LeftButton):
            self._pan = None
            if self._space:
                self.setCursor(Qt.OpenHandCursor)
            else:
                self.unsetCursor()
            e.accept()
            return
        super().mouseReleaseEvent(e)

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
            self.part_dropped.emit(spec, self.mapToScene(e.position().toPoint()))
            e.acceptProposedAction()
        else:
            super().dropEvent(e)
