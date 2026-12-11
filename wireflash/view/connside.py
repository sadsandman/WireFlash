"""Conectores vistos de lado, como en los dibujos de instalación: el cuerpo
del conector con su forma real y el cable saliendo por detrás.

Cada familia tiene su dibujo vectorial (Deutsch DT/DTM/DTP/AT y HD, M8/M12
y 7/8", CEE, Harting Han, Neutrik XLR y powerCON, D-Sub, Molex Mini-Fit /
Micro-Fit / KK, JST, Phoenix COMBICON, TE Superseal, Aptiv Weather Pack,
Anderson Powerpole, terminales y empalmes) y dos versiones: la del **cable**
(capucha, barril, carcasa con su traba) y la del **equipo** (base con brida,
conector de chasis, cabezal).

Se usan en el modo Sistema y en los iconos de las listas, donde importa qué
conector va con cuál. El detalle de cada pin queda en el modo Diagrama, con
la cara del conector (``connface``).

Coordenadas locales: el frente (la cara que encaja con la pareja) en x = 0
y la parte de atrás (cable o pared del equipo) en x = largo; el cuerpo
centrado en y = 0. ``draw_side`` lo ubica y lo gira donde haga falta.
"""

from __future__ import annotations

import math
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF,
                           QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap)

from .connface import CIRCULAR, FEMALE, MALE, FaceSpec

CABLE = "cable"
DEVICE = "device"

SEAL = QColor("#d35230")          # sello trasero naranja (Deutsch)
PLACEHOLDER = QColor("#ff6f00")
PLACEHOLDER_LEN = 24.0


# ---------------------------------------------------------------- familia
def family(spec: FaceSpec, pn: str) -> str:
    """Familia de dibujo, por categoría de la librería y, si falta, por
    número de parte."""
    cat = (spec.category or "").lower()
    maker = (spec.maker or "").lower()
    desc = (spec.description or "").lower()
    u = (pn or "").upper()
    if cat.startswith("hd") or u.startswith(("HD10", "HD16", "HDP")):
        return "hd"
    if cat in ("dt", "dtm", "dtp", "at") or spec.family == "deutsch" \
            or u.startswith(("AT0", "ATM0", "ATP0")):
        return "deutsch"
    if cat.startswith("han") or "harting" in maker:
        return "han"
    if cat == "powercon" or u.startswith(("NAC", "NAJ")):
        return "powercon"
    if cat == "xlr" or re.match(r"NC\d", u):
        return "xlr"
    if cat in ("m8", "m12") or cat.startswith("7-8") or spec.family == "m12" \
            or u.startswith(("7/8", "M23", "M16")):
        return "m12"
    if "60309" in cat or spec.family == "cee":
        return "cee"
    if cat == "d-sub" or spec.family == "dsub":
        return "dsub"
    if cat.startswith("superseal"):
        return "superseal"
    if cat.startswith("weather pack") or cat.startswith("metri-pack"):
        return "weatherpack"
    if cat == "powerpole":
        return "powerpole"
    if cat.startswith("combicon") or "phoenix" in maker:
        return "mstb"
    if cat in ("mini-fit jr.", "micro-fit 3.0", "kk 254") or "molex" in maker \
            or "jst" in maker:
        return "housing"
    if cat == "terminal" or "terminal de" in desc:
        return "terminal"
    if cat == "splice" or "empalme" in desc:
        return "splice"
    if spec.shape == CIRCULAR:
        return "m12"
    return ""


_SHORT_CAT = {"mini-fit jr.": "MF", "micro-fit 3.0": "μF", "kk 254": "KK",
              "superseal 1.5": "SS", "weather pack": "WP"}


def short_label(spec: FaceSpec, pn: str) -> str:
    """Rótulo corto del cuerpo: D3-M, Han 6E-F, XLR3-M, MF 4, M12-8F…"""
    u = (pn or "").upper()
    if u.startswith("PNL-"):            # conector de panel: misma familia
        u = u[4:]
    g = {MALE: "M", FEMALE: "F"}.get(spec.gender, "")
    gs = f"-{g}" if g else ""
    fam = family(spec, pn)
    n = spec.ways
    cat = (spec.category or "").lower()
    if fam == "deutsch":
        pre = "D"
        for k, v in (("DTM", "DM"), ("DTP", "DP"), ("ATM", "AM"),
                     ("ATP", "AP"), ("AT", "A")):
            if u.startswith(k):
                pre = v
                break
        return f"{pre}{n}{gs}"
    if fam == "hd":
        m = re.match(r"(HDP?\d+)", u)
        return f"{m.group(1) if m else 'HD'}-{n}{g}"
    if fam == "m12":
        head = "7/8" if u.startswith("7/8") else (u.split("-")[0] or "M12")
        return f"{head}-{n}{g}"
    if fam == "cee":
        amp = next((t for t in u.split("-") if t.endswith("A")), "")
        return f"CEE {amp}".strip()
    if fam == "han":
        m = re.search(r"han\s*(\d+\s*[a-z]+)", spec.description or "", re.I)
        size = m.group(1).replace(" ", "").upper() if m else str(n)
        return f"Han {size}{gs}"
    if fam == "xlr":
        return f"XLR{n}{gs}"
    if fam == "powercon":
        return "powerCON"
    if fam == "dsub":
        return pn if len(pn) <= 7 else pn[:7]
    if fam == "mstb":
        return f"MSTB {n}"
    if fam == "powerpole":
        return "PP"
    if fam == "terminal":
        m = re.search(r"M\d+", u)
        return m.group(0) if m else "Term."
    if fam == "splice":
        return "Splice"
    if cat in _SHORT_CAT:
        return f"{_SHORT_CAT[cat]} {n}"
    if fam == "housing" and spec.category:
        return f"{spec.category.split()[0]} {n}"
    if spec.category and len(spec.category) <= 8 \
            and spec.category.lower() not in ("general", "auxiliar"):
        return f"{spec.category} {n}"
    return pn if len(pn) <= 9 else pn[:8] + "…"


