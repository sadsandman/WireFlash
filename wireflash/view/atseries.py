"""Amphenol serie AT: dibujo propio de cada conector, de lado y de frente.

Las cotas están en milímetros, medidas en los planos y modelos del
fabricante. De lado: el frente en x = 0, la parte de atrás en x = largo y
la y hacia arriba (la traba queda arriba). ``axis`` es la altura del centro
de los pines: ahí pasa el cable, y ahí coinciden los dos al enchufarse.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF)

from .connface import FEMALE, MALE, FaceSpec

GRAY = QColor("#a3a7a9")           # termoplástico gris de la serie AT
SEAL = QColor("#cf352c")           # silicona roja de los sellos
INK = QColor("#26292b")
GOLD = QColor("#d9ad3c")


@dataclass(frozen=True)
class Receptacle:
    """Macho (AT04): boca que recibe al enchufe y cuerpo trasero."""
    length: float
    mouth: tuple        # x0, x1, abajo, arriba
    body: tuple         # abajo, arriba
    crease: float       # y donde empieza el redondeo de las esquinas
    rail: tuple         # x hasta donde llega el riel de abajo, y
    loop: tuple = ()    # asa de la traba: x1, arriba, abajo del frente
    axis: float = 0.0   # altura de los pines

    @property
    def reach(self) -> tuple:
        """(abajo, arriba) de todo el dibujo, desde el eje de los pines."""
        low = min(self.mouth[2], self.rail[1]) - 0.5
        high = max(self.mouth[3], self.loop[1] if self.loop else 0.0)
        return low - self.axis, high - self.axis


@dataclass(frozen=True)
class Plug:
    """Hembra (AT06): sello rojo al frente, cuerpo y palanca."""
    length: float
    seal: float         # semialto de los aros del sello
    middle: float       # altura del centro del sello
    body: tuple         # abajo, arriba
    crease: float
    top: float = 0.0    # punta de la palanca (0 = palancas a los lados)
    low: float = 0.0    # llave de abajo, si sobresale
    axis: float = 0.0   # altura de los pines

    @property
    def reach(self) -> tuple:
        """(abajo, arriba) de todo el dibujo, desde el eje de los pines."""
        return (min(self.middle - self.seal, self.low) - self.axis,
                max(self.middle + self.seal, self.top) - self.axis)


RECEPTACLES = {
    2: Receptacle(43.4, (2.0, 21.1, -6.8, 6.8), (-4.5, 5.0), 2.6,
                  (39.3, -6.8), (14.5, 10.2, 7.1), 1.0),
    3: Receptacle(43.2, (3.4, 20.8, -10.7, 9.1), (-8.3, 6.8), 6.9,
                  (39.1, -9.6), (15.1, 13.7, 11.7), 0.5),
    4: Receptacle(46.0, (1.8, 21.1, -8.3, 8.3), (-6.2, 6.9), 2.8,
                  (39.2, -8.3), (14.4, 11.4, 8.1)),
    6: Receptacle(46.1, (2.0, 21.1, -10.6, 10.6), (-8.6, 9.2), 5.0,
                  (39.4, -10.6), (14.1, 13.7, 10.2)),
    8: Receptacle(45.7, (3.5, 22.2, -11.8, 11.8), (-10.6, 9.1), 4.9,
                  (20.9, -13.3), axis=-0.75),
    12: Receptacle(50.6, (0.0, 25.8, -11.1, 11.1), (-9.1, 9.1), 4.9,
                   (44.0, -11.1)),
}
PLUGS = {
    2: Plug(28.6, 6.5, -1.0, (-6.8, 4.8), 2.6, 11.5),
    3: Plug(28.9, 8.9, -1.3, (-9.9, 7.3), 3.9, 12.7),
    4: Plug(31.6, 7.6, 0.0, (-7.0, 7.0), 2.7, 14.8),
    6: Plug(31.5, 9.6, 0.0, (-9.2, 9.2), 5.0, 15.7),
    8: Plug(31.4, 10.2, 0.0, (-9.9, 9.9), 5.1, low=-10.4),
    12: Plug(31.6, 9.7, 0.0, (-9.1, 9.1), 5.1, low=-11.5),
}


def applies(spec: FaceSpec | None) -> bool:
    """Si hay un dibujo propio para este conector."""
    if spec is None or (spec.category or "").lower() != "at":
        return False
    if spec.gender == MALE:
        return spec.ways in RECEPTACLES
    return spec.gender == FEMALE and spec.ways in PLUGS


def reach(spec: FaceSpec) -> tuple[float, float]:
    """Cuánto ocupa de lado (abajo, arriba) desde el eje del cable."""
    return (RECEPTACLES if spec.gender == MALE else PLUGS)[spec.ways].reach


# ---------------------------------------------------------------- pintura
def _mix(a: QColor, b: str, t: float) -> QColor:
    c = QColor(b)
    return QColor(*(round(x + (y - x) * t) for x, y in (
        (a.red(), c.red()), (a.green(), c.green()), (a.blue(), c.blue()))))


def _edge(c: QColor, w: float = 0.4) -> QPen:
    e = _mix(c, "#000000", 0.55)
    e.setAlpha(170)
    return QPen(e, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _boxy(c: QColor, y0: float, y1: float, round_: float) -> QBrush:
    """Caja de esquinas redondeadas entre y0 (abajo) e y1 (arriba): el
    costado es plano y sólo las esquinas toman luz o sombra."""
    h = max(y1 - y0, 0.1)
    k = min(max(round_ / h, 0.04), 0.45)
    g = QLinearGradient(QPointF(0, -y1), QPointF(0, -y0))
    g.setColorAt(0.0, _mix(c, "#ffffff", 0.15))
    g.setColorAt(k * 0.55, _mix(c, "#ffffff", 0.55))
    g.setColorAt(k, _mix(c, "#ffffff", 0.22))
    g.setColorAt(1 - k, c)
    g.setColorAt(1.0, _mix(c, "#000000", 0.38))
    return QBrush(g)


def _box(p, x0, x1, y0, y1, c=GRAY, round_=1.5, r=0.5) -> None:
    p.setPen(_edge(c))
    p.setBrush(_boxy(c, y0, y1, round_))
    p.drawRoundedRect(QRectF(x0, -y1, x1 - x0, y1 - y0), r, r)


def _line(p, x0, y0, x1, y1, c=GRAY, w=0.3, alpha=95) -> None:
    e = _mix(c, "#000000", 0.5)
    e.setAlpha(alpha)
    p.setPen(QPen(e, w))
    p.drawLine(QPointF(x0, -y0), QPointF(x1, -y1))


def _shape(p, pts, y0, y1, c=GRAY, round_=1.2) -> None:
    """Contorno cerrado. Un punto de 4 valores es una curva: control y
    llegada."""
    path = QPainterPath(QPointF(pts[0][0], -pts[0][1]))
    for q in pts[1:]:
        if len(q) == 4:
            path.quadTo(q[0], -q[1], q[2], -q[3])
        else:
            path.lineTo(q[0], -q[1])
    path.closeSubpath()
    p.setPen(_edge(c))
    p.setBrush(_boxy(c, y0, y1, round_))
    p.drawPath(path)


# ---------------------------------------------------------------- de lado
def draw_side(p: QPainter, spec: FaceSpec, length: float,
              flange: bool) -> tuple:
    """Dibuja el conector de lado, estirado a ``length``. Devuelve dónde va
    el rótulo: (color, x0, x1, alto, y del centro hacia abajo)."""
    male = spec.gender == MALE
    g = (RECEPTACLES if male else PLUGS)[spec.ways]
    k = length / g.length
    p.save()
    p.scale(k, 1.0)
    p.translate(0, g.axis)
    if male:
        x0, x1, hh, y = _receptacle(p, g, spec.ways, flange)
    else:
        x0, x1, hh, y = _plug(p, g, spec.ways)
    p.restore()
    return INK, x0 * k, x1 * k, hh, g.axis - y


def _receptacle(p, g: Receptacle, ways: int, flange: bool) -> tuple:
    x0, x1, y0, y1 = g.mouth
    b0, b1 = g.body
    rail_x, rail_y = g.rail
    L = g.length
    # riel para el clip de montaje, con su rampa
    if ways == 8:
        _shape(p, [(6.7, -13.3), (6.7, -13.8), (11.7, -13.3)], -13.8, -13.3)
        _box(p, x0, rail_x, rail_y, y0 + 0.3, r=0.2)
    else:
        a = x1 + 3.7
        _shape(p, [(a, rail_y), (a, rail_y - 0.5), (a + 5, rail_y)],
               rail_y - 0.5, rail_y)
        _box(p, x1 - 0.5, rail_x, rail_y, b0 + 0.5, r=0.2)
    # cuerpo trasero
    if ways == 2:
        _shape(p, [(x1 - 1, b1), (L, b1), (L, b0), (39.3, b0),
                   (39.3, b0 - 0.3), (x1 - 1, b0 - 0.3)], b0, b1, round_=2.0)
        _line(p, 39.3, b0, 39.3, -1.6)
        _line(p, 39.3, -1.6, L, -1.6)
    else:
        _box(p, x1 - 1, L, b0, b1, round_=min(b1 - g.crease, 4.0))
    for y in ((g.crease, -6.4) if ways == 3 else (g.crease, -g.crease)):
        _line(p, x1, min(y, b1 - 1), L, min(y, b1 - 1))
    if ways == 2 and not flange:             # asoma el sello de los cables
        _box(p, L - 0.35, L + 0.3, -2.0, 4.0, SEAL, r=0.2)
    if ways == 8:
        _mouth_8(p, g)
    elif ways == 12:
        _mouth_12(p, g)
    else:
        _box(p, x0, x1, y0, y1, round_=min(y1 - g.crease, 4.5), r=0.7)
        for y in ((0.0, -7.7) if ways == 3 else (g.crease, -g.crease)):
            _line(p, x0, y, x1, y)
        # asa donde engancha la palanca del enchufe
        lx, top, low = g.loop
        base = y1 - 0.1
        _shape(p, [(0.6, top), (lx - 0.4, top), (lx, top - 0.5), (lx, base),
                   (x0 + 0.2, base), (x0, low - 0.9 if ways != 3 else 8.2),
                   (0.0, low), (0.0, top - 0.6)], base, top)
        _line(p, 0, top - 1.5, lx, top - 1.5)
        _line(p, x0, base, lx, base, alpha=150)
    if flange:
        h = max(y1, -y0) * 1.35
        _box(p, L - 3, L, -h, h, round_=2.0)
    if ways in (8, 12):
        return x1 + 1.5, L - 2.5, 7.5, (b0 + b1) / 2
    return x0 + 1.5, x1 - 1.2, min(8.5, (y1 - y0) * 0.55), (
        (y0 + y1) / 2 if ways != 3 else -2.0)


def _mouth_8(p, g: Receptacle) -> None:
    """Placa, boca y el clip que abraza el costado."""
    _box(p, 3.5, 16.2, -11.8, 11.8, _mix(GRAY, "#000000", 0.08), 2.0)
    _box(p, 17.0, 22.2, -11.8, 11.8, round_=2.0)
    _box(p, 15.6, 17.2, -10.3, 10.3, _mix(GRAY, "#000000", 0.22), 2.0, 0.1)
    for x0, x1 in ((3.5, 15.8), (17.0, 22.2)):
        for y in (11.2, -11.2):
            _line(p, x0, y, x1, y)
    _box(p, 0.0, 17.0, -6.3, 4.8, round_=1.2, r=0.6)
    _line(p, 0.9, -6.3, 0.9, 4.8)


def _mouth_12(p, g: Receptacle) -> None:
    """Boca con la ranura del costado y el clip de la traba."""
    _box(p, 0.0, 25.8, -11.1, 11.1, round_=2.6, r=0.8)
    for y in (8.5, -8.5):
        _line(p, 0, y, 25.8, y)
    _box(p, 0.0, 5.4, -4.0, 4.0, _mix(GRAY, "#000000", 0.45), 0.6, 0.1)
    _box(p, 4.8, 18.9, -5.1, 5.1, _mix(GRAY, "#ffffff", 0.1), 1.2)
    for y in (3.9, -3.9):
        _line(p, 4.8, y, 18.9, y)


def _plug(p, g: Plug, ways: int) -> tuple:
    b0, b1 = g.body
    L = g.length
    # frente y sello: base en cuña y dos aros
    s, m = g.seal, g.middle
    _shape(p, [(0, m + s - 1.3), (1.5, m + s - 0.6), (5, m + s - 0.5),
               (5, m - s + 0.5), (1.5, m - s + 0.6), (0, m - s + 1.3)],
           m - s + 0.5, m + s - 0.5, SEAL, 2.0)
    for x in (2.2, 3.25):
        _box(p, x, x + 0.75, m - s, m + s, SEAL, 2.0, 0.35)
    if ways == 2:
        _shape(p, [(16, 4.2), (24.6, 4.2), (24.6, 4.0), (L, 4.0), (L, -4.0),
                   (24.6, -4.0), (24.6, -5.5), (16, -5.5)], -5.5, 4.2)
        _line(p, 24.6, -4.0, 24.6, 4.0)
        _box(p, 4.5, 16.8, b0, b1, round_=2.5)
    elif ways == 3:
        _shape(p, [(15, 9.1), (26.4, 9.1), (L, 6.6), (L, -8.8), (15, -8.8)],
               -8.8, 9.1, round_=3.0)
        _line(p, 15.9, 6.3, L, 6.3)
        _line(p, 15.9, -6.9, L, -6.9)
        _box(p, 4.5, 15.9, b0, b1, round_=2.5)
    else:
        _box(p, 4.5, L, b0, b1, round_=b1 - g.crease)
    end = {2: 16.8, 3: 15.9}.get(ways, L)
    for y in ((0.2, -7.5) if ways == 3 else (
            (1.6, -3.6) if ways == 2 else (g.crease, -g.crease))):
        _line(p, 4.5, y, end, y)
    if ways == 8:
        return _levers_8(p)
    if ways == 12:
        return _levers_12(p)
    _lever_top(p, g, ways)
    hh = min(8.5, (b1 - b0) * 0.55)
    return 5.5, (L - 1.5 if ways in (4, 6) else L - 2.0), hh, (
        (b0 + b1) / 2 if ways != 3 else -2.0)


def _lever_top(p, g: Plug, ways: int) -> None:
    """Palanca curva de la traba, con sus guías."""
    b1, top = g.body[1], g.top
    if ways == 3:
        _box(p, 6.3, 15.9, 7.2, 10.8, round_=0.8, r=0.3)
        _shape(p, [(13.2, 10.8), (15.1, 11.9), (16.4, 11.9), (16.4, 10.6),
                   (18.2, 10.6), (23.4, top - 0.1), (25.4, top, 25.4, 11.7),
                   (25.4, 9.1), (13.2, 9.1)], 9.1, top)
        for x in (20.2, 21.2, 22.2, 23.2, 24.2):
            _line(p, x, 9.6, x, 10.6 + (x - 18.2) * 0.36, alpha=120)
        return
    # tope de la palanca y hombro de atrás
    if ways == 2:
        arm, knee, tip, back = 7.9, (18.9, 8.3), (25.4, 27.4), 23.2
        post = [(23.2, b1), (23.2, 6.2), (25.1, 8.8), (25.6, 9.0),
                (27.6, 9.0), (28.4, 9.0, 28.4, 8.2), (28.4, 3.9)]
        stop = (16.8, 21.0, 6.8)
    elif ways == 4:
        arm, knee, tip, back = 10.3, (19.3, 10.3), (27.9, 29.2), 26.1
        post = [(26.1, 7.0), (26.1, 8.7), (27.6, 11.3), (28.2, 11.6),
                (30.2, 11.6), (31.1, 11.6, 31.1, 10.6), (31.1, 7.0)]
        stop = (17.2, 22.3, 8.7)
    else:
        arm, knee, tip, back = 12.3, (20.1, 12.3), (27.5, 28.9), 26.0
        post = [(26.0, 9.2), (26.0, 11.0), (27.8, 13.6), (28.4, 13.8),
                (30.4, 13.8), (31.0, 13.8, 31.0, 13.2), (31.0, 9.2)]
        stop = (16.9, 22.0, 11.1)
    x0 = 6.0
    under = b1 + (arm - b1) * 0.45
    # brazo: nace del cuerpo, corre paralelo y termina en el pulsador
    _shape(p, [(x0, b1), (x0 + 0.1, arm, x0 + 2.4, arm), knee,
               (tip[0], top - 0.1), (tip[1], top, tip[1], top - 1.2),
               (tip[1], arm - 0.4), (back - 1, under), (x0 + 2.2, under),
               (x0 + 1.7, under, x0 + 1.7, b1)], under, top)
    for i in range(6):                       # estrías del pulsador
        x = tip[0] - 0.8 - i * 1.0
        if x < knee[0] + 1.0:
            break
        yk = knee[1] + (x - knee[0]) * (top - knee[1]) / (tip[0] - knee[0])
        _line(p, x, yk - 0.2, x, yk - 1.5, alpha=130)
    _box(p, stop[0], stop[1], b1 - 0.1, stop[2], round_=0.5, r=0.4)
    _shape(p, post, b1, post[3][1])


def _levers_8(p) -> tuple:
    for y in (3.2, -4.1):                    # guías a los lados
        _box(p, 6.0, 31.2, y, y + 0.9, round_=0.3, r=0.1)
    _box(p, 6.0, 14.6, -10.4, -7.5, round_=1.0, r=0.3)    # llave
    _box(p, 5.6, 27.8, -2.5, 2.5, _mix(GRAY, "#ffffff", 0.12), 0.8, 0.5)
    _line(p, 8.8, -2.5, 8.8, 2.5)
    _box(p, 12.4, 16.2, -1.4, 1.4, _mix(GRAY, "#000000", 0.4), 0.4, 0.2)
    for i in range(6):
        _line(p, 20.4 + i * 1.05, -2.2, 20.4 + i * 1.05, 2.2, alpha=130)
    return 6.0, 30.0, 4.4, 7.2


def _levers_12(p) -> tuple:
    _box(p, 6.7, 17.1, -9.9, -7.7, round_=0.6, r=0.2)     # llaves
    _box(p, 17.1, 23.4, -11.5, -8.6, round_=0.8, r=0.6)
    for y0, y1 in ((2.4, 3.9), (-3.9, -2.4)):
        _box(p, 13.7, 15.3, y0, y1, round_=0.4, r=0.2)
        _box(p, 16.9, 22.1, y0, y1, round_=0.4, r=0.3)
    _box(p, 5.8, 29.3, -2.5, 2.5, _mix(GRAY, "#ffffff", 0.12), 0.8, 0.5)
    _line(p, 8.8, -2.5, 8.8, 2.5)
    for i in range(6):
        _line(p, 21.0 + i * 1.05, -2.2, 21.0 + i * 1.05, 2.2, alpha=130)
    for y in (4.0, -5.5):                    # postes de atrás
        _box(p, 26.6, 31.1, y, y + 1.5, round_=0.4, r=0.3)
    return 6.0, 25.5, 3.6, 6.6


# --------------------------------------------------------------- de frente
_PINS = {
    2: [(-2.7, 1.0), (2.7, 1.0)],
    3: [(-4.3, 3.0), (4.3, 3.0), (0.0, -4.5)],
    4: [(x, y) for x in (-4.6, 4.6) for y in (2.2, -2.2)],
    6: [(x, y) for x in (-4.6, 4.6) for y in (4.4, 0.0, -4.4)],
    8: [(x, y) for y in (4.5, -4.5) for x in (-7.1, -2.7, 2.7, 7.1)],
    12: [(x, y) for y in (4.5, -4.5)
         for x in (-11.1, -6.6, -2.2, 2.2, 6.6, 11.1)],
}
# semiancho, semialto y radio de las esquinas de la cara
_FACE_M = {2: (8.5, 6.8, 3.6), 3: (10.5, 9.2, 4.0), 4: (10.4, 8.3, 4.2),
           6: (10.4, 10.6, 4.6), 8: (13.6, 11.8, 1.4), 12: (17.1, 11.1, 3.2)}
_FACE_F = {2: (8.3, 6.5, 3.2), 3: (9.8, 8.5, 4.0), 4: (9.8, 7.7, 4.0),
           6: (9.8, 9.7, 4.2), 8: (12.7, 10.2, 4.2), 12: (16.4, 9.8, 4.2)}
MM = 0.14               # radio de la cara por milímetro


def face_rect(spec: FaceSpec, r: float) -> QRectF:
    """Lo que ocupa la cara con sus trabas."""
    male = spec.gender == MALE
    w, h, _ = (_FACE_M if male else _FACE_F)[spec.ways]
    up = h
    if spec.ways == 8:
        w = 18.4
    elif spec.ways == 12:
        w = 20.2 if male else 22.5
    else:
        up = h + (3.4 if male else 5.0)
    k = r * MM
    return QRectF(-w * k, -up * k, 2 * w * k, (up + (h + 1.5 if spec.ways == 3 else h)) * k)


def _outline(ways: int, w: float, h: float, rad: float) -> QPainterPath:
    path = QPainterPath()
    if ways != 3:
        path.addRoundedRect(QRectF(-w, -h, 2 * w, 2 * h), rad, rad)
        return path
    # tres vías: lo que queda a (w - 4,3) del triángulo de los pines
    out = QPolygonF()
    for a in range(0, 360, 4):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        x, y = max(_PINS[3], key=lambda q: q[0] * c - q[1] * s)
        out.append(QPointF(x + (w - 4.3) * c, -y + (w - 4.3) * s))
    path.addPolygon(out)
    path.closeSubpath()
    return path


def draw_face(p: QPainter, r: float, spec: FaceSpec) -> None:
    """La cara que encaja, centrada en el origen, con la traba arriba."""
    male, n = spec.gender == MALE, spec.ways
    w, h, rad = (_FACE_M if male else _FACE_F)[n]
    p.save()
    p.scale(r * MM, r * MM)
    dark = _mix(GRAY, "#000000", 0.6)
    if n in (8, 12):
        _side_latches(p, male, n)
    elif male:                               # asa
        _box(p, -5.0, 5.0, h - 1.0, h + 3.4, r=1.2)
        _box(p, -3.6, 3.6, h - 1.0, h + 1.7, dark, 0.5, 0.2)
    else:                                    # palanca y sus guías
        for x in (-5.4, 4.0):
            _box(p, x, x + 1.4, h - 1.0, h + 3.2, r=0.2)
        _box(p, -2.5, 2.5, h - 1.0, h + 5.0, r=0.4)
        _line(p, -2.5, h + 2.4, 2.5, h + 2.4)
    first = GRAY if male else SEAL
    p.setPen(_edge(first))
    p.setBrush(_boxy(first, -h, h, rad))
    p.drawPath(_outline(n, w, h, rad))
    if male:
        # boca oscura por dentro, con los pines dorados al fondo
        iw, ih = {8: (12.2, 10.0), 12: (16.0, 9.2)}.get(n, (w - 1.3, h - 1.2))
        ir = 4.0 if n in (8, 12) else max(rad - 0.9, 1.0)
        p.setPen(_edge(dark))
        p.setBrush(_mix(GRAY, "#000000", 0.5))
        p.drawPath(_outline(n, iw, ih, ir))
        p.setBrush(_mix(GRAY, "#000000", 0.3))
        p.drawPath(_outline(n, iw - 1.7, ih - 1.7, max(ir - 1.0, 0.8)))
    else:
        p.setBrush(_boxy(GRAY, -h, h, rad))
        p.setPen(_edge(GRAY))
        p.drawPath(_outline(n, w - 1.3, h - 1.3, max(rad - 0.9, 1.0)))
        p.setBrush(_mix(GRAY, "#000000", 0.18))
        p.drawPath(_outline(n, w - 2.6, h - 2.6, max(rad - 1.6, 0.8)))
    for x, y in _PINS[n]:
        c = QPointF(x, -y)
        if male:
            p.setPen(_edge(GOLD, 0.3))
            p.setBrush(GOLD)
            p.drawEllipse(c, 0.95, 0.95)
            p.setPen(Qt.NoPen)
            p.setBrush(_mix(GOLD, "#ffffff", 0.6))
            p.drawEllipse(c + QPointF(-0.25, -0.3), 0.32, 0.32)
        else:
            p.setPen(_edge(GRAY, 0.35))
            p.setBrush(_mix(GRAY, "#ffffff", 0.25))
            p.drawEllipse(c, 1.75, 1.75)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#17191a"))
            p.drawEllipse(c, 0.95, 0.95)
    p.restore()


def _side_latches(p, male: bool, n: int) -> None:
    """Trabas a los dos lados de los de 8 y 12 vías."""
    for s in (-1, 1):
        def bar(x0, x1, y0, y1, c=GRAY, r=0.5, s=s):
            a, b = sorted((s * x0, s * x1))
            _box(p, a, b, y0, y1, c, 1.0, r)
        if male and n == 8:
            bar(12.5, 18.2, -11.8, 11.8, r=1.2)
            bar(14.5, 17.2, -4.4, 4.4, _mix(GRAY, "#000000", 0.5), 0.2)
        elif male:
            bar(16.0, 20.2, -5.1, 5.1, r=1.0)
            bar(16.0, 19.2, -3.4, 3.4, _mix(GRAY, "#000000", 0.5), 0.2)
        else:
            x, guide = (18.4, 15.6) if n == 8 else (22.5, 20.2)
            inner = 11.5 if n == 8 else 15.5
            for y in ((3.2, -4.1) if n == 8 else (4.0, -5.5)):
                bar(inner, guide, y, y + (0.9 if n == 8 else 1.5), r=0.2)
            bar(inner, x, -2.5, 2.5)


__all__ = ["applies", "draw_face", "draw_side", "face_rect", "reach"]
