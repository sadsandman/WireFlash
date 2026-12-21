"""Dibujo del modo Instalación (compartido entre el lienzo y la exportación).

Todas las funciones pintan en coordenadas de **milímetros** de la plancha
(el llamador escala el QPainter). El estilo sigue al de un manual de
fabricación: plancha de color, rieles DIN con ranuras, bornes con tornillo,
hilos gruesos con contorno, terminal en cada punta, etiquetas de longitud
("20 cm") y, por paso, lo ya hecho atenuado y lo nuevo a todo color.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from ..model.install import (BRAID_MM, FOIL_MM, Panel, PanelCable,
                             PanelDevice, Rail, wire_color_hex)
from .deviceart import paint_device_art
from .wirecolor import stripe_pen
import os

from ..model import install as _install
from ..model.cablesize import UNKNOWN_OD, cable_od, core_od, wire_od
from ..model.library import project_dir, resolve_instance_image

# opacidad de lo hecho en pasos anteriores
FADE_OPACITY = 0.30
# radio (mm) de las curvas de los quiebres de un hilo
CORNER_R = 6.0
PAD_R = 2.6            # radio del tornillo de un borne

STATE_FULL = "full"        # vista general: todo a color
STATE_CURRENT = "current"  # paso actual: a color + etiquetas
STATE_FADED = "faded"      # pasos anteriores: atenuado
STATE_HIDDEN = "hidden"    # pasos posteriores: no se dibuja

_PIX_CACHE: dict[str, QPixmap | None] = {}


def label_size(panel: Panel) -> float:
    """Alto de letra (mm) de las etiquetas, proporcional a la plancha para
    que se lean igual en pantalla y en una hoja impresa."""
    return min(9.0, max(4.0, max(panel.width, panel.height) / 75.0))


def wire_width(gauge: str) -> float:
    return wire_od(gauge)


def step_state(step_index: int, current: int | None) -> str:
    """Estado de un hilo/cable según su paso (``-1`` = sin paso) y el paso
    mostrado (``None`` = vista general)."""
    if current is None:
        return STATE_FULL
    if step_index < 0:
        return STATE_HIDDEN
    if step_index < current:
        return STATE_FADED
    if step_index == current:
        return STATE_CURRENT
    return STATE_HIDDEN


def fmt_length(mm: float) -> str:
    if mm <= 0:
        return "—"
    cm = mm / 10.0
    return f"{cm:.0f} cm" if abs(cm - round(cm)) < 0.05 else f"{cm:.1f} cm"


def device_pixmap(dev: PanelDevice) -> QPixmap | None:
    path = resolve_instance_image(dev.library, dev.footprint.image or "")
    if not path:
        return None
    if path not in _PIX_CACHE:
        pm = QPixmap(path)
        _PIX_CACHE[path] = None if pm.isNull() else pm
    return _PIX_CACHE[path]


def panel_background(panel: Panel) -> QPixmap | None:
    """Imagen de fondo de la plancha: ruta absoluta o relativa a la carpeta
    del proyecto (portátil si la imagen vive dentro del proyecto)."""
    img = (panel.image or "").strip()
    if not img:
        return None
    path = img if os.path.isabs(img) else os.path.join(project_dir(), img)
    if not os.path.exists(path):
        return None
    if path not in _PIX_CACHE:
        pm = QPixmap(path)
        _PIX_CACHE[path] = None if pm.isNull() else pm
    return _PIX_CACHE[path]


def clear_pixmap_cache() -> None:
    _PIX_CACHE.clear()


def _darker(c: QColor, f: int = 160) -> QColor:
    return QColor(c).darker(f)


# ===================================================================
#  Plancha y rieles
# ===================================================================
def paint_enclosure(p: QPainter, panel: Panel) -> None:
    """Interior del gabinete a escala detrás de la plancha: el fondo y la
    pared, donde van los prensaestopas y conectores de panel."""
    from ..model.install import enclosure_frame
    x0, y0, x1, y1 = enclosure_frame(panel)
    p.save()
    p.setPen(QPen(QColor("#8f8e8f"), 3.0))
    p.setBrush(QColor("#dcdcdc"))
    p.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
    p.restore()


def paint_plate(p: QPainter, panel: Panel, pixmap: QPixmap | None = None) -> None:
    rect = QRectF(0, 0, panel.width, panel.height)
    base = QColor(panel.color or "#b5651d")
    p.save()
    p.setPen(QPen(_darker(base, 130), 1.2))
    p.setBrush(base)
    p.drawRoundedRect(rect, 8, 8)
    if pixmap is not None:
        p.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
    # agujeros de fijación en las esquinas
    p.setPen(QPen(_darker(base, 140), 0.8))
    p.setBrush(QColor("#ffffff"))
    m = 16.0
    for x, y in ((m, m), (panel.width - m, m), (m, panel.height - m),
                 (panel.width - m, panel.height - m)):
        p.drawEllipse(QPointF(x, y), 5.0, 5.0)
    p.restore()


def paint_rail(p: QPainter, rail: Rail, selected: bool = False) -> None:
    x, y, w, h = rail.rect()
    rect = QRectF(x, y, w, h)
    p.save()
    if rail.kind == "duct":
        p.setPen(QPen(QColor("#616161"), 0.8))
        p.setBrush(QColor("#9e9e9e"))
        p.drawRect(rect)
        # peine de la canaleta
        p.setPen(QPen(QColor("#757575"), 0.6))
        step = 8.0
        if rail.vertical:
            yy = y + step
            while yy < y + h:
                p.drawLine(QPointF(x, yy), QPointF(x + 6, yy))
                p.drawLine(QPointF(x + w - 6, yy), QPointF(x + w, yy))
                yy += step
        else:
            xx = x + step
            while xx < x + w:
                p.drawLine(QPointF(xx, y), QPointF(xx, y + 6))
                p.drawLine(QPointF(xx, y + h - 6), QPointF(xx, y + h))
                xx += step
    else:
        p.setPen(QPen(QColor("#9e9670"), 0.8))
        p.setBrush(QColor("#d7cfa0"))
        p.drawRect(rect)
        # ranuras alargadas cada 25 mm
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#b9b085"))
        if rail.vertical:
            yy = y + 8
            while yy + 15 < y + h:
                p.drawRoundedRect(QRectF(x + w / 2 - 3.2, yy, 6.4, 15), 3, 3)
                yy += 25
        else:
            xx = x + 8
            while xx + 15 < x + w:
                p.drawRoundedRect(QRectF(xx, y + h / 2 - 3.2, 15, 6.4), 3, 3)
                xx += 25
    if selected:
        _paint_selection(p, rect)
    p.restore()


def paint_rail_dimension(p: QPainter, panel: Panel, rail: Rail,
                         size_mm: float = 4.0) -> None:
    """Cota de montaje del riel: línea con flechas desde el borde de
    referencia de la plancha hasta el eje del riel, con el valor en mm."""
    if not rail.show_dim:
        return
    value = rail.height(panel)
    axis = rail.axis()
    p.save()
    pen = QPen(QColor("#111111"), 0.6)
    p.setPen(pen)
    if rail.vertical:
        edge = panel.width if rail.dim_ref == "bottom" else 0.0
        y = max(8.0, rail.y - 10.0)
        a, b = QPointF(edge, y), QPointF(axis, y)
        # líneas de referencia
        p.drawLine(QPointF(axis, y - 4), QPointF(axis, rail.y))
    else:
        edge = panel.height if rail.dim_ref == "bottom" else 0.0
        x = max(8.0, rail.x - 10.0)
        a, b = QPointF(x, edge), QPointF(x, axis)
        p.drawLine(QPointF(x - 4, axis), QPointF(rail.x, axis))
    p.drawLine(a, b)
    _arrow(p, b, a)
    _arrow(p, a, b)
    mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
    text = f"{value:g} mm"
    if rail.vertical:
        paint_length_label(p, mid, text, size_mm)
    else:
        p.translate(mid)
        p.rotate(-90)
        paint_length_label(p, QPointF(0, 0), text, size_mm)
    p.restore()


def _arrow(p: QPainter, tip: QPointF, tail: QPointF, size: float = 3.0) -> None:
    ang = math.atan2(tip.y() - tail.y(), tip.x() - tail.x())
    left = QPointF(tip.x() - size * math.cos(ang - 0.4),
                   tip.y() - size * math.sin(ang - 0.4))
    right = QPointF(tip.x() - size * math.cos(ang + 0.4),
                    tip.y() - size * math.sin(ang + 0.4))
    path = QPainterPath(tip)
    path.lineTo(left)
    path.lineTo(right)
    path.closeSubpath()
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#111111"))
    p.drawPath(path)
    p.restore()


def _paint_selection(p: QPainter, rect: QRectF) -> None:
    pen = QPen(QColor("#00b0ff"), 1.0, Qt.DashLine)
    p.setPen(pen)
    p.setBrush(QColor(0, 176, 255, 30))
    p.drawRect(rect.adjusted(-1.5, -1.5, 1.5, 1.5))


# ===================================================================
#  Equipos
# ===================================================================
def _rotate_into(p: QPainter, dev: PanelDevice, w: float, h: float) -> None:
    """Transforma el painter para dibujar la huella SIN rotar (0..w, 0..h)
    dentro de la caja rotada del equipo (misma convención que
    ``PanelDevice.pad_local``)."""
    r = dev.rotation % 360
    if r == 90:
        p.translate(h, 0)
        p.rotate(90)
    elif r == 180:
        p.translate(w, h)
        p.rotate(180)
    elif r == 270:
        p.translate(0, w)
        p.rotate(-90)


def connector_metrics(dev_pn: str, cab_pn: str = "") -> tuple[float, float]:
    """Ver ``model.install.connector_metrics``: las del dibujo de lado, que
    está en mm."""
    from ..model.system import is_placeholder
    from .connside import DEVICE, mated_reach
    from .systemmode import conn_len, spec_for
    ld, lc = conn_len(dev_pn, DEVICE), conn_len(cab_pn)
    unknown = not dev_pn or is_placeholder(dev_pn) or is_placeholder(cab_pn)
    return ld, mated_reach(spec_for(dev_pn), dev_pn, spec_for(cab_pn),
                           cab_pn, ld, lc, unknown)


_install.connector_metrics = connector_metrics


def face_mates(panel: Panel, dev: PanelDevice) -> dict:
    """Conector de cable enchufado en cada conector del equipo de campo."""
    if not dev.face:
        return {}
    return {pl.get("socket"): c.crimped[side] for c in panel.cables
            for side, pl in c.plugs.items()
            if pl.get("device") == dev.id and side in c.crimped}


def _on_face(panel: Panel, c: PanelCable, side: str) -> dict | None:
    """Conector del equipo de campo donde está enchufado ese extremo."""
    pl = c.plugs.get(side) or {}
    dev = panel.device(pl.get("device", ""))
    return dev.face.get(pl.get("socket")) if dev is not None else None


def _paint_field_device(p: QPainter, dev: PanelDevice, mates: dict,
                        selected: bool, labels: bool, ref_mm: float) -> None:
    """Equipo de campo como en el modo Sistema: cuerpo oscuro y sus
    conectores saliendo de él, con el del cable si está enchufado."""
    from ..model.system import is_placeholder
    from .connside import DEVICE, draw_mated
    from .systemmode import conn_len, spec_for
    w, h = dev.size()
    p.save()
    p.translate(dev.x, dev.y)
    body = QRectF(0, 0, w, h)
    m = min(4.0, w / 12, h / 12)
    fw, fh = dev.footprint.width, dev.footprint.height
    p.save()
    _rotate_into(p, dev, fw, fh)
    art = paint_device_art(p, dev.part_number, QRectF(0, 0, fw, fh))
    p.restore()
    if not art:
        rad = min(6.0, w / 6, h / 6)
        p.setPen(QPen(QColor("#111111"), 0.8))
        p.setBrush(QColor("#3a3a3a"))
        p.drawRoundedRect(body, rad, rad)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#474747"))
        p.drawRoundedRect(body.adjusted(m, m, -m, -m), rad * 0.6, rad * 0.6)
    for name, f in dev.face.items():
        loc = dev.socket_local(name)
        if loc is None:
            continue
        pn, cab = f.get("pn", ""), mates.get(name)
        draw_mated(p, QPointF(*loc), dev.face_out(name), spec_for(pn), pn,
                   spec_for(cab or ""), cab or "", conn_len(pn, DEVICE),
                   conn_len(cab or ""), not pn,
                   not cab or is_placeholder(cab), used=cab is not None)
    if labels and art:
        # afuera, para no tapar la imagen: del lado sin conectores
        outs = {dev.face_out(n) for n in dev.face}
        top = (0.0, -1.0) not in outs
        _small_text(p, QPointF(w / 2, -1.5 if top else h + 1.5), dev.ref,
                    ref_mm, QColor("#263238"), Qt.AlignHCenter
                    | (Qt.AlignBottom if top else Qt.AlignTop), bold=True,
                    halo=True)
    elif labels:
        ink = QColor("#eeeeee")
        size = min(max(ref_mm, 5.0), h * 0.22, w * 0.2)
        title = dev.description or dev.ref
        rows = [(title, size, True)]
        if dev.description and dev.description != dev.ref:
            rows.append((dev.ref, size * 0.75, False))
        y = h / 2 - (size * 0.7 if len(rows) > 1 else 0.0)
        for text, sz, bold in rows:
            f = QFont()
            f.setBold(bold)
            f.setPointSizeF(sz)
            tw = QFontMetricsF(f).horizontalAdvance(text)
            sz = max(1.2, min(sz, sz * (w - 2 * m - 2) / max(tw, 0.1)))
            _small_text(p, QPointF(w / 2, y), text, sz, ink,
                        Qt.AlignCenter, bold=bold)
            y += size * 1.5
    if selected:
        _paint_selection(p, body)
    p.restore()


def paint_device(p: QPainter, dev: PanelDevice, *, selected: bool = False,
                 hover_pin: str = "", used_pins: set | None = None,
                 labels: bool = True, ref_mm: float = 4.2,
                 mates: dict | None = None) -> None:
    """Dibuja un equipo en coordenadas de la plancha."""
    if dev.face:
        _paint_field_device(p, dev, mates or {}, selected, labels, ref_mm)
        return
    fp = dev.footprint.resolved(dev.pins)
    w, h = fp.width, fp.height
    face = _connector_face(dev)
    if face is not None and list(fp.sockets) == ["J1"] \
            and set(fp.sockets["J1"]) == set(dev.pins):
        up = used_pins or set()
        _paint_face_device(p, dev, face, w, h, selected, labels, ref_mm,
                           bool(set(dev.pins) & up), up, hover_pin)
        return
    pm = device_pixmap(dev)
    p.save()
    p.translate(dev.x, dev.y)
    p.save()
    _rotate_into(p, dev, w, h)
    body = QRectF(0, 0, w, h)
    if pm is not None:
        p.drawPixmap(body, pm, QRectF(pm.rect()))
    else:
        base = QColor(dev.color or "#cfd8dc")
        if base.lightnessF() < 0.45:
            base = base.lighter(170)
        p.setPen(QPen(_darker(base, 150), 0.8))
        p.setBrush(QColor("#f5f5f5"))
        p.drawRoundedRect(body, 2.5, 2.5)
        # franja central con el color del componente (como el frente de un
        # equipo de riel); si hay tomas, la franja no pasa por debajo de
        # ellas (queda en el tramo libre más alto)
        y0, y1 = h * 0.30, h * 0.70
        ys = [fp.pads[q][1] for pins in fp.sockets.values() for q in pins
              if q in fp.pads]
        if ys:
            s0 = min(ys) - SOCKET_H / 2 - 3.0
            s1 = max(ys) + SOCKET_H / 2 + 3.0
            if s0 < y1 and s1 > y0:
                if s0 - y0 >= y1 - s1:
                    y1 = s0
                else:
                    y0 = s1
        band = QRectF(1.5, y0, w - 3, max(0.0, y1 - y0))
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        p.drawRoundedRect(band, 1.5, 1.5)
    p.restore()

    # tomas de latiguillo (RJ45…): se dibuja la boca, no cada pin
    used_pins = used_pins or set()
    in_socket = set()
    locs = {name: dev.socket_local(name) for name in dev.footprint.sockets}
    pts = [q for q in locs.values() if q is not None]
    # tomas apiladas (switch): el nombre al costado, si no lo tapa la de
    # abajo
    stacked = any(abs(a[0] - b[0]) < SOCKET_W and
                  0 < abs(a[1] - b[1]) < SOCKET_H + 5.0
                  for i, a in enumerate(pts) for b in pts[i + 1:])
    bw0 = dev.size()[0]
    for name, spins in dev.footprint.sockets.items():
        in_socket.update(spins)
        loc = locs[name]
        if loc is None:
            continue
        used = any(x in used_pins for x in spins)
        side = 0
        if stacked:
            side = 1 if loc[0] <= bw0 / 2 else -1
        paint_socket(p, QPointF(*loc), name, used, labels, side=side)
    # bornes (en coordenadas ya rotadas)
    for pin in dev.pins:
        if pin in in_socket:
            continue
        loc = dev.pad_local(pin)
        if loc is None:
            continue
        c = QPointF(*loc)
        used = pin in used_pins
        p.setPen(QPen(QColor("#616161"), 0.5))
        if pin == hover_pin:
            p.setBrush(QColor("#ffca28"))
        else:
            p.setBrush(QColor("#9ccc65") if used else QColor("#bdbdbd"))
        p.drawEllipse(c, PAD_R, PAD_R)
        # ranura en cruz del tornillo
        p.setPen(QPen(QColor("#eeeeee"), 0.7))
        p.drawLine(QPointF(c.x() - 1.4, c.y()), QPointF(c.x() + 1.4, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 1.4), QPointF(c.x(), c.y() + 1.4))
        if labels:
            # el número del borne siempre visible (los usados, más tenue)
            _small_text(p, c + QPointF(0, -PAD_R - 0.6), str(pin), 2.4,
                        QColor("#78909c") if used else QColor("#37474f"),
                        Qt.AlignHCenter | Qt.AlignBottom)

    bw, bh = dev.size()
    if labels:
        _paint_ref(p, dev.ref, bw, bh, ref_mm)
    if selected:
        _paint_selection(p, QRectF(0, 0, bw, bh))
    p.restore()


SOCKET_W, SOCKET_H = 11.5, 9.5     # boca RJ45 vista de frente (mm)


def _connector_face(dev: PanelDevice):
    """Cara del conector de librería de un equipo que es un conector puesto
    en la plancha (receptáculo de un equipo de adentro); None si es una
    toma de latiguillo (RJ45) o no es un conector."""
    from ..model.library import find_connector_part
    from .connface import face_of
    part = find_connector_part(dev.part_number)
    if part is None:
        return None
    txt = " ".join(str(getattr(part, k, "") or "") for k in (
        "part_number", "interface", "category")).upper()
    if "RJ45" in txt or "8P8C" in txt:
        return None
    return face_of(part)


def _paint_face_device(p: QPainter, dev: PanelDevice, face, w: float,
                       h: float, selected: bool, labels: bool,
                       ref_mm: float, used: bool, used_pins: set,
                       hover: str) -> None:
    """Conector puesto en la plancha: solo su cara, del tamaño de su cuerpo
    visto de frente, con la referencia arriba."""
    from .connface import FIT_R, draw_face, face_rect, fit_in_box
    p.save()
    p.translate(dev.x, dev.y)
    p.save()
    _rotate_into(p, dev, w, h)
    k, ox, oy = fit_in_box(face, w, h)
    p.save()
    p.translate(ox, oy)
    p.scale(k, k)
    draw_face(p, QPointF(0, 0), FIT_R, face)
    if used:
        rect = face_rect(face, FIT_R)
        p.setPen(QPen(QColor("#2e7d32"), 1.6 / k))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect.adjusted(-0.6, -0.6, 0.6, 0.6), 1.0, 1.0)
    p.restore()
    # pines con un conductor aterrizado o bajo el cursor
    fp = dev.footprint.resolved(dev.pins)
    for pin in dev.pins:
        q = fp.pads.get(str(pin))
        mark = ("#ffca28" if pin == hover else
                "#66bb6a" if pin in used_pins else None)
        if q is None or mark is None:
            continue
        p.setPen(QPen(QColor(mark), 0.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(*q), 1.3, 1.3)
    p.restore()
    bw, bh = dev.size()
    if labels:
        _small_text(p, QPointF(bw / 2, -0.8), dev.ref, min(ref_mm, 3.2),
                    QColor("#263238"), Qt.AlignHCenter | Qt.AlignBottom,
                    bold=True, halo=True)
    if selected:
        _paint_selection(p, QRectF(0, 0, bw, bh))
    p.restore()


def paint_socket(p: QPainter, c: QPointF, name: str, used: bool,
                 labels: bool = True, side: int = 0) -> None:
    """Boca RJ45 de frente: carcasa con la ranura de la traba, contactos
    dorados y los dos LED; verde si tiene latiguillo. ``side``: el nombre
    debajo (0), a la derecha (1) o a la izquierda (-1)."""
    r = QRectF(c.x() - SOCKET_W / 2, c.y() - SOCKET_H / 2, SOCKET_W,
               SOCKET_H)
    p.save()
    p.setPen(QPen(QColor("#9e9e9e"), 0.4))
    p.setBrush(QColor("#c9ccce"))                 # blindaje metálico
    p.drawRoundedRect(r, 0.8, 0.8)
    inner = r.adjusted(1.2, 1.2, -1.2, -1.2)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#1d1f21"))
    p.drawRect(inner)
    p.setBrush(QColor("#1d1f21"))                 # ranura de la traba
    p.drawRect(QRectF(c.x() - 2.0, inner.bottom() - 0.2, 4.0, 1.4))
    p.setBrush(QColor("#d9ad3c"))                 # contactos
    for i in range(8):
        x = inner.left() + 1.0 + i * (inner.width() - 2.0) / 7
        p.drawRect(QRectF(x - 0.25, inner.top() + 0.6, 0.5, 2.2))
    for k, col in enumerate(("#7cb342", "#ffb300")):   # LED
        p.setBrush(QColor(col if used else "#5f6368"))
        p.drawRect(QRectF(r.left() + 0.4 + k * (SOCKET_W - 2.4), r.top()
                          - 1.4, 1.6, 1.0))
    if labels:
        ink = QColor("#2e7d32") if used else QColor("#37474f")
        if side > 0:
            _small_text(p, QPointF(r.right() + 0.8, c.y()), name, 2.4, ink,
                        Qt.AlignLeft | Qt.AlignVCenter)
        elif side < 0:
            _small_text(p, QPointF(r.left() - 0.8, c.y()), name, 2.4, ink,
                        Qt.AlignRight | Qt.AlignVCenter)
        else:
            _small_text(p, QPointF(c.x(), r.bottom() + 0.4), name, 2.4,
                        ink, Qt.AlignHCenter | Qt.AlignTop)
    p.restore()


def _untwist_index(pts) -> int:
    """Índice donde termina la hélice y el hilo empieza a abrirse."""
    return int(round(Panel.TWIST_HELIX * (len(pts) - 1)))


def _depth_color(col: QColor, dep: float) -> QColor:
    """Color del hilo según cuán adelante pasa (−1 atrás … 1 adelante)."""
    f = 0.62 + 0.38 * max(0.0, (dep + 1) / 2) ** 0.5
    h, sat, v, al = col.getHsvF()
    return QColor.fromHsvF(max(0.0, h), sat, max(0.0, min(1.0, v * f)), al)


def _run_gradient(pts, color_at) -> QLinearGradient:
    """Degradado a lo largo de un tramo: el color sigue la profundidad de
    cada punto, así los cruces no dejan corte."""
    (x0, y0), (x1, y1) = pts[0][:2], pts[-1][:2]
    g = QLinearGradient(x0, y0, x1, y1)
    vx, vy = x1 - x0, y1 - y0
    n2 = vx * vx + vy * vy or 1.0
    last = -1.0
    for q in pts[:: max(1, len(pts) // 8)] + [pts[-1]]:
        t = ((q[0] - x0) * vx + (q[1] - y0) * vy) / n2
        t = max(0.0, min(1.0, t))
        if t > last:
            g.setColorAt(t, color_at(q[2]))
            last = t
    return g


def _paint_twisted(p: QPainter, groups, colors, w: float) -> None:
    """Pares trenzados a la salida de la chaqueta, como un cordón: cada hilo
    se corta en tramos según pase por detrás o por delante (las puntas
    redondas son la vuelta del hilo en el borde del cordón); primero los de
    atrás y encima los de adelante. El color sigue la profundidad con un
    degradado continuo y el brillo crece y se apaga a lo largo del tramo,
    así el giro se ve fluido."""
    tw = w
    for strands in groups:
        runs = []                           # (adelante, puntos, código)
        for i, pts in strands:
            # solo la hélice: desde donde se separan, el hilo lo sigue el
            # abanico (sin unión visible)
            pts = pts[:_untwist_index(pts) + 1]
            cur = [pts[0]]
            for q in pts[1:]:
                if (q[2] >= 0) != (cur[-1][2] >= 0) and len(cur) > 1:
                    runs.append((cur[-1][2] >= 0, cur + [q], colors[i]))
                    cur = [q]
                else:
                    cur.append(q)
            if len(cur) > 1:
                runs.append((cur[-1][2] >= 0, cur, colors[i]))
        for front in (False, True):
            for f, pts, code in runs:
                if f != front:
                    continue
                col = QColor(wire_color_hex(code))
                path = QPainterPath(QPointF(pts[0][0], pts[0][1]))
                for q in pts[1:]:
                    path.lineTo(QPointF(q[0], q[1]))
                edge = QColor(col).darker(190 if col.lightnessF() > 0.6
                                          else 150)
                side_c = col.darker(124)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(_run_gradient(pts, lambda d: _depth_color(
                    edge, d)), tw + 0.4, Qt.SolidLine, Qt.RoundCap,
                    Qt.RoundJoin))
                p.drawPath(path)
                for k in range(_TUBE_STEPS):
                    f = k / (_TUBE_STEPS - 1)
                    ck = _mix(side_c, col, f)
                    p.setPen(QPen(_run_gradient(
                        pts, lambda d, ck=ck: _depth_color(ck, d)),
                        tw * (1.0 - 0.62 * f), Qt.SolidLine, Qt.RoundCap,
                        Qt.RoundJoin))
                    p.drawPath(path)
                sp = stripe_pen(code, tw)
                if sp is not None:
                    sp.setCapStyle(Qt.FlatCap)
                    p.setPen(sp)
                    p.drawPath(path)
                if front:
                    # brillo del aislante: nace y se apaga con la curva
                    hl = _run_gradient(pts, lambda d: QColor(
                        255, 255, 255, int(110 * max(0.0, d) ** 1.5)))
                    p.setPen(QPen(hl, tw * 0.22, Qt.SolidLine, Qt.RoundCap,
                                  Qt.RoundJoin))
                    p.drawPath(path)


def _cyl_gradient(hw: float, dark: str, mid: str, light: str
                  ) -> QLinearGradient:
    """Sombreado de cilindro a lo ancho (eje y): bordes oscuros y brillo
    corrido hacia arriba, como el resto de los dibujos."""
    g = QLinearGradient(0, -hw, 0, hw)
    g.setColorAt(0.0, QColor(dark))
    g.setColorAt(0.28, QColor(light))
    g.setColorAt(0.55, QColor(mid))
    g.setColorAt(1.0, QColor(dark))
    return g


def _paint_braid_weave(p: QPainter, L: float, hw: float,
                       flare: float = 1.0) -> None:
    """Tejido de la malla sobre el cilindro: las rendijas entre cintas de
    hélices opuestas forman una red de rombos (más juntos hacia los bordes
    por la curvatura) y en cada rombo se ven los hilos de la cinta que pasa
    por encima, alternando en tejido 2×2. Solo la mitad de adelante."""
    N = 16                                # cintas por sentido
    w = 1.0 / hw                          # giro por mm: ~45° en el centro
    band = 2 * math.pi / N

    def radius(x):
        u = max(0.0, (x / L - 0.6) / 0.4) if L > 0 else 0.0
        return hw * (1 + (flare - 1) * u * u)

    def front(x, ph):
        ph = (ph + math.pi) % (2 * math.pi) - math.pi
        return (None if abs(ph) > math.pi / 2
                else QPointF(x, radius(x) * math.sin(ph)))

    # hilos de la cinta de encima en cada rombo (centro: cruce de los ejes
    # de las dos cintas)
    kmax = int(L * w / band) + N + 2
    for k in range(N):
        for m in range(-2, kmax):
            j = k + m
            x = m * band / (2 * w) + band / (2 * w)
            if not (0.0 <= x <= L):
                continue
            ph = (k + j + 1) * band / 2
            if front(x, ph) is None:
                continue
            dA = (((k + j) // 2) % 2 == 0)        # cinta A encima, si no B
            d = 1 if dA else -1
            ph0 = (ph + math.pi) % (2 * math.pi) - math.pi
            lit = max(0.0, math.cos(ph0 + 0.55))
            h = band / (2 * w)                    # medio rombo a lo largo
            for off in (-0.3, 0.0, 0.3):          # tres hilos de la cinta
                ln = 0.62 * (1 - abs(off) * 1.5)
                pts = []
                for s_ in (-ln, ln):
                    q = front(x + s_ * h, ph + off * band + d * w * s_ * h)
                    if q is not None:
                        pts.append(q)
                if len(pts) == 2:
                    p.setPen(QPen(QColor.fromHsvF(0.57, 0.04,
                                                  0.58 + 0.42 * lit),
                                  0.14, Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(pts[0], pts[1])
    # rendijas entre cintas: red de hélices oscuras
    p.setPen(QPen(QColor(36, 40, 45, 120), 0.06))
    steps = 40
    for d in (1, -1):
        for k in range(N):
            prev = None
            for st in range(steps + 1):
                x = L * st / steps
                q = front(x, d * w * x + k * band)
                if q is not None and prev is not None \
                        and abs(q.y() - prev.y()) < hw:
                    p.drawLine(prev, q)
                prev = q


def paint_shield_cut(p: QPainter, end, prev, kind: str,
                     od: float = UNKNOWN_OD) -> None:
    """Pantalla que asoma en el corte de la chaqueta: malla tejida de cobre
    estañado (rombos de hilos que pasan por encima y por debajo, más juntos
    hacia los bordes por la curvatura) con las puntas del corte sueltas, y/o
    la lámina de aluminio que asoma después."""
    vx, vy = end[0] - prev[0], end[1] - prev[1]
    n = math.hypot(vx, vy) or 1.0
    p.save()
    p.translate(QPointF(*end))
    p.rotate(math.degrees(math.atan2(vy / n, vx / n)))
    hw = od * 0.47
    braid = "braid" in kind
    foil = "foil" in kind
    L = BRAID_MM if braid else 0.0
    flare = 1.10                # la malla se abre un poco en el corte
    if foil:
        # lámina: banda lisa de aluminio, un poco más angosta, con el borde
        # del solape en espiral
        fl = FOIL_MM if braid else 3.0
        fr = QRectF(L - 0.2, -hw * 0.9, fl + 0.2, 2 * hw * 0.9)
        p.setPen(QPen(QColor("#8d9399"), 0.18))
        p.setBrush(_cyl_gradient(hw * 0.9, "#9aa1a7", "#d7dcdf", "#f7f9fa"))
        p.drawRoundedRect(fr, 0.25, 0.25)
        p.setPen(QPen(QColor(255, 255, 255, 170), 0.15))
        p.drawLine(QPointF(fr.left() + 0.3, hw * 0.85),
                   QPointF(fr.right() - 0.2, -hw * 0.85))
    if braid:
        body = QPainterPath(QPointF(0, -hw))
        body.cubicTo(QPointF(L * 0.6, -hw), QPointF(L * 0.8, -hw * flare),
                     QPointF(L, -hw * flare))
        body.lineTo(QPointF(L, hw * flare))
        body.cubicTo(QPointF(L * 0.8, hw * flare), QPointF(L * 0.6, hw),
                     QPointF(0, hw))
        body.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(_cyl_gradient(hw, "#5d646b", "#a7aeb4", "#e4e8eb"))
        p.drawPath(body)
        p.save()
        p.setClipPath(body)
        _paint_braid_weave(p, L, hw, flare)
        p.restore()
        # puntas de los hilos cortados en el borde de la malla
        for j in range(23):
            f = -math.pi / 2 + math.pi * (j + 0.5) / 23
            y = hw * flare * 0.97 * math.sin(f)
            dx = 0.10 + 0.16 * ((j * 7) % 5) / 4
            c = 0.45 + 0.45 * max(0.0, math.cos(f + 0.55))
            p.setPen(QPen(QColor.fromHsvF(0.57, 0.07, c), 0.07, Qt.SolidLine,
                          Qt.RoundCap))
            p.drawLine(QPointF(L - 0.05, y),
                       QPointF(L + dx, y + 0.05 * ((j % 3) - 1)))
        # sombra que deja la chaqueta sobre la malla
        p.setPen(QPen(QColor(0, 0, 0, 90), 0.35))
        p.drawLine(QPointF(0.15, -hw), QPointF(0.15, hw))
    p.restore()


def paint_plug(p: QPainter, end, prev, boot: QColor) -> None:
    """Plug RJ45 enchufado en la toma: cuerpo transparente con los
    contactos y la bota del color del cable, alineado con el último tramo."""
    vx, vy = end[0] - prev[0], end[1] - prev[1]
    n = math.hypot(vx, vy) or 1.0
    ang = math.degrees(math.atan2(vy / n, vx / n))
    p.save()
    p.translate(QPointF(*end))
    p.rotate(ang)
    # el frente del plug en la toma (x = 0) y la bota hacia el cable (-x)
    p.setPen(QPen(QColor(120, 140, 150, 200), 0.35))
    p.setBrush(QColor(220, 235, 240, 150))
    p.drawRoundedRect(QRectF(-9.0, -5.6, 9.0, 11.2), 0.8, 0.8)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#d9ad3c"))
    for i in range(8):
        p.drawRect(QRectF(-2.6, -4.4 + i * 1.25, 2.2, 0.5))
    p.setBrush(boot)
    p.drawRoundedRect(QRectF(-15.0, -4.2, 6.5, 8.4), 1.2, 1.2)
    p.restore()


def crimp_size(pn: str) -> tuple[float, float]:
    """(largo, alto) en mm del conector crimpado al cable, que se dibuja de
    lado: el cuerpo real del plano si el componente lo trae (largo y alto
    con la traba, como en el modo Sistema), si no su huella en la librería
    (ancho = largo del cuerpo, alto = ancho) o, si tampoco, las de su
    dibujo de lado, que ya están en mm."""
    from ..model.system import is_placeholder
    from .connside import CABLE, dims
    from .systemmode import _lookup, spec_for
    try:
        part = _lookup["find"](pn) if pn else None
    except Exception:
        part = None
    body = part.body_mm() if hasattr(part, "body_mm") else None
    if body:
        return body[0], body[2]
    fp = getattr(part, "footprint", None) or {}
    try:
        w, h = float(fp.get("width") or 0), float(fp.get("height") or 0)
    except (TypeError, ValueError, AttributeError):
        w = h = 0.0
    if w > 0 and h > 0:
        return w, h
    return dims(spec_for(pn), pn, CABLE, is_placeholder(pn) or not pn)


def paint_crimped(p: QPainter, end, prev, pn: str,
                  mated: bool = False) -> None:
    """Conector crimpado en la punta del cable, dibujado de lado como en el
    modo Sistema y a escala real. Suelto: la parte de atrás en la punta de
    la chaqueta y el frente hacia donde sigue. Enchufado: el frente en la
    toma (``end``) y la parte de atrás hacia el cable."""
    from ..model.system import is_placeholder
    from .connside import CABLE, dims, draw_side
    from .systemmode import spec_for
    vx, vy = end[0] - prev[0], end[1] - prev[1]
    n = math.hypot(vx, vy) or 1.0
    vx, vy = vx / n, vy / n
    spec = spec_for(pn)
    ph = is_placeholder(pn) or not pn
    L0, h0 = dims(spec, pn, CABLE, ph)
    L, h = crimp_size(pn)
    front = (end[0], end[1]) if mated else (end[0] + vx * L, end[1] + vy * L)
    p.save()
    p.translate(QPointF(*front))
    p.rotate(math.degrees(math.atan2(vy, vx)) + 180.0)
    p.scale(L / max(L0, 1.0), h / max(h0, 1.0))
    draw_side(p, QPointF(0, 0), (1.0, 0.0), spec, pn, ph, role=CABLE)
    p.restore()


def _paint_ref(p: QPainter, ref: str, bw: float, bh: float,
               ref_mm: float) -> None:
    """Referencia del equipo: horizontal si cabe; si no (borneras de 5–6 mm),
    en vertical a lo largo del cuerpo, reduciendo la letra si hace falta."""
    f = QFont()
    f.setBold(True)
    f.setPointSizeF(max(0.5, ref_mm))
    fm = QFontMetricsF(f)
    tw = fm.horizontalAdvance(ref)
    # horizontal solo con margen a los lados: en equipos angostos y
    # pegados (bornas) las etiquetas se juntarían en una sola
    if tw <= bw * 0.82 or bh < bw * 1.6:
        size = min(ref_mm, ref_mm * bw * 0.82 / tw)
        if fm.height() > bh * 0.42:          # equipo bajo: no tapar bornes
            size = min(size, ref_mm * bh * 0.42 / fm.height())
        size = max(1.2, size)
        _small_text(p, QPointF(bw / 2, bh / 2), ref, size,
                    QColor("#263238"), Qt.AlignCenter, bold=True, halo=True)
        return
    size = ref_mm
    if tw > bh * 0.6:
        size = max(1.2, ref_mm * bh * 0.6 / tw)
    size = min(size, max(1.2, bw / 1.4))
    p.save()
    p.translate(bw / 2, bh / 2)
    p.rotate(-90)
    _small_text(p, QPointF(0, 0), ref, size, QColor("#263238"),
                Qt.AlignCenter, bold=True, halo=True)
    p.restore()


def _small_text(p: QPainter, at: QPointF, text: str, size_mm: float,
                color: QColor, align, bold: bool = False,
                halo: bool = False) -> None:
    f = QFont()
    f.setPointSizeF(max(0.5, size_mm))
    f.setBold(bold)
    p.save()
    p.setFont(f)
    fm = QFontMetricsF(f)
    tw, th = fm.horizontalAdvance(text), fm.height()
    x, y = at.x(), at.y()
    if align & Qt.AlignHCenter:
        x -= tw / 2
    elif align & Qt.AlignRight:
        x -= tw
    if align & Qt.AlignVCenter:
        y -= th / 2
    elif align & Qt.AlignBottom:
        y -= th
    r = QRectF(x, y, tw, th)
    if halo:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 200))
        p.drawRoundedRect(r.adjusted(-1, 0, 1, 0), 1, 1)
    p.setPen(color)
    p.drawText(r, Qt.AlignCenter, text)
    p.restore()


# ===================================================================
#  Hilos y cables
# ===================================================================
def rounded_path(pts, radius: float = CORNER_R) -> QPainterPath:
    """Polilínea con esquinas redondeadas (como un hilo doblado)."""
    path = QPainterPath()
    if not pts:
        return path
    pts = [QPointF(*pt) if not isinstance(pt, QPointF) else pt for pt in pts]
    path.moveTo(pts[0])
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1], pts[i], pts[i + 1]
        d1 = math.hypot(b.x() - a.x(), b.y() - a.y())
        d2 = math.hypot(c.x() - b.x(), c.y() - b.y())
        r = min(radius, d1 / 2, d2 / 2)
        if r <= 0.01:
            path.lineTo(b)
            continue
        p1 = b + (a - b) * (r / d1)
        p2 = b + (c - b) * (r / d2)
        path.lineTo(p1)
        path.quadTo(b, p2)
    if len(pts) > 1:
        path.lineTo(pts[-1])
    return path


_TUBE_STEPS = 6          # capas del sombreado de un tubo (hilo, chaqueta)


def _mix(a: QColor, b: QColor, f: float) -> QColor:
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * f,
                           a.greenF() + (b.greenF() - a.greenF()) * f,
                           a.blueF() + (b.blueF() - a.blueF()) * f,
                           a.alphaF() + (b.alphaF() - a.alphaF()) * f)


def _stroke(p: QPainter, path: QPainterPath, color: QColor,
            width: float, code: str = "", cap=Qt.RoundCap) -> None:
    # contorno oscuro (hace visibles los hilos blancos/amarillos)
    # hilo como tubo: borde fino, costados algo más oscuros, centro del
    # color y un brillo suave a lo largo
    outline = QColor(color).darker(190 if color.lightnessF() > 0.6 else 150)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(outline, width + 0.45, Qt.SolidLine, cap,
                  Qt.RoundJoin))
    p.drawPath(path)
    for k in range(_TUBE_STEPS):
        f = k / (_TUBE_STEPS - 1)
        p.setPen(QPen(_mix(color.darker(124), color, f),
                      width * (1.0 - 0.62 * f), Qt.SolidLine, cap,
                      Qt.RoundJoin))
        p.drawPath(path)
    sp = stripe_pen(code, width) if code else None
    if sp is not None:
        p.setPen(sp)
        p.drawPath(path)
    p.setPen(QPen(QColor(255, 255, 255, 80), width * 0.2, Qt.SolidLine,
                  cap, Qt.RoundJoin))
    p.drawPath(path)


# buscador de terminales de la librería: pn -> TermSpec | None (lo fija la
# ventana principal al cargar librerías; sin él se dibuja una puntera genérica)
_TERM_LOOKUP = None

_TERM_COLORS = {"RD": "#e53935", "BU": "#283fd8", "YE": "#fdd835",
                "BK": "#212121", "WH": "#fafafa", "GY": "#9e9e9e",
                "GN": "#43a047", "OG": "#ef9a2c", "OR": "#ef9a2c",
                "BN": "#795548", "VT": "#8e24aa"}
# color DIN 46228 aproximado de las punteras por calibre (AWG)
_FERRULE_BY_AWG = {"22": "#00acc1", "20": "#fafafa", "18": "#9e9e9e",
                   "16": "#e53935", "14": "#283fd8", "12": "#757575",
                   "10": "#fdd835", "8": "#e53935"}


def set_terminal_lookup(fn) -> None:
    global _TERM_LOOKUP
    _TERM_LOOKUP = fn


def terminal_spec(pn: str):
    if not pn or _TERM_LOOKUP is None:
        return None
    try:
        return _TERM_LOOKUP(pn)
    except Exception:
        return None


def _screw_head(p: QPainter, at) -> None:
    """La cabeza del tornillo del borne encima del terminal que aprieta
    (como el borne usado: verde con la ranura en cruz)."""
    c = QPointF(*at)
    p.save()
    p.setPen(QPen(QColor("#616161"), 0.5))
    p.setBrush(QColor("#9ccc65"))
    p.drawEllipse(c, PAD_R, PAD_R)
    p.setPen(QPen(QColor("#eeeeee"), 0.7))
    p.drawLine(QPointF(c.x() - 1.4, c.y()), QPointF(c.x() + 1.4, c.y()))
    p.drawLine(QPointF(c.x(), c.y() - 1.4), QPointF(c.x(), c.y() + 1.4))
    p.restore()


def paint_terminal(p: QPainter, at, toward, pn: str, width: float,
                   screw: bool = True) -> None:
    """Dibuja el terminal ``pn`` en la punta del hilo según su tipo
    (puntera, ojo, horquilla, pin, faston); nada si no hay terminal. Con
    ``screw`` el tornillo del borne queda encima: el terminal entra bajo
    él."""
    pn = (pn or "").strip()
    if not pn:
        return
    _paint_terminal_body(p, at, toward, pn, width)
    if screw:
        _screw_head(p, at)


def _paint_terminal_body(p: QPainter, at, toward, pn: str,
                         width: float) -> None:
    t = terminal_spec(pn)
    kind = t.type if t is not None else "ferrule"
    if t is not None and t.color:
        color = QColor(_TERM_COLORS.get(t.color.upper(), t.color))
        if not color.isValid():
            color = ferrule_color(pn)
    elif t is not None and kind == "ferrule":
        color = QColor(_FERRULE_BY_AWG.get(t.awg_from or t.awg_to,
                                           "#283fd8"))
    else:
        color = ferrule_color(pn)
    if kind in ("ferrule", "contact", "pin", ""):
        twin = t is not None and t.wires > 1
        _ferrule(p, at, toward, color, width + (1.4 if twin else 0.0))
        return
    ax, ay = at
    tx, ty = toward
    ang = math.degrees(math.atan2(ty - ay, tx - ax))
    p.save()
    p.translate(ax, ay)
    p.rotate(ang)
    pen = QPen(color.darker(170), 0.5)
    p.setPen(pen)
    if kind == "ring":
        # ojo alrededor del perno + caña aislada
        p.setBrush(QColor("#cfd8dc"))
        p.drawEllipse(QPointF(0, 0), 3.2, 3.2)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(0, 0), 1.5, 1.5)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(2.6, -(width + 2) / 2, 5.0, width + 2),
                          1.2, 1.2)
    elif kind == "fork":
        p.setBrush(QColor("#cfd8dc"))
        path = QPainterPath()
        path.moveTo(-3.0, -3.0)
        path.lineTo(2.8, -3.0)
        path.lineTo(2.8, 3.0)
        path.lineTo(-3.0, 3.0)
        path.lineTo(-3.0, 1.2)
        path.lineTo(0.6, 1.2)
        path.lineTo(0.6, -1.2)
        path.lineTo(-3.0, -1.2)
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(2.6, -(width + 2) / 2, 5.0, width + 2),
                          1.2, 1.2)
    else:   # faston / lengüeta
        p.setBrush(color)
        p.drawRoundedRect(QRectF(0.0, -2.6, 7.0, 5.2), 0.8, 0.8)
    p.restore()


def paint_jumper(p: QPainter, panel: Panel, j, *, state: str = STATE_FULL,
                 selected: bool = False) -> None:
    """Puente enchufable (peine): barra que une los bornes en orden."""
    if state == STATE_HIDDEN:
        return
    pts = [panel.pad_pos(pr) for pr in j.pads]
    pts = [pt for pt in pts if pt is not None]
    if len(pts) < 2:
        return
    horiz = (max(x for x, _ in pts) - min(x for x, _ in pts)
             >= max(y for _, y in pts) - min(y for _, y in pts))
    pts.sort(key=lambda t: t[0] if horiz else t[1])
    p.save()
    if state == STATE_FADED:
        p.setOpacity(FADE_OPACITY)
    path = QPainterPath(QPointF(*pts[0]))
    for pt in pts[1:]:
        path.lineTo(QPointF(*pt))
    if selected:
        p.setPen(QPen(QColor(0, 176, 255, 140), 6.5, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor("#7f0000"), 3.4, Qt.SolidLine, Qt.RoundCap,
                  Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(QColor("#e53935"), 2.4, Qt.SolidLine, Qt.RoundCap,
                  Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(QColor("#7f0000"), 0.4))
    p.setBrush(QColor("#ffcdd2"))
    for pt in pts:
        p.drawEllipse(QPointF(*pt), 1.3, 1.3)
    p.restore()


def _ferrule(p: QPainter, at, toward, color: QColor, width: float) -> None:
    """Puntera vista de lado, con la boca hacia el hilo: el tubo de cobre
    estañado que entra en el borne (con las marcas del crimpado) y el
    collar de plástico de color que se abre hacia el aislante."""
    ax, ay = at
    tx, ty = toward
    ang = math.degrees(math.atan2(ty - ay, tx - ax))
    p.save()
    p.translate(ax, ay)
    p.rotate(ang)
    tube = max(0.9, width * 0.62)          # el cobre, más fino que el hilo
    col_w = width + 1.6                    # el collar abraza el aislante
    t0, t1 = -1.6, 5.4                     # tubo: de la punta al collar
    c1 = t1 + 4.6                          # fin del collar
    # tubo metálico, sombreado como cilindro
    g = QLinearGradient(0, -tube / 2, 0, tube / 2)
    g.setColorAt(0.0, QColor("#8d9499"))
    g.setColorAt(0.35, QColor("#f1f3f4"))
    g.setColorAt(0.6, QColor("#c9ced2"))
    g.setColorAt(1.0, QColor("#6f767b"))
    p.setPen(QPen(QColor("#5b6266"), 0.25))
    p.setBrush(g)
    p.drawRoundedRect(QRectF(t0, -tube / 2, t1 - t0 + 0.4, tube), 0.35, 0.35)
    # marcas del crimpado
    p.setPen(QPen(QColor(70, 76, 80, 150), 0.22))
    for k in range(3):
        x = t0 + 0.9 + k * 0.95
        p.drawLine(QPointF(x, -tube / 2 + 0.12), QPointF(x, tube / 2 - 0.12))
    # collar de plástico: cuello angosto, se ensancha y termina en un labio
    neck = tube + 0.7
    path = QPainterPath(QPointF(t1, -neck / 2))
    path.lineTo(t1 + 1.2, -neck / 2)
    path.cubicTo(QPointF(t1 + 2.2, -neck / 2), QPointF(t1 + 2.6, -col_w / 2),
                 QPointF(t1 + 3.4, -col_w / 2))
    path.lineTo(c1, -col_w / 2)
    path.lineTo(c1, col_w / 2)
    path.lineTo(t1 + 3.4, col_w / 2)
    path.cubicTo(QPointF(t1 + 2.6, col_w / 2), QPointF(t1 + 2.2, neck / 2),
                 QPointF(t1 + 1.2, neck / 2))
    path.lineTo(t1, neck / 2)
    path.closeSubpath()
    g = QLinearGradient(0, -col_w / 2, 0, col_w / 2)
    g.setColorAt(0.0, color.darker(150))
    g.setColorAt(0.3, color.lighter(135))
    g.setColorAt(0.55, color)
    g.setColorAt(1.0, color.darker(170))
    p.setPen(QPen(color.darker(190), 0.25))
    p.setBrush(g)
    p.drawPath(path)
    # labio de la boca
    p.setPen(QPen(color.darker(210), 0.3))
    p.drawLine(QPointF(c1 - 0.5, -col_w / 2 + 0.15),
               QPointF(c1 - 0.5, col_w / 2 - 0.15))
    p.restore()


def ferrule_color(terminal: str) -> QColor:
    """Color del terminal: azul por defecto; naranja para 22 AWG / 'OR'."""
    t = terminal.lower()
    if "22" in t or "or" in t.split() or "naranja" in t or "orange" in t:
        return QColor("#ef9a2c")
    if "rd" in t.split() or "rojo" in t or "red" in t:
        return QColor("#e53935")
    return QColor("#283fd8")


def label_anchor(pts) -> QPointF | None:
    """Punto donde va la etiqueta de longitud: el medio del tramo más
    largo de la ruta."""
    if len(pts) < 2:
        return None
    best, best_len = 0, -1.0
    for i in range(len(pts) - 1):
        d = math.dist(pts[i], pts[i + 1])
        if d > best_len:
            best, best_len = i, d
    a, b = pts[best], pts[best + 1]
    return QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def paint_length_label(p: QPainter, at: QPointF, text: str,
                       size_mm: float = 4.0) -> QRectF:
    f = QFont()
    f.setPointSizeF(size_mm)
    fm = QFontMetricsF(f)
    tw, th = fm.horizontalAdvance(text) + 3.0, fm.height() + 0.8
    r = QRectF(at.x() - tw / 2, at.y() - th / 2, tw, th)
    p.save()
    p.setFont(f)
    p.setPen(QPen(QColor("#212121"), 0.5))
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(r, 1.6, 1.6)
    p.setPen(QColor("#212121"))
    p.drawText(r, Qt.AlignCenter, text)
    p.restore()
    return r


def paint_wire_path(p: QPainter, pts, color_code: str, gauge: str, *,
                    terminal: str = "", terminal_b: str | None = None,
                    state: str = STATE_FULL,
                    label: str = "", selected: bool = False,
                    label_mm: float = 4.0) -> None:
    if state == STATE_HIDDEN or len(pts) < 2:
        return
    p.save()
    if state == STATE_FADED:
        p.setOpacity(FADE_OPACITY)
    color = QColor(wire_color_hex(color_code))
    width = wire_width(gauge)
    path = rounded_path(pts)
    if selected:
        p.setPen(QPen(QColor(0, 176, 255, 140), width + 4, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    _stroke(p, path, color, width, color_code)
    # ``terminal`` = extremo A (y B si no se da ``terminal_b``)
    tb = terminal if terminal_b is None else terminal_b
    paint_terminal(p, pts[0], pts[1], terminal, width)
    paint_terminal(p, pts[-1], pts[-2], tb, width)
    if label and state in (STATE_CURRENT,):
        at = label_anchor(pts)
        if at is not None:
            paint_length_label(p, at, label, label_mm)
    p.restore()


def paint_cable(p: QPainter, panel: Panel, c: PanelCable, *,
                state: str = STATE_FULL, selected: bool = False,
                labels: bool = True) -> None:
    pts = panel.cable_path(c)
    if state == STATE_HIDDEN or len(pts) < 2:
        return
    p.save()
    if state == STATE_FADED:
        p.setOpacity(FADE_OPACITY)
    # abanico de conductores hacia sus bornes
    w = core_od(c.gauge)
    cw = cable_od(c)
    # pares trenzados: su tramo desde la chaqueta lo pinta la hélice
    twisted = {"A": set(), "B": set()}
    strands = {}
    if c.twist >= 2:
        for side in ("A", "B"):
            strands[side] = panel.twist_strands(c, side,
                                                amp=w * 0.5)
            twisted[side] = {i for g in strands[side] for i, _ in g}
    # orden: hilos sin trenzar, luego los pares trenzados y encima el
    # abanico de los pares (tapa la unión con el tramo trenzado)
    for twisted_pass in (False, True):
        if twisted_pass:
            for side in ("A", "B"):
                _paint_twisted(p, strands.get(side, []), c.conductor_colors,
                               w)
        for i, code in enumerate(c.conductor_colors):
            for side in ("A", "B"):
                if (i in twisted[side]) != twisted_pass:
                    continue
                seg = panel.breakout_path(c, i, side)
                cap = Qt.RoundCap
                if i in twisted[side]:
                    # sigue desde el final del tramo trenzado, sin unión
                    lead = [q[:2] for g in strands[side] for k, pts_ in g
                            if k == i for q in pts_[_untwist_index(pts_):-1]]
                    seg = lead + seg[1:] if len(seg) >= 2 else seg
                if len(seg) < 2:
                    # conductor suelto: cola corta con la punta marcada
                    tail = panel.free_tail(c, i, side)
                    if i in twisted[side]:
                        lead = [q[:2] for g in strands[side] for k, pts_ in g
                                if k == i
                                for q in pts_[_untwist_index(pts_):-1]]
                        tail = lead + tail[1:]
                    if len(tail) >= 2:
                        col = QColor(wire_color_hex(code))
                        _stroke(p, rounded_path(tail, 2.0), col, w, code, cap)
                        p.setPen(QPen(QColor("#212121"), 0.3))
                        p.setBrush(col)
                        p.drawEllipse(QPointF(*tail[-1]), w * 0.9, w * 0.9)
                    continue
                # sale de la chaqueta en abanico y sigue sus quiebres
                _stroke(p, rounded_path(seg, 3.0),
                        QColor(wire_color_hex(code)), w, code, cap)
                paint_terminal(p, seg[-1], seg[-2], c.terminal_at(i, side), w)
    # la chaqueta termina en la bota del plug de los extremos enchufados
    jacket = list(pts)
    for side in c.plugs:
        i, j = (0, 1) if side == "A" else (-1, -2)
        (ex, ey), (qx, qy) = jacket[i], jacket[j]
        d = math.hypot(ex - qx, ey - qy) or 1.0
        back = crimp_size(c.crimped[side])[0] if side in c.crimped else 14.0
        face = _on_face(panel, c, side)
        if face is not None and side in c.crimped:
            back = connector_metrics(face.get("pn", ""), c.crimped[side])[1]
        k = min(back, d * 0.8) / d
        jacket[i] = (ex + (qx - ex) * k, ey + (qy - ey) * k)
    path = rounded_path(jacket, 14.0)
    if selected:
        p.setPen(QPen(QColor(0, 176, 255, 140), cw + 4, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor("#0d0e0f"), cw, Qt.SolidLine, Qt.FlatCap,
                  Qt.RoundJoin))
    p.drawPath(path)
    # chaqueta como cilindro: centro algo más claro y un brillo mate
    dark, mid = QColor("#0d0e0f"), QColor("#2b2f33")
    for k in range(1, 9):
        f = k / 8
        p.setPen(QPen(_mix(dark, mid, f ** 0.8), cw * (1 - 0.82 * f),
                      Qt.SolidLine, Qt.FlatCap, Qt.RoundJoin))
        p.drawPath(path)
    p.setPen(QPen(QColor(150, 158, 166, 45), cw * 0.10, Qt.SolidLine,
                  Qt.FlatCap, Qt.RoundJoin))
    p.drawPath(path)
    for side in c.plugs:
        if side in c.crimped:
            continue
        end, prev = (pts[0], pts[1]) if side == "A" else (pts[-1], pts[-2])
        paint_plug(p, end, prev, QColor("#455a64"))
    for side, pn in c.crimped.items():
        if _on_face(panel, c, side) is not None:
            continue                   # lo dibuja el equipo, acoplado
        seq = pts if side == "A" else pts[::-1]
        # el tramo que lleva al conector (sin quiebres diminutos)
        prev = next((q for q in seq[1:] if math.dist(q, seq[0]) > 3.0),
                    seq[1])
        paint_crimped(p, seq[0], prev, pn, mated=side in c.plugs)
    if c.shield:
        for side in ("A", "B"):
            if c.plugged(side) or panel.end_outside(c, side):
                continue
            end, prev = (pts[0], pts[1]) if side == "A" else (pts[-1], pts[-2])
            paint_shield_cut(p, end, prev, c.shield, cw)
    if labels and state == STATE_CURRENT:
        at = label_anchor(pts)
        if at is not None:
            paint_length_label(p, at, fmt_length(panel.cable_length(c)),
                               label_size(panel))
    p.restore()


def used_pins(panel: Panel) -> dict[str, set]:
    """Bornes ocupados por equipo (para no rotular los usados)."""
    out: dict[str, set] = {}
    for w in panel.wires:
        for pr in (w.a, w.b):
            out.setdefault(pr.device, set()).add(str(pr.pin))
    for c in panel.cables:
        for pr in c.ends.values():
            out.setdefault(pr.device, set()).add(str(pr.pin))
    return out


# ===================================================================
#  Render completo (exportación / miniaturas)
# ===================================================================
def paint_panel(p: QPainter, panel: Panel, current: int | None = None,
                background: QPixmap | None = None) -> None:
    """Pinta la plancha completa en mm, con el paso ``current`` resaltado
    (``None`` = vista general)."""
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if background is None:
        background = panel_background(panel)
    paint_plate(p, panel, background)
    for r in panel.rails:
        paint_rail(p, r)
    for r in panel.rails:
        paint_rail_dimension(p, panel, r, label_size(panel))
    used = used_pins(panel)
    for d in panel.devices:
        paint_device(p, d, used_pins=used.get(d.id, set()),
                     ref_mm=label_size(panel), mates=face_mates(panel, d))
    # primero lo atenuado, luego lo nuevo encima
    order = sorted(
        [("w", w, panel.step_index(w.step)) for w in panel.wires]
        + [("c", c, panel.step_index(c.step)) for c in panel.cables]
        + [("j", j, panel.step_index(j.step)) for j in panel.jumpers],
        key=lambda t: step_state(t[2], current) == STATE_CURRENT)
    for kind, obj, si in order:
        st = step_state(si, current)
        if kind == "w":
            paint_wire_path(p, panel.wire_path(obj), obj.color, obj.gauge,
                            terminal=obj.terminal_a,
                            terminal_b=obj.terminal_b, state=st,
                            label=fmt_length(panel.wire_length(obj)),
                            label_mm=label_size(panel))
        elif kind == "j":
            paint_jumper(p, panel, obj, state=st)
        else:
            paint_cable(p, panel, obj, state=st)


def panel_bounds(panel: Panel) -> QRectF:
    """Rectángulo que contiene plancha + rutas que se salgan (p.ej. el hilo
    a la puerta), con margen."""
    from ..model.install import enclosure_frame
    x0, y0, x1, y1 = enclosure_frame(panel)
    # la pared con sus salidas (prensaestopas y conectores de afuera)
    xs = [x0 - 60.0, x1 + 60.0]
    ys = [y0 - 60.0, y1 + 60.0]
    for w in panel.wires:
        for x, y in panel.wire_path(w):
            xs.append(x)
            ys.append(y)
    for c in panel.cables:
        for x, y in panel.cable_path(c):
            xs.append(x)
            ys.append(y)
    # equipos y rieles fuera de la plancha (p.ej. un piloto en la puerta)
    for d in panel.devices:
        w, h = d.size()
        xs += [d.x, d.x + w]
        ys += [d.y, d.y + h]
    for r in panel.rails:
        x, y, w, h = r.rect()
        xs += [x, x + w]
        ys += [y, y + h]
    m = 12.0
    return QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m,
                  max(ys) - min(ys) + 2 * m)


__all__ = [
    "FADE_OPACITY", "STATE_CURRENT", "STATE_FADED", "STATE_FULL",
    "STATE_HIDDEN", "clear_pixmap_cache", "device_pixmap",
    "fmt_length", "label_anchor", "paint_cable", "paint_device",
    "paint_jumper", "paint_terminal", "set_terminal_lookup", "terminal_spec",
    "paint_length_label", "paint_panel", "paint_plate", "paint_rail",
    "paint_wire_path", "panel_bounds", "label_size", "rounded_path", "step_state",
    "used_pins", "wire_width",
]
