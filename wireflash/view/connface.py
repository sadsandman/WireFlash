"""Cara frontal de un conector, dibujada a partir de sus datos (forma,
vías, macho/hembra, codificación y color): M12, Deutsch, CEE, D-Sub…

Sin imágenes: la hembra de un par se ve como el espejo del macho, así que
en el modo Sistema el conector del equipo y el del cable se ven encajando.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap

from ..model.compat import mount_class

MALE = "male"
FEMALE = "female"
CIRCULAR = "circular"
RECT = "rect"


@dataclass
class FaceSpec:
    shape: str = RECT
    gender: str = ""
    ways: int = 0
    coding: str = ""
    color: str = "#455a64"
    family: str = ""          # m12, cee, deutsch, dsub… (detalles de dibujo)
    category: str = ""        # categoría de la librería (Han E, XLR…)
    maker: str = ""
    description: str = ""
    # cuerpo real (mm) si el componente lo trae: largo y alto de lado
    body_len: float = 0.0
    body_h: float = 0.0
    coupling: str = ""        # acople elegido en la librería (vacío = auto)
    mount: str = ""           # panel, surface o cable (vacío = no se sabe)
    flange: float = 0.0       # ancho de la brida (mm) de una base CEE


def _family(pn: str) -> str:
    u = (pn or "").upper()
    if u.startswith(("M12", "M8")):
        return "m12"
    if u.startswith("CEE"):
        return "cee"
    if u.startswith(("DT", "DTM", "DTP", "HD")):
        return "deutsch"
    if u.startswith(("DB", "DE", "DA", "DC", "DD")) and "-" in u:
        return "dsub"
    return ""


def face_of(part=None, part_number: str = "") -> FaceSpec:
    """Datos de la cara: los del componente y, si faltan, deducidos del
    número de parte (DT04 = pines, DT06 = alojamientos; -P / -S…)."""
    pn = getattr(part, "part_number", "") or part_number or ""
    fam = _family(pn)
    shape = getattr(part, "shape", "") or ""
    gender = getattr(part, "gender", "") or ""
    coding = getattr(part, "coding", "") or ""
    ways = len(getattr(part, "pins", []) or [])
    color = getattr(part, "color", "") or "#455a64"
    u = pn.upper()
    if not shape:
        shape = CIRCULAR if fam in ("m12", "cee") else RECT
    if not gender:
        if fam == "deutsch":
            gender = MALE if "04-" in u else (FEMALE if "06-" in u else "")
        elif fam == "cee":
            gender = MALE if u.endswith(("-PLUG", "-INLET")) else FEMALE
        elif u.endswith(("-M", "P")) or u.endswith("-4P"):
            gender = MALE
        elif u.endswith(("-F", "S")):
            gender = FEMALE
    if not ways:
        m = re.search(r"-(\d+)[A-Z]*$", u)
        ways = int(m.group(1)) if m else 4
    if fam == "cee" and not coding:
        coding = "6h"
    body = part.body_mm() if hasattr(part, "body_mm") else None
    return FaceSpec(shape, gender, ways, coding, color, fam,
                    getattr(part, "category", "") or "",
                    getattr(part, "manufacturer", "") or "",
                    getattr(part, "description", "") or "",
                    body[0] if body else 0.0, body[2] if body else 0.0,
                    getattr(part, "coupling", "") or "",
                    mount_class(part) if part is not None else "",
                    cee_flange(part, pn) if "CEE-" in u else 0.0)


def cee_flange(part, pn: str) -> float:
    """Brida (mm) de una CEE: la de su huella o la de la base genérica de
    panel de la misma corriente (no hay datos de más de 32 A)."""
    fp = getattr(part, "footprint", None) or {}
    try:
        w = float(fp.get("width") or 0)
    except (TypeError, ValueError, AttributeError):
        w = 0.0
    return w or (75.0 if "-16A" in (pn or "").upper() else 90.0)


# ---------------------------------------------------------------- dibujo
def _pin_positions(spec: FaceSpec, r: float) -> list[QPointF]:
    n = max(1, spec.ways)
    if spec.shape == CIRCULAR:
        if spec.family == "cee":
            # fases y neutro repartidos; PE (el último) a las 6 h, abajo
            out = []
            for k in range(n - 1):
                a = math.radians(90 + 360 * (k + 1) / n)
                out.append(QPointF(math.cos(a) * r * 0.58,
                                   math.sin(a) * r * 0.58))
            return out + [QPointF(0, r * 0.58)]
        ring = n - 1 if n == 5 or n >= 8 else n
        out = []
        for k in range(ring):
            # M12 A: pin 1 arriba a la derecha, sentido horario
            a = math.radians(-45 + 360 * k / ring)
            out.append(QPointF(math.cos(a) * r * 0.5, math.sin(a) * r * 0.5))
        if ring < n:
            out.append(QPointF(0, 0))
        return out
    rows = 1 if n <= 3 else 2
    cols = math.ceil(n / rows)
    w, h = _rect_size(spec, r)
    out = []
    for i in range(n):
        row, col = divmod(i, cols)
        x = -w / 2 + w * (col + 0.5) / cols
        y = -h / 2 + h * (row + 0.5) / rows
        out.append(QPointF(x, y))
    return out


def _rect_size(spec: FaceSpec, r: float) -> tuple[float, float]:
    n = max(1, spec.ways)
    rows = 1 if n <= 3 else 2
    cols = math.ceil(n / rows)
    pitch = r * 0.62
    return max(cols * pitch, r * 1.2), rows * pitch + r * 0.25


def face_rect(spec: FaceSpec, r: float) -> QRectF:
    from . import atseries
    if atseries.applies(spec):
        return atseries.face_rect(spec, r)
    if spec.shape == CIRCULAR:
        return QRectF(-r, -r, 2 * r, 2 * r)
    w, h = _rect_size(spec, r)
    return QRectF(-w / 2 - r * 0.18, -h / 2 - r * 0.18,
                  w + r * 0.36, h + r * 0.36)


def draw_face(p: QPainter, center: QPointF, r: float, spec: FaceSpec,
              angle: float = 0.0) -> None:
    """Dibuja la cara centrada en ``center`` (radio ``r`` en px de escena),
    girada ``angle`` grados (la llave mira hacia el cable)."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(center)
    p.rotate(angle)
    from . import atseries
    if atseries.applies(spec):
        atseries.draw_face(p, r, spec)
        p.restore()
        return
    body = QColor(spec.color)
    if spec.family == "cee" and spec.color in ("", "#455a64"):
        body = QColor("#c62828")
    outline = QPen(QColor("#212121"), max(0.8, r * 0.09))
    p.setPen(outline)
    p.setBrush(body)
    rect = face_rect(spec, r)
    if spec.shape == CIRCULAR:
        p.drawEllipse(rect)
        # rosca / anillo de acople
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#cfd8dc"), max(0.6, r * 0.08)))
        p.drawEllipse(rect.adjusted(r * 0.16, r * 0.16, -r * 0.16,
                                    -r * 0.16))
        # llave de codificación (arriba)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#212121"))
        if spec.family == "cee":
            p.drawRect(QRectF(-r * 0.12, -r * 0.98, r * 0.24, r * 0.26))
        else:
            p.drawRect(QRectF(-r * 0.09, -r * 0.86, r * 0.18, r * 0.2))
    else:
        if spec.family == "dsub":
            # carcasa trapezoidal de la D-Sub
            d = rect.width() * 0.08
            p.drawPolygon([rect.topLeft(), rect.topRight(),
                           QPointF(rect.right() - d, rect.bottom()),
                           QPointF(rect.left() + d, rect.bottom())])
        else:
            p.drawRoundedRect(rect, r * 0.22, r * 0.22)
        if spec.family == "deutsch":
            # cuña de bloqueo (wedgelock) a lo largo
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#ff8f00") if spec.gender == FEMALE
                       else QColor("#78909c"))
            p.drawRect(QRectF(rect.left() + r * 0.2, -r * 0.05,
                              rect.width() - r * 0.4, r * 0.1))
            # traba (latch) arriba
            p.setBrush(QColor("#212121"))
            p.drawRect(QRectF(-r * 0.25, rect.top() - r * 0.16, r * 0.5,
                              r * 0.18))
    # pines (macho) o alojamientos (hembra)
    pr = r * (0.13 if spec.ways > 6 else 0.16)
    for k, c in enumerate(_pin_positions(spec, r)):
        rr = pr * (1.35 if spec.family == "cee" and k == spec.ways - 1
                   else 1.0)
        if spec.gender == FEMALE:
            p.setPen(QPen(QColor("#eceff1"), max(0.5, r * 0.05)))
            p.setBrush(QColor("#101010"))
        else:
            p.setPen(QPen(QColor("#37474f"), max(0.5, r * 0.05)))
            p.setBrush(QColor("#ffd54f") if spec.gender == MALE
                       else QColor("#b0bec5"))
        p.drawEllipse(c, rr, rr)
    p.restore()


