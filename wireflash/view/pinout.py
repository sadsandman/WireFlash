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
- M12 codificación B (4 y 5 polos): catálogo Binder serie 715, «contact
  arrangements male insert (mating side)», llave a 45° de la vertical.
- M12 codificación D (4 polos): hoja de datos Binder 99 3725 810 04
  (coordenadas X/Y, llave a 61,5° de la vertical).
- M12 codificación X (8 polos): hoja de datos Binder 99 3787 810 08 y
  catálogo serie 825 (coordenadas X/Y de macho y hembra).
- M8 (3 y 4 polos): catálogo Binder serie 718, macho y hembra del lado de
  enchufe. El de 3 polos se numera 1, 3 y 4.
- 7/8" (3, 4 y 5 polos): plano FineCables MINI-C03/C04/C05MST, macho de
  frente con la llave abajo.

Las posiciones sin tabla de coordenadas en el plano (M12-B, M8, 7/8") son
proporcionales al dibujo: sirven para el número y el orden, no para medir.

Todas las vistas miran la cara de contacto del propio conector, en la
orientación del plano (``key``: ángulo de la llave, en grados, 0 = derecha
y en sentido horario; None si el plano no la marca). La hembra es el
espejo del macho.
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
    shape: str              # "m12" (redondo) | "dt"
    ways: int
    pins: dict              # nombre -> (x, y) en mm, y hacia abajo
    half: tuple = (0.0, 0.0)   # semiancho y semialto del contorno (mm)
    key: float | None = -90.0  # ángulo de la llave (redondos)
    cross: bool = False        # blindaje en cruz (M12-X)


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


def _round_male(fam: str, code: str, ways: int):
    """(pines, semieje, llave, cruz) de los redondos comprobados, macho del
    lado de enchufe; None si no hay plano."""
    if fam == "M12" and code == "B" and ways in (4, 5):
        pins = {"1": (2.5, 0.0), "2": (0.0, -2.5), "3": (-2.5, 0.0),
                "4": (0.0, 2.5)}
        if ways == 5:
            pins["5"] = (0.0, 0.0)
        return pins, 4.6, -45.0, False
    if fam == "M12" and code == "D" and ways == 4:
        return ({"1": (2.5, 0.0), "2": (0.0, -2.5), "3": (-2.5, 0.0),
                 "4": (0.0, 2.5)}, 4.6, -151.5, False)
    if fam == "M12" and code == "X" and ways == 8:
        # tabla del plano con Y hacia arriba: aquí y hacia abajo
        xy = {"1": (1.4, -2.8), "2": (2.8, -1.4), "3": (2.8, 1.4),
              "4": (1.4, 2.8), "5": (-1.4, 2.8), "6": (-2.8, 1.4),
              "7": (-2.8, -1.4), "8": (-1.4, -2.8)}
        return ({n: (x, -y) for n, (x, y) in xy.items()}, 4.6, None, True)
    if fam == "M8" and code == "A" and ways == 3:
        return ({"4": (0.0, -2.5), "1": (-2.5, 0.0), "3": (2.5, 0.0)},
                4.0, None, False)
    if fam == "M8" and code == "A" and ways == 4:
        return ({"2": (-1.55, -2.05), "4": (1.55, -2.05),
                 "1": (-2.4, 1.5), "3": (2.4, 1.5)}, 4.0, None, False)
    if fam == "7/8":
        if ways == 3:
            pins = {"3": (-4.1, -3.0), "2": (4.1, -3.0), "1": (0.0, 1.5)}
        elif ways == 4:
            pins = {"3": (-3.6, -3.9), "2": (3.6, -3.9),
                    "4": (-3.6, 0.8), "1": (3.6, 0.8)}
        elif ways == 5:
            pins = {"3": (0.0, -5.9), "4": (-3.6, -3.2), "2": (3.6, -3.2),
                    "5": (-3.6, 1.1), "1": (3.6, 1.1)}
        else:
            return None
        return pins, 9.0, 90.0, False
    return None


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
    key, cross = -90.0, False
    if parts[0] == "M12" and len(parts) >= 3 and parts[1] == "A":
        pins, shape, half = _m12_male(ways), "m12", (4.6, 4.6)
    elif parts[0] in ("DT", "AT") and len(parts) >= 2:
        pins, shape, half = _dt_male(ways), "dt", _DT_HALF.get(ways)
    elif parts[0] in ("M12", "M8", "7/8"):
        code = parts[1] if parts[0] != "7/8" and len(parts) >= 3 else ""
        got = _round_male(parts[0], code, ways)
        if got is not None:
            pins, r, key, cross = got
            shape, half = "m12", (r, r)
    if pins is None or gender not in (MALE, FEMALE):
        return None
    if sorted(names, key=str) != sorted(pins, key=str):
        return None
    if gender == FEMALE:                     # espejo del macho
        pins = {n: (-x, y) for n, (x, y) in pins.items()}
        if key is not None:
            key = 180.0 - key
    return Pinout(shape, ways, pins, half, key, cross)


def draw(p: QPainter, area: QRectF, po: Pinout, gender: str,
         ink: QColor = QColor("#111111"),
         paper: QColor = QColor("#ffffff")) -> None:
    """Dibuja la cara en ``area`` (fondo blanco, línea negra, número junto a
    cada pin). Macho: puntos llenos; hembra: alojamientos huecos."""
    hw, hh = po.half
    # lugar para los números alrededor (mm)
    rnd = po.shape == "m12"
    u = hw / 4.6 if rnd else 1.0        # escala de los redondos (M12 = 1)
    margin = 2.2 * u if rnd else 4.2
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
        if po.key is not None:
            # llave: una muesca en el borde, en el ángulo del plano
            p.save()
            p.rotate(po.key + 90)
            p.drawArc(QRectF(-0.8 * u * k, -hh * k - 0.2 * u * k,
                             1.6 * u * k, 1.8 * u * k), 0, -180 * 16)
            p.restore()
        if po.cross:
            # blindaje en cruz entre los pares
            for a, b in (((-hw, 0), (hw, 0)), ((0, -hh), (0, hh))):
                p.drawLine(QPointF(a[0] * 0.8 * k, a[1] * 0.8 * k),
                           QPointF(b[0] * 0.8 * k, b[1] * 0.8 * k))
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
    dot = (0.55 * u if rnd else 1.25) * k
    f = QFont()
    f.setPixelSize(max(8, int(round((1.25 * u if rnd else 2.4) * k))))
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