def dims(spec: FaceSpec | None, pn: str, role: str = CABLE,
         placeholder: bool = False) -> tuple[float, float]:
    """(largo, alto) del dibujo, en unidades de escena (~1 mm)."""
    if placeholder or spec is None:
        return PLACEHOLDER_LEN, 16.0
    fam = family(spec, pn)
    n = max(1, spec.ways)
    dev = role == DEVICE
    if fam == "deutsch":
        h = 12.0 + min(10.0, 1.4 * n) if n > 2 else 13.0
        return (30.0 if spec.gender != FEMALE else 26.0), h
    if fam == "hd":
        return 34.0, 20.0
    if fam == "m12":
        return (22.0 if dev else 36.0), (16.0 if n <= 8 else 19.0)
    if fam == "cee":
        return (26.0 if dev else 44.0), 28.0
    if fam == "han":
        h = min(38.0, 24.0 + n * 0.6)
        return (20.0 if dev else 42.0), h
    if fam in ("xlr", "powercon"):
        return (14.0 if dev else 38.0), 18.0
    if fam == "dsub":
        return (12.0 if dev else 32.0), min(22.0, 12.0 + n * 0.3)
    if fam == "mstb":
        return (16.0 if dev else 20.0), 12.0 + min(6.0, n * 0.4)
    if fam == "superseal":
        return 30.0, 12.0 + min(6.0, n * 0.8)
    if fam == "weatherpack":
        return 30.0, 14.0 + min(6.0, n * 1.2)
    if fam == "powerpole":
        return 26.0, 12.0
    if fam == "housing":
        cat = (spec.category or "").lower()
        if cat.startswith("mini-fit"):
            return (16.0 if dev else 22.0), 15.0
        if cat.startswith("micro-fit"):
            return (14.0 if dev else 19.0), 12.0
        return (12.0 if dev else 16.0), 10.0     # KK y JST
    if fam == "terminal":
        return 24.0, 12.0
    if fam == "splice":
        return 22.0, 9.0
    return 26.0, 12.0 + min(8.0, n * 0.8)


def side_length(spec: FaceSpec | None, pn: str, placeholder: bool = False,
                role: str = CABLE) -> float:
    return dims(spec, pn, role, placeholder)[0]


# ---------------------------------------------------------------- ayudas
def _pen(c, w: float = 0.8) -> QPen:
    return QPen(QColor(c), w)


def _rr(p: QPainter, x: float, y: float, w: float, h: float,
        r: float = 1.2) -> None:
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def _poly(p: QPainter, pts) -> None:
    path = QPainterPath()
    path.moveTo(*pts[0])
    for q in pts[1:]:
        path.lineTo(*q)
    path.closeSubpath()
    p.drawPath(path)


def _ribs(p: QPainter, x0: float, x1: float, y0: float, y1: float,
          step: float, color) -> None:
    p.setPen(_pen(color, 0.6))
    x = x0 + step / 2
    while x < x1:
        p.drawLine(QPointF(x, y0), QPointF(x, y1))
        x += step


def _boot(p: QPainter, x0: float, x1: float, h0: float, h1: float,
          color) -> None:
    """Bota / cola que se angosta hacia el cable."""
    p.setBrush(QColor(color))
    _poly(p, [(x0, -h0 / 2), (x1, -h1 / 2), (x1, h1 / 2), (x0, h0 / 2)])


def _light(c: QColor) -> QColor:
    return QColor("#ffffff") if c.lightness() < 150 else QColor("#212121")


class _Shaded:
    """Pintor que da volumen: cada relleno liso se vuelve un degradado
    transversal al eje del conector (brillo arriba, sombra abajo), como
    se ve una pieza cilíndrica iluminada. El dibujo de cada familia no
    cambia; solo se reemplaza el relleno."""

    def __init__(self, p: QPainter, h: float) -> None:
        self._p = p
        self._h = max(h, 1.0)

    def __getattr__(self, name):
        return getattr(self._p, name)

    def setBrush(self, b) -> None:
        if isinstance(b, (QColor, str)) or (
                isinstance(b, QBrush) and b.style() == Qt.SolidPattern):
            self._p.setBrush(shade_brush(QColor(b) if not isinstance(
                b, QBrush) else b.color(), self._h))
        else:
            self._p.setBrush(b)


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t), a.alpha())