FIT_R = 5.0     # radio con el que se dibuja una cara ajustada a un cuadro


def fit_in_box(spec: FaceSpec, w: float, h: float):
    """(escala, x, y) para dibujar la cara (radio FIT_R, centrada en el
    origen) ocupando el cuadro de w × h: se traslada a (x, y) y se escala."""
    rect = face_rect(spec, FIT_R)
    k = min(w / max(rect.width(), 0.1), h / max(rect.height(), 0.1))
    return k, w / 2 - rect.center().x() * k, h / 2 - rect.center().y() * k


def pin_points(spec: FaceSpec, w: float, h: float) -> list[tuple]:
    """Centro de cada pin de la cara dibujada en un cuadro de w × h, en el
    orden de los pines del componente."""
    from . import atseries
    k, ox, oy = fit_in_box(spec, w, h)
    if atseries.applies(spec):
        m = FIT_R * atseries.MM
        pts = [QPointF(x * m, -y * m) for x, y in atseries._PINS[spec.ways]]
    else:
        pts = _pin_positions(spec, FIT_R)
    return [(round(ox + q.x() * k, 2), round(oy + q.y() * k, 2))
            for q in pts]


def draw_gland(p: QPainter, center: QPointF, r: float, used: bool,
               family: str = "") -> None:
    """Prensaestopas visto de frente: tuerca hexagonal y el cable."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(center)
    hexa = [QPointF(math.cos(math.radians(30 + 60 * k)) * r,
                    math.sin(math.radians(30 + 60 * k)) * r)
            for k in range(6)]
    p.setPen(QPen(QColor("#263238"), max(0.8, r * 0.1)))
    p.setBrush(QColor("#9e9e9e") if family == "NPT" else (
        QColor("#bdbdbd") if family == "M" else QColor("#78909c")))
    p.drawPolygon(hexa)
    p.setBrush(QColor("#eceff1"))
    p.drawEllipse(QPointF(0, 0), r * 0.62, r * 0.62)
    if used:
        p.setBrush(QColor("#212121"))
        p.drawEllipse(QPointF(0, 0), r * 0.42, r * 0.42)
    p.restore()


def face_pixmap(spec: FaceSpec, size: int = 22) -> QPixmap:
    """Icono de la cara (para combos y listas)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    r = size * 0.42
    rect = face_rect(spec, r)
    k = min(1.0, (size - 2) / max(rect.width(), rect.height()))
    p.translate(size / 2, size / 2)
    p.scale(k, k)
    draw_face(p, QPointF(0, 0), r, spec)
    p.end()
    return pm
