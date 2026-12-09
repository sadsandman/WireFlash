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
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from ..model.install import Panel, PanelCable, PanelDevice, Rail, wire_color_hex
import os

from ..model.library import project_dir, resolve_instance_image

# opacidad de lo hecho en pasos anteriores
FADE_OPACITY = 0.30
# radio (mm) de las curvas de los quiebres de un hilo
CORNER_R = 6.0
# ancho visual (mm) del hilo por calibre AWG
_AWG_W = {"10": 4.2, "12": 3.8, "14": 3.4, "16": 3.0, "18": 2.6,
          "20": 2.3, "22": 2.0, "24": 1.8, "26": 1.6}
CABLE_W = 7.0          # chaqueta de un cable multiconductor
PAD_R = 2.6            # radio del tornillo de un borne

STATE_FULL = "full"        # vista general: todo a color
STATE_CURRENT = "current"  # paso actual: a color + etiquetas
STATE_FADED = "faded"      # pasos anteriores: atenuado
STATE_HIDDEN = "hidden"    # pasos posteriores: no se dibuja

_PIX_CACHE: dict[str, QPixmap | None] = {}


def label_size(panel: Panel) -> float:
    """Alto de letra (mm) de las etiquetas, proporcional a la plancha para
    que se lean igual en pantalla y en una hoja impresa."""
    return max(4.0, max(panel.width, panel.height) / 75.0)


def wire_width(gauge: str) -> float:
    return _AWG_W.get(str(gauge).strip(), 2.4)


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


def paint_device(p: QPainter, dev: PanelDevice, *, selected: bool = False,
                 hover_pin: str = "", used_pins: set | None = None,
                 labels: bool = True, ref_mm: float = 4.2) -> None:
    """Dibuja un equipo en coordenadas de la plancha."""
    fp = dev.footprint.resolved(dev.pins)
    w, h = fp.width, fp.height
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
        # equipo de riel)
        band = QRectF(1.5, h * 0.30, w - 3, h * 0.40)
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        p.drawRoundedRect(band, 1.5, 1.5)
    p.restore()

    # bornes (en coordenadas ya rotadas)
    used_pins = used_pins or set()
    for pin in dev.pins:
        loc = dev.pad_local(pin)
        if loc is None:
            continue
        c = QPointF(*loc)
        p.setPen(QPen(QColor("#616161"), 0.5))
        p.setBrush(QColor("#ffca28") if pin == hover_pin else QColor("#bdbdbd"))
        p.drawEllipse(c, PAD_R, PAD_R)
        # ranura en cruz del tornillo
        p.setPen(QPen(QColor("#eeeeee"), 0.7))
        p.drawLine(QPointF(c.x() - 1.4, c.y()), QPointF(c.x() + 1.4, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 1.4), QPointF(c.x(), c.y() + 1.4))
        if labels and pin not in used_pins:
            _small_text(p, c + QPointF(0, -PAD_R - 0.8), str(pin), 2.6,
                        QColor("#37474f"), Qt.AlignHCenter | Qt.AlignBottom)

    bw, bh = dev.size()
    if labels:
        _small_text(p, QPointF(bw / 2, bh / 2), dev.ref, ref_mm, QColor("#263238"),
                    Qt.AlignCenter, bold=True, halo=True)
    if selected:
        _paint_selection(p, QRectF(0, 0, bw, bh))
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


def _stroke(p: QPainter, path: QPainterPath, color: QColor,
            width: float) -> None:
    # contorno oscuro (hace visibles los hilos blancos/amarillos)
    outline = QColor(color).darker(260 if color.lightnessF() > 0.6 else 170)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(outline, width + 0.9, Qt.SolidLine, Qt.RoundCap,
                  Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def _ferrule(p: QPainter, at, toward, color: QColor, width: float) -> None:
    """Terminal (tubular) en la punta del hilo, orientado hacia el hilo."""
    ax, ay = at
    tx, ty = toward
    ang = math.degrees(math.atan2(ty - ay, tx - ax))
    p.save()
    p.translate(ax, ay)
    p.rotate(ang)
    p.setPen(QPen(color.darker(160), 0.4))
    p.setBrush(color)
    L, W = 5.0, width + 1.6
    p.drawRoundedRect(QRectF(0.5, -W / 2, L, W), 1.2, 1.2)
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
                    terminal: str = "", state: str = STATE_FULL,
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
    _stroke(p, path, color, width)
    if terminal.strip():
        fc = ferrule_color(terminal)
        _ferrule(p, pts[0], pts[1], fc, width)
        _ferrule(p, pts[-1], pts[-2], fc, width)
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
    w = wire_width(c.gauge)
    for i, code in enumerate(c.conductor_colors):
        for side in ("A", "B"):
            seg = panel.breakout_path(c, i, side)
            if len(seg) < 2:
                continue
            # pequeño codo para que no salgan todos del mismo punto
            (x0, y0), (x1, y1) = seg
            mid = (x0, y1) if abs(y1 - y0) > abs(x1 - x0) else (x1, y0)
            _stroke(p, rounded_path([(x0, y0), mid, (x1, y1)], 3.0),
                    QColor(wire_color_hex(code)), w)
            _ferrule(p, (x1, y1), mid, ferrule_color(c.gauge), w)
    path = rounded_path(pts, 14.0)
    if selected:
        p.setPen(QPen(QColor(0, 176, 255, 140), CABLE_W + 4, Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor("#111111"), CABLE_W, Qt.SolidLine, Qt.FlatCap,
                  Qt.RoundJoin))
    p.drawPath(path)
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
                     ref_mm=label_size(panel))
    # primero lo atenuado, luego lo nuevo encima
    order = sorted(
        [("w", w, panel.step_index(w.step)) for w in panel.wires]
        + [("c", c, panel.step_index(c.step)) for c in panel.cables],
        key=lambda t: step_state(t[2], current) == STATE_CURRENT)
    for kind, obj, si in order:
        st = step_state(si, current)
        if kind == "w":
            paint_wire_path(p, panel.wire_path(obj), obj.color, obj.gauge,
                            terminal=obj.terminal, state=st,
                            label=fmt_length(panel.wire_length(obj)),
                            label_mm=label_size(panel))
        else:
            paint_cable(p, panel, obj, state=st)


def panel_bounds(panel: Panel) -> QRectF:
    """Rectángulo que contiene plancha + rutas que se salgan (p.ej. el hilo
    a la puerta), con margen."""
    xs = [0.0, panel.width]
    ys = [0.0, panel.height]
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
    "paint_length_label", "paint_panel", "paint_plate", "paint_rail",
    "paint_wire_path", "panel_bounds", "label_size", "rounded_path", "step_state",
    "used_pins", "wire_width",
]
