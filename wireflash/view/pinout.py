"""Cara de contacto de un conector con el número de cada pin, en el estilo
de las hojas de datos (línea negra sobre blanco): la que va en el Diagrama
en lugar de la foto.

Solo hay disposiciones comprobadas en planos y hojas de datos; para lo
demás ``layout`` devuelve None y se sigue mostrando la foto:

- M12 codificación A (4, 5 y 8 polos): hoja de datos Binder 99 0430 14 04
  (coordenadas X/Y de los contactos) y la tabla de codificación M12.
- Amphenol AT, y Deutsch DT por ser intercambiables (4, 6, 8 y 12 vías):
  vistas traseras numeradas de los planos AT04-4P, AT04-6P, AT04-08PA y
  AT04-12PA; la cara de contacto es su espejo.

Todas las vistas miran la cara de contacto del propio conector, con la
traba o la llave arriba. La hembra es el espejo del macho.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

MALE = "male"
FEMALE = "female"


@dataclass(frozen=True)
class Pinout:
    shape: str              # "m12" | "dt"
    ways: int
    pins: dict              # nombre -> (x, y) en mm, y hacia abajo
    half: tuple = (0.0, 0.0)   # semiancho y semialto del contorno (mm)


def _m12_male(ways: int) -> dict | None:
    """Macho codificación A, llave arriba: 1 arriba a la derecha y en
    sentido antihorario; el último al centro en 5 y 8 polos."""
    r = 2.5                                  # radio de los contactos (mm)
    if ways in (4, 5):
        ang = {"1": -45, "2": -135, "3": 135, "4": 45}
    elif ways == 8:
        step = 360 / 7
        ang = {str(k + 1): -90 + step / 2 - k * step for k in range(7)}
    else:
        return None
    out = {n: (r * math.cos(math.radians(a)), r * math.sin(math.radians(a)))
           for n, a in ang.items()}
    if ways in (5, 8):
        out[str(ways)] = (0.0, 0.0)
    return out


def _dt_male(ways: int) -> dict | None:
    """Receptáculo (pines), cara de contacto con la traba arriba."""
    if ways == 4:
        xs, ys = 4.6, 2.2
        return {"1": (xs, -ys), "2": (xs, ys), "3": (-xs, ys),
                "4": (-xs, -ys)}
    if ways == 6:
        return {"1": (4.6, -4.4), "2": (4.6, 0.0), "3": (4.6, 4.4),
                "4": (-4.6, 4.4), "5": (-4.6, 0.0), "6": (-4.6, -4.4)}
    cols = {8: (-7.1, -2.7, 2.7, 7.1),
            12: (-11.1, -6.6, -2.2, 2.2, 6.6, 11.1)}.get(ways)
    if cols is None:
        return None
    n = len(cols)
    out = {str(k + 1): (x, -4.5) for k, x in enumerate(cols)}
    out.update({str(n + k + 1): (x, 4.5)
                for k, x in enumerate(reversed(cols))})
    return out


# semiancho y semialto de la cara (mm), de los planos AT
_DT_HALF = {4: (10.4, 8.3), 6: (10.4, 10.6), 8: (13.6, 11.8),
            12: (17.1, 11.1)}


def layout(interface: str, gender: str, ways: int,
           names: list[str]) -> Pinout | None:
    """La cara comprobada para esta interfaz (``M12-A-4``, ``DT-8A``,
    ``AT-12A``…) o None. Los nombres de los pines tienen que coincidir con
    los de la disposición: si no, no se adivina."""
    iface = (interface or "").upper()
    parts = iface.split("-")
    pins = half = None
    shape = ""
    if parts[0] == "M12" and len(parts) >= 3 and parts[1] == "A":
        pins, shape, half = _m12_male(ways), "m12", (4.6, 4.6)
    elif parts[0] in ("DT", "AT") and len(parts) >= 2:
        pins, shape, half = _dt_male(ways), "dt", _DT_HALF.get(ways)
    if pins is None or gender not in (MALE, FEMALE):
        return None
    if sorted(names, key=str) != sorted(pins, key=str):
        return None
    if gender == FEMALE:                     # espejo del macho
        pins = {n: (-x, y) for n, (x, y) in pins.items()}
    return Pinout(shape, ways, pins, half)


def draw(p: QPainter, area: QRectF, po: Pinout, gender: str,
         ink: QColor = QColor("#111111"),
         paper: QColor = QColor("#ffffff")) -> None:
    """Dibuja la cara en ``area`` (fondo blanco, línea negra, número junto a
    cada pin). Macho: puntos llenos; hembra: alojamientos huecos."""
    hw, hh = po.half
    # lugar para los números alrededor (mm)
    margin = 2.2 if po.shape == "m12" else 4.2
    k = min(area.width() / (2 * (hw + margin)),
            area.height() / (2 * (hh + margin)))
    c = area.center()
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.fillRect(area, paper)
    p.translate(c)
    pen = QPen(ink, max(1.0, 0.35 * k))
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if po.shape == "m12":
        p.drawEllipse(QPointF(0, 0), hw * k, hh * k)
        # llave arriba
        p.drawArc(QRectF(-0.8 * k, -hh * k - 0.2 * k, 1.6 * k, 1.8 * k),
                  0, -180 * 16)
    else:
        rad = min(hw, hh) * 0.35 * k
        p.drawRoundedRect(QRectF(-hw * k, -hh * k, 2 * hw * k, 2 * hh * k),
                          rad, rad)
        if po.ways in (4, 6):                 # traba arriba
            p.drawRect(QRectF(-4.5 * k, -(hh + 2.6) * k, 9 * k, 2.6 * k))
        else:                                 # trabas a los costados
            for s in (-1, 1):
                x0 = s * hw * k
                p.drawRect(QRectF(min(x0, x0 + s * 2.2 * k), -3 * k,
                                  2.2 * k, 6 * k))
            p.drawRect(QRectF(-3 * k, hh * k, 6 * k, 1.6 * k))
    dot = (0.55 if po.shape == "m12" else 1.25) * k
    f = QFont()
    f.setPixelSize(max(8, int(round((1.25 if po.shape == "m12" else 2.4)
                                    * k))))
    p.setFont(f)
    fm = QFontMetricsF(f)
    for name, (x, y) in po.pins.items():
        q = QPointF(x * k, y * k)
        if gender == MALE:
            p.setBrush(ink)
            p.drawEllipse(q, dot, dot)
        else:
            p.setBrush(paper)
            p.drawEllipse(q, dot, dot)
            p.setBrush(ink)
            p.drawEllipse(q, dot * 0.35, dot * 0.35)
        # número hacia afuera del centro (al centro: abajo a la derecha)
        d = math.hypot(x, y)
        if po.shape == "dt" and po.ways in (4, 6):
            ux, uy = (1.0 if x > 0 else -1.0), 0.0     # a los costados
        elif po.shape == "dt":
            ux, uy = 0.0, (-1.0 if y < 0 else 1.0)     # arriba y abajo
        else:
            ux, uy = (x / d, y / d) if d > 0.1 else (0.75, 0.75)
        if po.shape == "m12" and d > 0.1:
            # como en las tablas M12: el número por fuera del círculo
            rr = hw * k + fm.height() * 0.55
            t = QPointF(ux * rr, uy * rr)
        else:
            gap = dot + fm.height() * (0.5 if po.shape == "m12" else 0.62)
            t = QPointF(q.x() + ux * gap, q.y() + uy * gap)
        w = fm.horizontalAdvance(name)
        p.drawText(QRectF(t.x() - w / 2 - 1, t.y() - fm.height() / 2,
                          w + 2, fm.height()), Qt.AlignCenter, name)
    p.restore()


__all__ = ["FEMALE", "MALE", "Pinout", "draw", "layout"]