def shade_brush(c: QColor, h: float) -> QBrush:
    """Degradado de cilindro para el color ``c`` en un cuerpo de alto ``h``
    centrado en y = 0: reflejo claro arriba y sombra abajo (también se lee
    en los cuerpos negros)."""
    white, black = QColor("#ffffff"), QColor("#000000")
    span = h * 0.75
    g = QLinearGradient(QPointF(0, -span), QPointF(0, span))
    g.setColorAt(0.0, _mix(c, black, 0.3))
    g.setColorAt(0.2, _mix(c, white, 0.5))
    g.setColorAt(0.34, _mix(c, white, 0.12))
    g.setColorAt(0.6, c)
    g.setColorAt(0.85, _mix(c, black, 0.3))
    g.setColorAt(1.0, _mix(c, black, 0.55))
    return QBrush(g)


def draw_cable_stub(p: QPainter, x0: float, x1: float, thick: float,
                    color="#555555") -> None:
    """Trozo de cable con volumen, de x0 a x1 sobre el eje."""
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(shade_brush(QColor(color), thick * 1.3))
    p.drawRect(QRectF(min(x0, x1), -thick / 2, abs(x1 - x0), thick))
    p.restore()


# ---------------------------------------------------------------- familias
# Cada una dibuja el cuerpo y devuelve (color del texto, x0, x1, alto) de
# la zona donde va el rótulo.
def _deutsch(p, spec, L, h, role):
    if spec.gender == FEMALE:
        body = QColor("#4f4f4f")
        p.setPen(_pen("#2b2b2b"))
        p.setBrush(QColor("#3c3c3c"))
        for s in (-1, 1):            # brazos de la traba
            arm = QPainterPath()
            y0 = s * h / 2
            arm.moveTo(3, y0)
            arm.lineTo(3, y0 + s * 3.2)
            arm.lineTo(L - 9, y0 + s * 3.2)
            arm.quadTo(L - 5, y0 + s * 3.2, L - 5, y0)
            arm.closeSubpath()
            p.drawPath(arm)
            p.drawEllipse(QPointF(3.5, y0 + s * 3.6), 2.6, 2.6)
        p.setBrush(body)
        _rr(p, 0, -h / 2, L - 2, h, 1.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ff6d00"))
        p.drawRect(QRectF(L - 2, -h / 2 + 0.5, 1.6, h - 1))
        return QColor("#ffffff"), 1.5, L - 3.0, h * 0.8
    body = QColor("#a9aaa4")
    p.setPen(_pen("#8d8e88"))
    p.setBrush(QColor("#b6b7af"))
    _rr(p, 0, -h * 0.34, 9, h * 0.68)               # nariz
    p.setBrush(body)
    _rr(p, 5, -h * 0.6, 8, h * 1.2)                 # brida
    p.drawRect(QRectF(12, -h / 2, L - 15, h))
    p.setPen(Qt.NoPen)
    p.setBrush(SEAL)
    p.drawRect(QRectF(L - 3, -h / 2 - 0.5, 3, h + 1))
    return QColor("#ffffff"), 6.0, L - 3.5, h * 0.8


def _hd(p, spec, L, h, role):
    """Deutsch HD10/HD16: tuerca de acople plástica y cuerpo cilíndrico."""
    nut = L * 0.42
    p.setPen(_pen("#151515"))
    p.setBrush(QColor("#2a2a2a"))
    _rr(p, 0, -h / 2, nut, h, 2)
    _ribs(p, 1, nut - 1, -h / 2 + 1.5, h / 2 - 1.5, 2.4, "#4a4a4a")
    p.setPen(_pen("#151515"))
    p.setBrush(QColor("#3d3d3d"))
    _rr(p, nut, -h * 0.4, L * 0.35, h * 0.8)
    _boot(p, nut + L * 0.35, L, h * 0.8, h * 0.45, "#2f2f2f")
    if role == DEVICE:
        p.setBrush(QColor("#555555"))
        _rr(p, L - 4, -h * 0.65, 4, h * 1.3)
    return QColor("#ffffff"), nut + 1, L - 2, h * 0.6


def _circular(p, spec, L, h, role):
    """M8 / M12 / 7/8": tuerca moleteada o rosca, cuerpo y bota."""
    if role == DEVICE:
        # receptáculo de panel: rosca afuera, tuerca hexagonal y brida
        p.setPen(_pen("#7d6a2a", 0.6))
        p.setBrush(QColor("#c9a227"))
        p.drawRect(QRectF(0, -h * 0.34, L * 0.5, h * 0.68))
        p.setPen(_pen("#8a7424", 0.6))
        x = 1.5
        while x < L * 0.5 - 1:
            p.drawLine(QPointF(x, -h * 0.34), QPointF(x + 1.6, h * 0.34))
            x += 2.4
        p.setPen(_pen("#6e6e6e"))
        p.setBrush(QColor("#bdbdbd"))
        p.drawRect(QRectF(L * 0.5, -h * 0.55, L * 0.25, h * 1.1))
        p.setBrush(QColor("#9e9e9e"))
        p.drawRect(QRectF(L * 0.75, -h * 0.7, L * 0.25, h * 1.4))
        return QColor("#212121"), 0.5, L * 0.5 - 0.5, h * 0.6
    nut = L * 0.38
    if spec.gender == MALE:
        p.setPen(_pen("#7d6a2a", 0.6))
        p.setBrush(QColor("#c9a227"))
        p.drawRect(QRectF(0, -h * 0.32, nut, h * 0.64))
        p.setPen(_pen("#8a7424", 0.6))
        x = 1.5
        while x < nut - 1:
            p.drawLine(QPointF(x, -h * 0.32), QPointF(x + 1.6, h * 0.32))
            x += 2.4
    else:
        p.setPen(_pen("#6e6e6e"))
        p.setBrush(QColor("#bdbdbd"))
        _rr(p, 0, -h / 2, nut, h, 1.5)
        _ribs(p, 1, nut - 1, -h / 2 + 1.5, h / 2 - 1.5, 2.2, "#8f8f8f")
    p.setPen(_pen("#111111"))
    p.setBrush(QColor("#2e2e2e"))
    _poly(p, [(nut, -h * 0.4), (L * 0.72, -h * 0.4), (L, -h * 0.26),
              (L, h * 0.26), (L * 0.72, h * 0.4), (nut, h * 0.4)])
    return QColor("#ffffff"), nut + 1, L * 0.86, h * 0.62


def _cee(p, spec, L, h, role):
    col = QColor(spec.color if spec.color not in ("", "#455a64")
                 else "#c62828")
    p.setPen(_pen(col.darker(150), 0.9))
    if role == DEVICE:
        # base de pared / entrada de aparato: caja con tapa abisagrada
        p.setBrush(col.darker(115))
        _rr(p, L - 8, -h * 0.62, 8, h * 1.24, 2)
        p.setBrush(col)
        _rr(p, 0, -h / 2, L - 8, h, 3)
        p.setBrush(col.darker(130))
        _rr(p, -1.5, -h / 2 - 3, 4, h * 0.55, 1.5)          # tapa
        return QColor("#ffffff"), 3, L - 9, h * 0.5
    # clavija / acople: aro de acople, mango con estrías y cola
    p.setBrush(col.darker(115))
    _rr(p, 0, -h / 2, L * 0.24, h, 3)
    p.setBrush(col)
    _poly(p, [(L * 0.22, -h * 0.44), (L * 0.78, -h * 0.38),
              (L * 0.9, -h * 0.24), (L * 0.9, h * 0.24),
              (L * 0.78, h * 0.38), (L * 0.22, h * 0.44)])
    _ribs(p, L * 0.6, L * 0.78, -h * 0.34, h * 0.34, 2.2, col.darker(130))
    p.setPen(_pen("#1a1a1a"))
    p.setBrush(QColor("#2b2b2b"))
    _rr(p, L * 0.9, -h * 0.18, L * 0.1, h * 0.36, 1.5)
    return QColor("#ffffff"), L * 0.25, L * 0.6, h * 0.5


def _han(p, spec, L, h, role):
    """Harting Han: capucha metálica con prensaestopas (cable) o base de
    montaje con palanca de bloqueo (equipo)."""
    metal = QColor("#a9adb1")
    p.setPen(_pen("#6d7176"))
    if role == DEVICE:
        p.setBrush(metal.darker(108))
        p.drawRect(QRectF(L - 4, -h * 0.66, 4, h * 1.32))   # brida de panel
        p.setBrush(metal)
        _rr(p, 0, -h / 2, L - 4, h, 1.5)
        # palanca de bloqueo, por encima, con su pivote
        p.setBrush(QColor("#d4d7da"))
        _poly(p, [(1, -h / 2 - 1), (L - 6, -h / 2 - 4.5), (L - 6, -h / 2 - 2),
                  (1, -h / 2 + 1)])
        p.setBrush(QColor("#5f6368"))
        p.drawEllipse(QPointF(L - 7, -h / 2 - 2.6), 1.8, 1.8)
        return QColor("#212121"), 1, L - 5, h * 0.5
    body = L * 0.66
    p.setBrush(metal.darker(106))
    p.drawRect(QRectF(0, -h / 2, 3.5, h))                  # borde de encaje
    p.setBrush(metal)
    _poly(p, [(3.5, -h / 2), (body - 4, -h / 2), (body, -h * 0.3),
              (body, h * 0.3), (body - 4, h / 2), (3.5, h / 2)])
    p.setBrush(QColor("#5f6368"))                          # pernos de cierre
    for s in (-1, 1):
        p.drawEllipse(QPointF(6.5, s * (h / 2 - 2.5)), 1.5, 1.5)
    # prensaestopas trasero
    p.setPen(_pen("#1e1e1e"))
    p.setBrush(QColor("#3a3a3a"))
    p.drawRect(QRectF(body, -h * 0.24, 4, h * 0.48))
    _boot(p, body + 4, L, h * 0.44, h * 0.28, "#2e2e2e")
    return QColor("#212121"), 4.5, body - 2, h * 0.55


def _xlr(p, spec, L, h, role, power=False):
    """Neutrik XLR / powerCON: barril con traba (cable) o conector de
    chasis con brida cuadrada (equipo)."""
    shell = QColor(spec.color or "#424242")
    if power:
        shell = QColor(spec.color if spec.color not in ("", "#455a64")
                       else "#1565c0")
    p.setPen(_pen("#1a1a1a"))
    if role == DEVICE:
        p.setBrush(QColor("#2b2b2b"))
        _rr(p, L - 4, -h * 0.72, 4, h * 1.44, 1)
        p.setBrush(QColor("#9e9e9e") if not power else shell)
        _rr(p, 0, -h * 0.45, L - 4, h * 0.9, 1.5)
        if spec.gender == FEMALE and not power:
            p.setBrush(QColor("#c0c0c0"))
            p.drawRect(QRectF(2, -h * 0.45 - 2, 4, 2))        # pulsador
        return _light(QColor("#9e9e9e") if not power else shell), \
            1, L - 5, h * 0.6
    front = L * 0.3
    if spec.gender == MALE and not power:
        p.setBrush(QColor("#b7b7b7"))                       # camisa
        _rr(p, 0, -h * 0.42, front, h * 0.84)
    else:
        p.setBrush(QColor("#2b2b2b") if not power else shell)
        _rr(p, 0, -h / 2, front, h, 2)
        if power:
            _ribs(p, 1, front - 1, -h / 2 + 1.5, h / 2 - 1.5, 2.2,
                  shell.darker(140))
    p.setPen(_pen("#1a1a1a"))
    p.setBrush(QColor("#303030"))
    _rr(p, front - 1, -h / 2, L * 0.5, h, 2)                 # cuerpo
    if spec.gender == FEMALE and not power:
        p.setBrush(QColor("#c0c0c0"))
        p.drawRect(QRectF(front + 1, -h / 2 - 2, 4, 2))      # pulsador
    p.setBrush(QColor("#9e9e9e"))
    p.drawRect(QRectF(front + L * 0.5 - 1, -h * 0.42, 2.5, h * 0.84))
    _boot(p, front + L * 0.5 + 1.5, L, h * 0.8, h * 0.4, "#262626")
    return QColor("#ffffff"), front, front + L * 0.5 - 1.5, h * 0.62


def _dsub(p, spec, L, h, role):
    metal = QColor("#b0b6ba")
    p.setPen(_pen("#6f767b"))
    if role == DEVICE:
        p.setBrush(metal.darker(110))
        p.drawRect(QRectF(L - 2.5, -h * 0.85, 2.5, h * 1.7))  # brida
        p.setBrush(QColor("#8d9499"))                          # tornillos
        for s in (-1, 1):
            p.drawRect(QRectF(L - 7, s * h * 0.7 - 1.8, 4.5, 3.6))
        p.setBrush(metal)
        p.drawRect(QRectF(0, -h / 2, L - 2.5, h))
        return QColor("#212121"), 0.5, L - 3, h * 0.6
    p.setBrush(metal)
    p.drawRect(QRectF(0, -h * 0.42, 6, h * 0.84))             # cuerpo
    p.setBrush(metal.darker(110))
    p.drawRect(QRectF(6, -h * 0.78, 2, h * 1.56))             # brida
    p.setBrush(QColor("#8d9499"))
    for s in (-1, 1):                                          # tornillos
        p.drawRect(QRectF(0, s * h * 0.62 - 1.2, 6, 2.4))
    p.setPen(_pen("#3c4348"))
    p.setBrush(QColor("#5f6b73"))                              # capuchón
    _poly(p, [(8, -h * 0.7), (L * 0.75, -h * 0.55), (L, -h * 0.25),
              (L, h * 0.25), (L * 0.75, h * 0.55), (8, h * 0.7)])
    return QColor("#ffffff"), 9, L * 0.8, h * 0.6


def _housing(p, spec, L, h, role):
    """Carcasa plástica de crimpar (Mini-Fit, Micro-Fit, KK, JST) o su
    cabezal en el equipo."""
    col = QColor(spec.color or "#eceff1")
    edge = col.darker(160)
    p.setPen(_pen(edge))
    if role == DEVICE:
        p.setBrush(col.darker(108))
        _rr(p, 0, -h / 2, L, h, 1)
        p.setBrush(col.darker(125))
        p.drawRect(QRectF(1.5, -h / 2 + 1.5, L * 0.55, h - 3))  # boca
        return _light(col.darker(125)), 1.5, L - 1, h * 0.7
    p.setBrush(col)
    _rr(p, 0, -h / 2, L, h, 1)
    # traba en rampa arriba, cerca del frente
    p.setBrush(col.darker(112))
    _poly(p, [(2, -h / 2), (L * 0.45, -h / 2), (L * 0.45, -h / 2 - 2.6),
              (L * 0.3, -h / 2 - 2.6)])
    # entradas de los terminales atrás
    p.setPen(_pen(edge, 0.6))
    p.drawLine(QPointF(L - 2.5, -h / 2 + 1.5), QPointF(L - 2.5, h / 2 - 1.5))
    return _light(col), 1.5, L - 3.5, h * 0.7


def _mstb(p, spec, L, h, role):
    """Phoenix COMBICON: enchufe con tornillos (cable) o base de placa."""
    col = QColor(spec.color or "#2e7d32")
    p.setPen(_pen(col.darker(170)))
    p.setBrush(col.darker(110) if role == DEVICE else col)
    _rr(p, 0, -h / 2, L, h, 1)
    if role == DEVICE:
        p.setBrush(col.darker(130))
        p.drawRect(QRectF(L - 3, -h * 0.65, 3, h * 1.3))
        return QColor("#ffffff"), 1, L - 4, h * 0.6
    # cabezas de los tornillos por arriba y entradas de cable atrás
    p.setBrush(QColor("#b0b0b0"))
    p.setPen(_pen("#707070", 0.6))
    _rr(p, L * 0.35, -h / 2 - 2.5, L * 0.35, 2.5, 0.8)
    p.setBrush(QColor("#1b3d1d"))
    p.drawRect(QRectF(L - 2.5, -h * 0.3, 2.5, h * 0.6))
    return QColor("#ffffff"), 1, L - 3, h * 0.65


def _superseal(p, spec, L, h, role):
    p.setPen(_pen("#000000"))
    p.setBrush(QColor("#262626"))
    front = L * 0.6
    _rr(p, 0, -h / 2, front, h, 1.5)
    if spec.gender == FEMALE:
        p.setBrush(QColor("#1a1a1a"))                    # brazo de traba
        _poly(p, [(2, -h / 2), (front - 3, -h / 2), (front - 3, -h / 2 - 2.6),
                  (4, -h / 2 - 2.6)])
    p.setBrush(QColor("#3b3b3b"))
    p.drawRect(QRectF(front, -h * 0.38, L - front, h * 0.76))
    _ribs(p, front, L, -h * 0.38, h * 0.38, 2.6, "#6a6a6a")  # sello
    return QColor("#ffffff"), 1, front - 1, h * 0.7


def _weatherpack(p, spec, L, h, role):
    p.setPen(_pen("#000000"))
    front = L * 0.5
    if spec.gender == FEMALE:
        # torre: frente más angosto con nervios
        p.setBrush(QColor("#2b2b2b"))
        p.drawRect(QRectF(0, -h * 0.38, front, h * 0.76))
        _ribs(p, 1, front - 1, -h * 0.38, h * 0.38, 3.0, "#454545")
    else:
        # cubierta: abierta adelante, traba arriba
        p.setBrush(QColor("#262626"))
        p.drawRect(QRectF(0, -h / 2, front, h))
        p.setBrush(QColor("#1a1a1a"))
        p.drawRect(QRectF(2, -h / 2 - 2.2, 5, 2.2))
    p.setPen(_pen("#000000"))
    p.setBrush(QColor("#212121"))
    _rr(p, front, -h / 2, L * 0.32, h, 1.5)
    p.setBrush(QColor("#3e6b3f"))                       # sellos de cable
    p.drawRect(QRectF(front + L * 0.32, -h * 0.3, L - front - L * 0.32,
                      h * 0.6))
    return QColor("#ffffff"), front + 0.5, front + L * 0.32 - 0.5, h * 0.65


def _powerpole(p, spec, L, h, role):
    col = QColor(spec.color or "#c62828")
    p.setPen(_pen(col.darker(170)))
    p.setBrush(col)
    _poly(p, [(0, -h / 2 - 2), (L * 0.35, -h / 2 - 2), (L * 0.35, -h / 2),
              (L, -h / 2), (L, h / 2), (0, h / 2)])       # gancho del frente
    p.setPen(_pen(col.darker(140), 0.6))
    p.drawLine(QPointF(L * 0.35, -h * 0.1), QPointF(L, -h * 0.1))
    return _light(col), L * 0.38, L - 1, h * 0.6


def _terminal(p, spec, L, h, role):
    """Terminal de anillo: anillo, lengüeta y barril aislado."""
    col = QColor(spec.color if spec.color not in ("", "#455a64")
                 else "#c62828")
    p.setPen(_pen("#8a6d3b"))
    p.setBrush(QColor("#d8b56a"))
    p.drawEllipse(QPointF(h / 2, 0), h / 2, h / 2)
    p.setBrush(QColor("#d3d3d3"))
    p.drawEllipse(QPointF(h / 2, 0), h * 0.22, h * 0.22)
    p.setBrush(QColor("#d8b56a"))
    p.drawRect(QRectF(h * 0.9, -h * 0.18, L * 0.2, h * 0.36))
    p.setPen(_pen(col.darker(150)))
    p.setBrush(col)
    _rr(p, h * 0.9 + L * 0.2, -h * 0.34, L - h * 0.9 - L * 0.2, h * 0.68, 2)
    return _light(col), h * 0.9 + L * 0.2 + 1, L - 1, h * 0.55


def _splice(p, spec, L, h, role):
    col = QColor("#1565c0")
    p.setPen(_pen(col.darker(150)))
    p.setBrush(col)
    _rr(p, 0, -h / 2, L, h, h / 2)
    p.setPen(_pen(col.darker(130), 0.6))
    p.drawLine(QPointF(L / 2, -h / 2 + 1), QPointF(L / 2, h / 2 - 1))
    return QColor("#ffffff"), 2, L - 2, h * 0.7


def _generic(p, spec, L, h, role):
    col = QColor(spec.color or "#455a64")
    p.setPen(_pen(col.darker(160)))
    p.setBrush(col.lighter(125))
    _rr(p, 0, -h * 0.36, 7, h * 0.72)
    p.setBrush(col)
    _rr(p, 5, -h / 2, L - 5, h, 2)
    return _light(col), 6.0, L - 1.5, h * 0.8


def _placeholder(p, L, h):
    p.setPen(QPen(PLACEHOLDER, 1.4, Qt.DashLine))
    p.setBrush(QColor("#fff3e0"))
    _rr(p, 0, -h / 2, L, h, 2)
    return PLACEHOLDER, 2.0, L - 2.0, h * 0.8


def _powercon(p, spec, L, h, role):
    return _xlr(p, spec, L, h, role, power=True)


_DRAW = {"deutsch": _deutsch, "hd": _hd, "m12": _circular, "cee": _cee,
         "han": _han, "xlr": _xlr, "powercon": _powercon, "dsub": _dsub,
         "housing": _housing, "mstb": _mstb, "superseal": _superseal,
         "weatherpack": _weatherpack, "powerpole": _powerpole,
         "terminal": _terminal, "splice": _splice}


# ---------------------------------------------------------------- público
def _angle(d: tuple[float, float]) -> float:
    return math.degrees(math.atan2(d[1], d[0]))


def draw_side(p: QPainter, front: QPointF, d: tuple[float, float],
              spec: FaceSpec | None, pn: str, placeholder: bool = False,
              text: str | None = None, length: float | None = None,
              role: str = CABLE) -> float:
    """Dibuja el conector con el frente en ``front`` y la parte de atrás
    hacia ``d`` (vector unitario). ``role``: ``cable`` o ``device`` (el del
    equipo, con su brida contra la pared). Devuelve su largo."""
    L0, h = dims(spec, pn, role, placeholder)
    L = length or L0
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(front)
    p.rotate(_angle(d))
    if placeholder or spec is None:
        fg, a, b, hh = _placeholder(p, L, h)
        label = "?" if text is None else text
    else:
        fn = _DRAW.get(family(spec, pn), _generic)
        fg, a, b, hh = fn(_Shaded(p, h), spec, L, h, role)
        label = short_label(spec, pn) if text is None else text
    _fit_text(p, a, b, hh, label, fg, placeholder, _angle(d))
    p.restore()
    return L


def _font(px: float, bold: bool = False) -> QFont:
    f = QFont()
    f.setPixelSize(max(1, round(px)))
    f.setBold(bold)
    return f


def _fit_text(p: QPainter, a: float, b: float, hh: float, label: str,
              color: QColor, bold: bool, ang: float) -> None:
    """Escribe ``label`` entre x = a y x = b (alto ``hh``), centrado y
    siempre legible: de abajo hacia arriba en los verticales, como en los
    planos. Se achica hasta caber entero."""
    if not label or b - a < 2:
        return
    ref = _font(20, bold)
    fm = QFontMetricsF(ref)
    w = fm.horizontalAdvance(label)
    k = min((b - a) / max(w, 1.0), hh / fm.height(), 10.0 / 20.0)
    p.save()
    p.translate((a + b) / 2, 0)
    ang %= 360
    if 90 <= ang < 270 or abs(ang - 90) < 1:
        p.rotate(180)
    p.scale(k, k)
    p.setFont(ref)
    p.setPen(color)
    p.drawText(QRectF(-w / 2 - 2, -fm.height() / 2, w + 4, fm.height()),
               Qt.AlignCenter, label)
    p.restore()


def side_pixmap(spec: FaceSpec | None, pn: str, w: int = 48, h: int = 22,
                placeholder: bool = False, ratio: float = 1.0) -> QPixmap:
    """Icono del conector visto de lado, con un trozo de cable (para las
    listas y el panel)."""
    pm = QPixmap(round(w * ratio), round(h * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    L, hh = dims(spec, pn, CABLE, placeholder)
    tail = L * 0.25
    k = min((w - 2) / (L + tail), (h - 2) / (hh + 6))
    p.translate(1, h / 2)
    p.scale(k, k)
    draw_cable_stub(p, L - 1, L + tail, 4)
    draw_side(p, QPointF(0, 0), (1.0, 0.0), spec, pn, placeholder)
    p.end()
    return pm


def mated_pixmap(dev_spec: FaceSpec | None, dev_pn: str,
                 cab_spec: FaceSpec | None, cab_pn: str, w: int = 280,
                 h: int = 70, ratio: float = 1.0,
                 dev_placeholder: bool = False,
                 cab_placeholder: bool = False) -> QPixmap:
    """Vista previa de un puerto: la pared del equipo, su conector, el del
    cable enchufado y el cable saliendo (como se ve en el esquema)."""
    pm = QPixmap(round(w * ratio), round(h * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    ld, hd = dims(dev_spec, dev_pn, DEVICE, dev_placeholder)
    lc, hc = (dims(cab_spec, cab_pn, CABLE, cab_placeholder) if cab_pn
              else (0.0, 0.0))
    tail = 18.0 if cab_pn else 0.0
    total = 6 + ld + lc + tail
    k = min((w - 8) / total, (h - 8) / (max(hd, hc) * 1.5 + 4))
    p.translate(4 + (w - 8 - total * k) / 2, h / 2)
    p.scale(k, k)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#3a3a3a"))
    tall = max(hd, hc) * 1.5 + 4
    p.drawRoundedRect(QRectF(0, -tall / 2, 6, tall), 1.5, 1.5)
    if cab_pn:
        draw_cable_stub(p, 6 + ld + lc - 1, 6 + ld + lc + tail, 6,
                        "#6b6b6b")
    draw_side(p, QPointF(6 + ld, 0), (-1.0, 0.0), dev_spec, dev_pn,
              dev_placeholder, role=DEVICE)
    if cab_pn:
        draw_side(p, QPointF(6 + ld, 0), (1.0, 0.0), cab_spec, cab_pn,
                  cab_placeholder)
    p.end()
    return pm


# ---------------------------------------------------------------- prensaestopas
# diámetro de la rosca (mm) de cada prensaestopas: el dibujo crece con él
GLAND_THREAD_MM = {
    "PG7": 12.5, "PG9": 15.2, "PG11": 18.6, "PG13.5": 20.4, "PG16": 22.5,
    "PG21": 28.3, "PG29": 37.0,
    "M12": 12.0, "M16": 16.0, "M20": 20.0, "M25": 25.0, "M32": 32.0,
    "M40": 40.0,
    'NPT 1/2"': 21.3, 'NPT 3/4"': 26.7, 'NPT 1"': 33.4,
}


def gland_dims(size: str) -> tuple[float, float]:
    """(alto, largo) del prensaestopas dibujado, según su rosca."""
    d = GLAND_THREAD_MM.get((size or "").strip(), 20.4)
    h = max(11.0, min(40.0, d))
    return h, h * 0.85


def draw_gland_side(p: QPainter, base: QPointF, d: tuple[float, float],
                    family: str = "", size: str = "",
                    text: str = "") -> float:
    """Prensaestopas de lado: tuerca en la pared y la cúpula por donde
    entra el cable. Su tamaño sigue la rosca (PG7 chico, PG29 grande).
    ``text`` (la rosca, p. ej. PG13.5) se escribe encima, horizontal."""
    h, L = gland_dims(size)
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(base)
    p.rotate(_angle(d))
    p = _Shaded(p, h)
    nut = QColor("#d6d6d6") if family == "NPT" else QColor("#e4e4e0")
    p.setPen(QPen(QColor("#9a9a96"), 0.9))
    p.setBrush(nut)
    nl = L * 0.35
    p.drawRect(QRectF(0, -h / 2, nl, h))
    p.setBrush(QColor("#f1f1ec"))
    dh = h * 0.85
    dome = QPainterPath()
    dome.moveTo(nl - 1, -dh / 2)
    dome.lineTo(L * 0.65, -dh / 2 * 0.95)
    dome.quadTo(L, -dh / 2 * 0.85, L, -dh / 2 * 0.5)
    dome.lineTo(L, dh / 2 * 0.5)
    dome.quadTo(L, dh / 2 * 0.85, L * 0.65, dh / 2 * 0.95)
    dome.lineTo(nl - 1, dh / 2)
    dome.closeSubpath()
    p.drawPath(dome)
    p.setPen(QPen(QColor("#c4c4be"), 0.7))
    p.drawLine(QPointF(L * 0.52, -dh / 2 * 0.95), QPointF(L * 0.52,
                                                          dh / 2 * 0.95))
    if text:
        ang = _angle(d)
        vertical = abs(math.sin(math.radians(ang))) > 0.5
        avail = (h if vertical else L) * 0.95
        ref = _font(20, True)
        fm = QFontMetricsF(ref)
        w = fm.horizontalAdvance(text)
        k = min(avail / max(w, 1.0), 9.0 / 20.0)
        p.translate(L / 2, 0)
        p.rotate(-ang)
        p.scale(k, k)
        p.setFont(ref)
        p.setPen(QColor("#3c3c3a"))
        p.drawText(QRectF(-w / 2 - 2, -fm.height() / 2, w + 4, fm.height()),
                   Qt.AlignCenter, text)
    p.restore()
    return L


def gland_pixmap(size: str, family: str = "", w: int = 30,
                 h: int = 22) -> QPixmap:
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    hh, L = gland_dims(size)
    k = min((w - 2) / (L + 6), (h - 2) / 40.0)
    p.translate(1, h / 2)
    p.scale(k, k)
    draw_gland_side(p, QPointF(0, 0), (1.0, 0.0), family, size)
    draw_cable_stub(p, L, L + 6, 4)
    p.end()
    return pm
