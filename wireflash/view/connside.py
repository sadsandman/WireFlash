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

from ..model.compat import MOUNT_CABLE
from . import atseries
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
    if cat in ("rj45 ip67", "usb ip67"):
        return "ip67"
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
        m = re.search(r"han\s*(\d+\s*[a-z]+)",
                      f"{spec.category or ''} {spec.description or ''}", re.I)
        size = m.group(1).replace(" ", "").upper() if m else str(n)
        return f"Han {size}{gs}"
    if fam == "xlr":
        return f"XLR{n}{gs}"
    if fam == "ip67":
        return f"{cat.split()[0].upper()}{gs}"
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


# familias que del lado del equipo se dibujan solo con lo que sobresale
PANEL_FAMILIES = ("ip67", "m12", "cee", "han", "xlr", "powercon", "dsub",
                  "mstb", "housing")


# los que, siendo aéreos, son iguales en el equipo que en un cable (los de
# placa, en cambio, tienen del lado del equipo su base soldada)
AERIAL_FAMILIES = ("deutsch", "hd", "m12", "ip67", "cee", "han", "xlr",
                   "powercon")


def is_aerial(spec: FaceSpec | None, pn: str) -> bool:
    """Conector aéreo: no lleva brida ni va contra una pared."""
    return (spec is not None and spec.mount == MOUNT_CABLE
            and family(spec, pn) in AERIAL_FAMILIES)


def dims(spec: FaceSpec | None, pn: str, role: str = CABLE,
         placeholder: bool = False) -> tuple[float, float]:
    """(largo, alto) del dibujo, en unidades de escena (~1 mm)."""
    if placeholder or spec is None:
        return PLACEHOLDER_LEN, 16.0
    fam = family(spec, pn)
    n = max(1, spec.ways)
    dev = role == DEVICE and not is_aerial(spec, pn)
    # medidas del plano: el conector entero. En los de panel, del lado del
    # equipo solo se ve lo que sobresale, y eso no lo da el cuerpo
    if spec.body_len > 0 and spec.body_h > 0 and (
            not dev or fam not in PANEL_FAMILIES):
        return spec.body_len, spec.body_h
    if fam == "deutsch":
        h = 12.0 + min(10.0, 1.4 * n) if n > 2 else 13.0
        return (30.0 if spec.gender != FEMALE else 26.0), h
    if fam == "hd":
        return 34.0, 20.0
    if fam == "ip67":
        return (24.0 if dev else 50.0), 20.0
    if fam == "m12":
        big = (pn or "").upper().replace("PNL-", "").startswith(
            ("7/8", "M23", "M16"))
        h = 22.0 if big else (16.0 if n <= 8 else 19.0)
        return (h * 1.05 if dev else h * 2.8), h
    if fam == "cee":
        # la brida es 1,3 veces el alto del cuerpo del dibujo
        h = (spec.flange or 75.0) / 1.3
        return h * (26.0 if dev else 44.0) / 28.0, h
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


# ---------------------------------------------------------------- materiales
# Estética de render de producto: metal niquelado satinado, plástico negro
# mate, contactos dorados; luz suave desde arriba y bordes sin trazo duro.
METAL = QColor("#d8d5cc")
METAL_DARK = QColor("#b9b5ab")
PLASTIC = QColor("#2c2c2c")
GOLD = QColor("#d9ad3c")


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t), a.alpha())


def shade_span(c: QColor, y0: float, y1: float) -> QBrush:
    """Relleno de cilindro entre y0 e y1 (eje del conector horizontal):
    reflejo ancho arriba, cuerpo y sombra abajo, como en una foto de
    estudio. En los colores oscuros el reflejo es más tenue."""
    white, black = QColor("#ffffff"), QColor("#000000")
    hi = 0.55 if c.lightness() > 110 else 0.2
    g = QLinearGradient(QPointF(0, y0), QPointF(0, y1))
    g.setColorAt(0.0, _mix(c, black, 0.28))
    g.setColorAt(0.1, _mix(c, white, hi * 0.4))
    g.setColorAt(0.27, _mix(c, white, hi))
    g.setColorAt(0.45, _mix(c, white, hi * 0.25))
    g.setColorAt(0.72, c)
    g.setColorAt(0.92, _mix(c, black, 0.22))
    g.setColorAt(1.0, _mix(c, black, 0.4))
    return QBrush(g)


def shade_brush(c: QColor, h: float) -> QBrush:
    """Relleno de cilindro para un cuerpo de alto ``h`` centrado en y = 0."""
    return shade_span(QColor(c), -h / 2, h / 2)


def _soft_pen(pen) -> QPen:
    """Borde de render: del mismo tono, fino y semitransparente."""
    if isinstance(pen, QPen):
        if pen.style() == Qt.NoPen:
            return pen
        c, w = QColor(pen.color()), pen.widthF()
        q = QPen(pen)
    else:
        if pen == Qt.NoPen:
            return QPen(Qt.NoPen)
        c, w = QColor(pen), 0.8
        q = QPen(c, w)
    c.setAlpha(min(c.alpha(), 130))
    q.setColor(c)
    q.setWidthF(min(w, 0.5))
    return q


class _Shaded:
    """Pintor de render: cada relleno liso se vuelve un degradado de
    cilindro ajustado al alto de *esa* pieza (una rosca angosta y una
    tuerca ancha reciben cada una su propio brillo) y los bordes se
    suavizan. El dibujo de cada familia no cambia."""

    def __init__(self, p: QPainter, h: float = 0.0,
                 cover: float = 0.0) -> None:
        self._p = p
        self._color: QColor | None = None
        self.cover = cover          # tramo enroscado sobre la pareja

    def __getattr__(self, name):
        return getattr(self._p, name)

    def setBrush(self, b) -> None:
        if isinstance(b, (QColor, str)) or (
                isinstance(b, QBrush) and b.style() == Qt.SolidPattern):
            self._color = QColor(b) if not isinstance(b, QBrush) \
                else b.color()
            self._p.setBrush(self._color)
        else:
            self._color = None
            self._p.setBrush(b)

    def setPen(self, pen) -> None:
        self._p.setPen(_soft_pen(pen))

    def _fill(self, r: QRectF) -> None:
        if self._color is not None:
            self._p.setBrush(shade_span(self._color, r.top(), r.bottom()))

    def drawRect(self, r) -> None:
        self._fill(QRectF(r))
        self._p.drawRect(r)

    def drawRoundedRect(self, r, rx, ry) -> None:
        self._fill(QRectF(r))
        self._p.drawRoundedRect(r, rx, ry)

    def drawPath(self, path) -> None:
        self._fill(path.boundingRect())
        self._p.drawPath(path)

    def drawEllipse(self, *a) -> None:
        if len(a) == 3:
            c, rx, ry = a
            self._fill(QRectF(c.x() - rx, c.y() - ry, 2 * rx, 2 * ry))
        else:
            self._fill(QRectF(a[0]))
        self._p.drawEllipse(*a)


def draw_cable_stub(p: QPainter, x0: float, x1: float, thick: float,
                    color="#3a3a3a") -> None:
    """Trozo de cable con volumen, de x0 a x1 sobre el eje."""
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(shade_brush(QColor(color), thick))
    p.drawRect(QRectF(min(x0, x1), -thick / 2, abs(x1 - x0), thick))
    p.restore()


# ---------------------------------------------------------------- piezas
# Partes que se repiten en los conectores reales. ``x`` y ``w`` a lo largo
# del eje, ``d`` el diámetro (alto en el dibujo).
def _band(p, x, w, d, color, r=0.5) -> None:
    p.setPen(_mix(QColor(color), QColor("#000000"), 0.45))
    p.setBrush(QColor(color))
    _rr(p, x, -d / 2, w, d, min(r, w / 2, d / 2))


def _knurl(p, x, w, d, color) -> None:
    """Anillo moleteado: estrías finas a lo largo."""
    _band(p, x, w, d, color, 0.6)
    c = QColor(color)
    dark = _mix(c, QColor("#000000"), 0.35 if c.lightness() > 110 else 0.0)
    if c.lightness() <= 110:
        dark = _mix(c, QColor("#ffffff"), 0.18)
    dark.setAlpha(150)
    raw = p._p if isinstance(p, _Shaded) else p
    raw.setPen(QPen(dark, 0.25))
    step = max(0.55, d / 22)
    y = -d / 2 + step
    while y < d / 2 - step / 2:
        raw.drawLine(QPointF(x + 0.3, y), QPointF(x + w - 0.3, y))
        y += step


def _thread(p, x, w, d, color) -> None:
    """Rosca: crestas inclinadas, finas."""
    _band(p, x, w, d, color, 0.2)
    c = QColor(color)
    dark = _mix(c, QColor("#000000"), 0.4)
    dark.setAlpha(170)
    lite = _mix(c, QColor("#ffffff"), 0.6)
    lite.setAlpha(170)
    raw = p._p if isinstance(p, _Shaded) else p
    pitch = max(0.9, d / 11)
    xx = x + pitch / 2
    while xx < x + w - pitch * 0.3:
        raw.setPen(QPen(dark, 0.3))
        raw.drawLine(QPointF(xx, -d / 2 + 0.2), QPointF(xx + pitch * 0.45,
                                                        d / 2 - 0.2))
        raw.setPen(QPen(lite, 0.22))
        raw.drawLine(QPointF(xx + 0.3, -d / 2 + 0.2),
                     QPointF(xx + 0.3 + pitch * 0.45, d / 2 - 0.2))
        xx += pitch


def _hex(p, x, w, d, color) -> None:
    """Tuerca hexagonal de lado: tres caras (arriba más clara, abajo más
    oscura) y esquinas achaflanadas."""
    ch = min(w * 0.18, d * 0.06)
    p.setPen(_mix(QColor(color), QColor("#000000"), 0.45))
    p.setBrush(QColor(color))
    _poly(p, [(x + ch, -d / 2), (x + w - ch, -d / 2), (x + w, -d / 2 + ch),
              (x + w, d / 2 - ch), (x + w - ch, d / 2), (x + ch, d / 2),
              (x, d / 2 - ch), (x, -d / 2 + ch)])
    raw = p._p if isinstance(p, _Shaded) else p
    raw.save()
    raw.setPen(Qt.NoPen)
    top = QColor(255, 255, 255, 70)
    bot = QColor(0, 0, 0, 45)
    raw.setBrush(top)
    raw.drawRect(QRectF(x + ch, -d / 2 + 0.3, w - 2 * ch, d * 0.24))
    raw.setBrush(bot)
    raw.drawRect(QRectF(x + ch, d / 4, w - 2 * ch, d * 0.24))
    edge = _mix(QColor(color), QColor("#000000"), 0.3)
    edge.setAlpha(120)
    raw.setPen(QPen(edge, 0.3))
    for y in (-d / 4, d / 4):
        raw.drawLine(QPointF(x + 0.2, y), QPointF(x + w - 0.2, y))
    raw.restore()


def _oring(p, x, w, d) -> None:
    _band(p, x, w, d, QColor("#1e1e1e"), w / 2)


def _insert(p, x, w, d) -> None:
    """Cara de contactos (inserto negro) asomando al frente."""
    _band(p, x, w, d, QColor("#1b1b1b"), 0.4)


def _body(p, x0, x1, d0, d1, color) -> None:
    """Cuerpo moldeado que se angosta de d0 a d1, con hombros suaves."""
    p.setPen(_mix(QColor(color), QColor("#000000"), 0.5))
    p.setBrush(QColor(color))
    path = QPainterPath()
    r = min(1.2, (x1 - x0) * 0.1)
    path.moveTo(x0, -d0 / 2 + r)
    path.quadTo(x0, -d0 / 2, x0 + r, -d0 / 2)
    path.lineTo(x0 + (x1 - x0) * 0.45, -d0 / 2)
    path.lineTo(x1 - r, -d1 / 2)
    path.quadTo(x1, -d1 / 2, x1, -d1 / 2 + r)
    path.lineTo(x1, d1 / 2 - r)
    path.quadTo(x1, d1 / 2, x1 - r, d1 / 2)
    path.lineTo(x0 + (x1 - x0) * 0.45, d0 / 2)
    path.lineTo(x0 + r, d0 / 2)
    path.quadTo(x0, d0 / 2, x0, d0 / 2 - r)
    path.closeSubpath()
    p.drawPath(path)


def _cable_gland_tail(p, x, L, h, color=None) -> None:
    """Prensaestopas trasero del conector de campo: rosca y tuerca."""
    color = color or PLASTIC
    gap = (L - x) * 0.18
    _thread(p, x, gap, h * 0.6, color)
    _hex(p, x + gap, L - x - gap, h * 0.8, color)


def _badge(p, x0, x1, d) -> None:
    """Placa en relieve sobre el cuerpo moldeado, donde va el rótulo."""
    raw = p._p if isinstance(p, _Shaded) else p
    raw.save()
    raw.setBrush(Qt.NoBrush)
    raw.setPen(QPen(QColor(255, 255, 255, 45), 0.35))
    r = QRectF(x0, -d / 2, x1 - x0, d)
    raw.drawRoundedRect(r.translated(0, 0.25), d * 0.18, d * 0.18)
    raw.setPen(QPen(QColor(0, 0, 0, 110), 0.35))
    raw.drawRoundedRect(r, d * 0.18, d * 0.18)
    raw.restore()


# ---------------------------------------------------------------- familias
# Cada una dibuja el cuerpo y devuelve (color del texto, x0, x1, alto) de
# la zona donde va el rótulo y, si no va en el eje, su altura.
DT_GRAY = QColor("#8f928c")          # termoplástico gris de la serie DT
WEDGE = QColor("#e8731c")            # cuña de bloqueo naranja
CEE_GRAY = QColor("#8d9296")         # anillos y prensacable gris


def _ribs_x(p, x0, x1, d, color, step=1.0) -> None:
    """Nervios transversales finos (sellos, cuñas, tapas)."""
    raw = p._p if isinstance(p, _Shaded) else p
    c = QColor(color)
    c.setAlpha(140)
    raw.setPen(QPen(c, 0.3))
    x = x0 + step / 2
    while x < x1:
        raw.drawLine(QPointF(x, -d / 2 + 0.4), QPointF(x, d / 2 - 0.4))
        x += step


def _deutsch(p, spec, L, h, role):
    """Deutsch DT / DTM / DTP / AT en gris.

    Enchufe (contactos hembra, DT06): cuerpo con la cuña naranja al frente,
    traba encima con su botón y sello trasero. Receptáculo (contactos
    macho, DT04): boca que recibe al enchufe con la rampa de la traba,
    cuerpo, sello trasero y, en el de panel, su brida contra la pared."""
    if atseries.applies(spec):
        raw = p._p if isinstance(p, _Shaded) else p
        return atseries.draw_side(raw, spec, L, role == DEVICE)
    body = DT_GRAY
    dark = _mix(body, QColor("#000000"), 0.25)
    if spec.gender == FEMALE:
        _band(p, 0, L * 0.84, h, body, 1.0)
        _band(p, 0, 1.4, h * 0.82, WEDGE, 0.3)              # cuña
        # traba: brazo encima, con el botón atrás
        p.setPen(_mix(body, QColor("#000000"), 0.5))
        p.setBrush(body)
        _poly(p, [(L * 0.08, -h / 2), (L * 0.1, -h / 2 - 2.2),
                  (L * 0.62, -h / 2 - 2.2), (L * 0.66, -h / 2 - 3.2),
                  (L * 0.74, -h / 2 - 3.2), (L * 0.76, -h / 2)])
        _band(p, L * 0.84, L * 0.16, h * 0.8, dark, 0.6)    # sello
        _ribs_x(p, L * 0.84, L, h * 0.8, "#4a4c48", 1.1)
        return QColor("#262826"), 2.6, L * 0.8, h * 0.42
    shroud = L * 0.5
    flange = role == DEVICE
    end = L - (3.0 if flange else 0.0)
    _band(p, shroud, end - shroud - L * 0.14, h * 0.94, body, 0.8)
    _band(p, end - L * 0.14, L * 0.14, h * 0.8, dark, 0.6)  # sello
    _ribs_x(p, end - L * 0.14, end, h * 0.8, "#4a4c48", 1.1)
    _band(p, 0, shroud, h * 1.14, body, 1.0)                # boca
    p.setPen(_mix(body, QColor("#000000"), 0.5))
    p.setBrush(body)
    _poly(p, [(L * 0.08, -h * 0.57), (L * 0.14, -h * 0.57 - 1.8),
              (L * 0.24, -h * 0.57 - 1.8), (L * 0.24, -h * 0.57)])  # rampa
    if flange:
        _band(p, L - 3, 3, h * 1.6, body, 0.5)
    return QColor("#262826"), 1.5, shroud - 1.0, h * 0.46


def _hd(p, spec, L, h, role):
    """Deutsch HD10/HD16: tuerca de acople plástica moleteada, cuerpo
    cilíndrico y bota (cable) o brida cuadrada (equipo)."""
    nut = L * 0.42
    _knurl(p, 0, nut, h, PLASTIC)
    if role == DEVICE:
        _band(p, nut, L - nut - 4, h * 0.82, QColor("#333333"), 0.6)
        _hex(p, L - 4, 4, h * 1.3, QColor("#3a3a3a"))
        return QColor("#d8d8d8"), 1, nut - 1, h * 0.5
    _body(p, nut, L * 0.8, h * 0.85, h * 0.7, PLASTIC)
    _cable_gland_tail(p, L * 0.8, L, h * 0.8)
    return QColor("#d8d8d8"), nut + 1, L * 0.78, h * 0.5


HEX_AT = 0.56        # receptáculo M12: donde empieza la tuerca (fracción)


def _circular(p, spec, L, h, role):
    """M8 / M12 / 7/8", como en las fotos de catálogo.

    Cable: frente roscado (macho) o tuerca moleteada (hembra), hexágono de
    metal, anillo moleteado negro, cuerpo moldeado y prensaestopas atrás.
    Equipo (receptáculo de panel): inserto, camisa lisa (hembra) o rosca
    (macho), rosca de fijación, tuerca hexagonal y O-ring contra la pared.
    """
    if role == DEVICE:
        # proporciones de un receptáculo M12 de panel: la parte de afuera
        # mide más o menos lo mismo que su diámetro
        if spec.gender == MALE:
            _thread(p, 0, L * HEX_AT, h * 0.74, METAL)
            _insert(p, 0, L * 0.05, h * 0.5)
        else:
            _band(p, 0, L * 0.36, h * 0.72, METAL, 0.4)        # camisa
            _insert(p, 0, L * 0.04, h * 0.54)
            _thread(p, L * 0.36, L * (HEX_AT - 0.36), h * 0.8, METAL)
        _hex(p, L * HEX_AT, L * 0.26, h, METAL)
        _oring(p, L * (HEX_AT + 0.26), L * (0.74 - HEX_AT), h * 0.94)
        return QColor("#3a3a36"), 0.5, L * 0.35, h * 0.5
    cover = getattr(p, "cover", 0.0)
    if cover > 0:
        # enroscado: la tuerca moleteada tapa la rosca del receptáculo
        _knurl(p, 0, cover, h * 0.97, METAL)
        R = L - cover
        x = cover
        _hex(p, x, R * 0.08, h * 0.8, METAL)
        _knurl(p, x + R * 0.08, R * 0.13, h, PLASTIC)
        b0 = x + R * 0.21
        _body(p, b0, x + R * 0.8, h * 0.92, h * 0.78, PLASTIC)
        _badge(p, b0 + 1.2, x + R * 0.66, h * 0.5)
        _cable_gland_tail(p, x + R * 0.8, L, h * 0.95)
        return QColor("#d8d8d8"), b0 + 2, x + R * 0.65, h * 0.4
    if spec.gender == MALE:
        _thread(p, L * 0.02, L * 0.08, h * 0.62, METAL)
        _insert(p, 0, L * 0.03, h * 0.5)
        _knurl(p, L * 0.1, L * 0.12, h * 0.95, METAL)
        x = L * 0.22
    else:
        _knurl(p, 0, L * 0.17, h * 0.97, METAL)
        _insert(p, 0, L * 0.015, h * 0.42)
        x = L * 0.17
    _hex(p, x, L * 0.06, h * 0.8, METAL)
    _knurl(p, x + L * 0.06, L * 0.1, h, PLASTIC)
    b0 = x + L * 0.16
    _body(p, b0, L * 0.84, h * 0.92, h * 0.78, PLASTIC)
    _badge(p, b0 + 1.2, L * 0.72, h * 0.5)
    _cable_gland_tail(p, L * 0.84, L, h * 0.95)
    return QColor("#d8d8d8"), b0 + 2, L * 0.71, h * 0.4


def _ip67(p, spec, L, h, role):
    """RJ45 / USB IP67: anillo de acople plástico grande; base de panel
    con rosca plástica, tuerca y O-ring."""
    if role == DEVICE:
        _band(p, 0, L * 0.45, h * 0.86, PLASTIC, 0.8)
        _insert(p, 0, L * 0.04, h * 0.5)
        _thread(p, L * 0.45, L * 0.2, h * 0.9, QColor("#3a3a3a"))
        _hex(p, L * 0.65, L * 0.22, h * 1.08, PLASTIC)
        _oring(p, L * 0.87, L * 0.13, h)
        return QColor("#d8d8d8"), 1, L * 0.44, h * 0.45
    cover = getattr(p, "cover", 0.0)
    if cover > 0:
        R = L - cover
        _knurl(p, 0, cover + R * 0.12, h, PLASTIC)
        _body(p, cover + R * 0.12, cover + R * 0.8, h * 0.86, h * 0.72,
              PLASTIC)
        _badge(p, cover + R * 0.16, cover + R * 0.7, h * 0.48)
        _cable_gland_tail(p, cover + R * 0.8, L, h * 0.85)
        return QColor("#d8d8d8"), cover + R * 0.17, cover + R * 0.69, \
            h * 0.38
    _knurl(p, 0, L * 0.3, h, PLASTIC)
    _body(p, L * 0.3, L * 0.82, h * 0.86, h * 0.72, PLASTIC)
    _badge(p, L * 0.33, L * 0.74, h * 0.48)
    _cable_gland_tail(p, L * 0.82, L, h * 0.85)
    return QColor("#d8d8d8"), L * 0.34, L * 0.73, h * 0.38


def _cee(p, spec, L, h, role):
    """IEC 60309 (CEE), como los Mennekes: color por tensión.

    Clavija: camisa gris al frente, anillo de acople gris grande, cuerpo de
    color con la aleta de la traba, prensacable gris atrás. Acople
    (hembra de cable) y base de panel: boca de color con su tapa abatible."""
    col = QColor(spec.color if spec.color not in ("", "#455a64")
                 else "#c62828")
    if role == DEVICE:
        _band(p, L - 4, 4, h * 1.3, col, 1.2)               # brida cuadrada
        _band(p, 0, L - 4, h * 0.96, col, 2.0)
        p.setPen(_mix(col, QColor("#000000"), 0.45))
        p.setBrush(col)
        _poly(p, [(-1.2, -h * 0.48), (L * 0.6, -h * 0.48 - 2.6),
                  (L * 0.66, -h * 0.48), (L * 0.66, -h * 0.4),
                  (-1.2, -h * 0.4)])                        # tapa
        return QColor("#ffffff"), 2, L - 5, h * 0.4
    if spec.gender == MALE:
        _band(p, 0, L * 0.2, h * 0.7, CEE_GRAY, 1.0)        # camisa
        _band(p, L * 0.2, L * 0.16, h, CEE_GRAY, 1.4)       # anillo
        _ribs_x(p, L * 0.2, L * 0.36, h, "#5d6266", 1.3)
        _body(p, L * 0.36, L * 0.76, h * 0.78, h * 0.72, col)
        p.setPen(_mix(col, QColor("#000000"), 0.45))
        p.setBrush(col)
        _poly(p, [(L * 0.37, -h * 0.39), (L * 0.42, -h * 0.39 - 3.2),
                  (L * 0.47, -h * 0.39 - 3.2), (L * 0.47, -h * 0.39)])
        a, b = L * 0.4, L * 0.74
    else:
        _band(p, 0, L * 0.3, h, col, 2.0)                   # boca
        p.setPen(_mix(col, QColor("#000000"), 0.45))
        p.setBrush(col)
        _poly(p, [(L * 0.02, -h / 2), (L * 0.06, -h / 2 - 2.4),
                  (L * 0.3, -h / 2 - 2.4), (L * 0.33, -h / 2)])  # tapa
        _body(p, L * 0.3, L * 0.76, h * 0.86, h * 0.7, col)
        a, b = L * 0.33, L * 0.74
    _band(p, L * 0.76, L * 0.14, h * 0.66, CEE_GRAY, 1.0)   # prensacable
    p.setBrush(QColor("#c9c9c9"))
    p.drawEllipse(QPointF(L * 0.83, -h * 0.33 + 0.8), 0.8, 0.8)
    _band(p, L * 0.9, L * 0.1, h * 0.5, CEE_GRAY.darker(115), 0.8)
    return QColor("#ffffff"), a, b, h * 0.42


def _han(p, spec, L, h, role):
    """Harting Han: capucha de metal fundido con su prensaestopas (cable)
    o base de montaje con palanca de bloqueo (equipo)."""
    metal = QColor("#c9c8c2")
    if role == DEVICE:
        _hex(p, L - 4, 4, h * 1.32, metal.darker(108))   # brida de panel
        _band(p, 0, L - 4, h, metal, 1.5)
        p.setPen(metal.darker(150))
        p.setBrush(METAL)
        _poly(p, [(1, -h / 2 - 1), (L - 6, -h / 2 - 4.5), (L - 6, -h / 2 - 2),
                  (1, -h / 2 + 1)])
        p.setBrush(QColor("#5f6368"))
        p.drawEllipse(QPointF(L - 7, -h / 2 - 2.6), 1.8, 1.8)
        return QColor("#3a3a36"), 1, L - 5, h * 0.5
    body = L * 0.64
    _band(p, 0, 3.5, h, metal.darker(106), 0.6)          # borde de encaje
    p.setPen(metal.darker(150))
    p.setBrush(metal)
    _poly(p, [(3.5, -h / 2), (body - 4, -h / 2), (body, -h * 0.3),
              (body, h * 0.3), (body - 4, h / 2), (3.5, h / 2)])
    p.setBrush(QColor("#6b6f73"))                          # pernos de cierre
    for sg in (-1, 1):
        p.drawEllipse(QPointF(6.5, sg * (h / 2 - 2.5)), 1.5, 1.5)
    _cable_gland_tail(p, body, L, h * 0.55)
    return QColor("#3a3a36"), 4.5, body - 2, h * 0.5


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


_DRAW = {"ip67": _ip67, "deutsch": _deutsch, "hd": _hd, "m12": _circular, "cee": _cee,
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
              role: str = CABLE, cover: float = 0.0,
              flip: bool = False) -> float:
    """Dibuja el conector con el frente en ``front`` y la parte de atrás
    hacia ``d`` (vector unitario). ``role``: ``cable`` o ``device`` (el del
    equipo, con su brida contra la pared). Devuelve su largo."""
    if is_aerial(spec, pn):
        role = CABLE
    L0, h = dims(spec, pn, role, placeholder)
    L = length or L0
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(front)
    p.rotate(_angle(d))
    dy = 0.0
    if flip:
        # espejo: lo de arriba sigue arriba aunque apunte al revés (la
        # traba del receptáculo del lado de la del enchufe)
        p.scale(1, -1)
    if placeholder or spec is None:
        fg, a, b, hh = _placeholder(p, L, h)
        label = "?" if text is None else text
    else:
        fn = _DRAW.get(family(spec, pn), _generic)
        fg, a, b, hh, *rest = fn(_Shaded(p, h, cover), spec, L, h, role)
        dy = rest[0] if rest else 0.0      # rótulo fuera del eje
        label = short_label(spec, pn) if text is None else text
    if flip:
        p.scale(1, -1)
        dy = -dy
    p.translate(0, dy)
    _fit_text(p, a, b, hh, label, fg, placeholder, _angle(d))
    p.restore()
    return L


def coupling_of(spec: FaceSpec | None, pn: str) -> str:
    """Acople del conector: el elegido en la librería o, si no, el de su
    familia (M12 / IP67 roscados, Deutsch y CEE a presión)."""
    if spec is None:
        return ""
    if spec.coupling:
        return spec.coupling
    fam = family(spec, pn)
    if fam in ("m12", "ip67"):
        return "thread"
    if fam == "deutsch":
        return "female-in"
    if fam == "cee":
        return "male-in"
    return "butt"


def pair_coupling(a: FaceSpec | None, a_pn: str, b: FaceSpec | None,
                  b_pn: str) -> str:
    """Acople de un par: si uno lo tiene elegido manda ése; si no, el de
    la familia cuando los dos son de la misma."""
    if a is None or b is None:
        return "butt"
    for spec in (a, b):
        if spec.coupling:
            return spec.coupling
    ca, cb = coupling_of(a, a_pn), coupling_of(b, b_pn)
    if ca == "thread" and cb == "thread":
        return "thread"
    if ca == cb and family(a, a_pn) == family(b, b_pn):
        return ca
    return "butt"


def thread_cover(spec: FaceSpec | None, pn: str, ln: float,
                 cable: bool = False) -> float:
    """Cuánto del frente del macho tapa la tuerca del hembra. En un
    receptáculo de panel, toda la rosca de afuera; en un macho de cable,
    sólo la rosca corta de su frente."""
    if cable:
        return ln * 0.10
    if spec is not None and family(spec, pn) == "ip67" \
            and not spec.coupling:
        return ln * 0.65
    return ln * HEX_AT


def engage(spec: FaceSpec | None, pn: str, ld: float) -> float:
    """Cuánto del frente del conector del equipo queda tapado por la
    tuerca de acople del de cable una vez enroscados (camisa y rosca)."""
    if coupling_of(spec, pn) != "thread":
        return 0.0
    return thread_cover(spec, pn, ld, cable=is_aerial(spec, pn))


def insertion(dev_spec, dev_pn: str, ld: float, cab_spec, cab_pn: str,
              lc: float) -> float:
    """Cuánto entra el conector de cable *dentro* del del equipo (DT: el
    enchufe en la boca del receptáculo; CEE: la camisa de la clavija en la
    base)."""
    if dev_spec is None or cab_spec is None:
        return 0.0
    kind = pair_coupling(dev_spec, dev_pn, cab_spec, cab_pn)
    if kind == "female-in" and dev_spec.gender == MALE \
            and cab_spec.gender != MALE:
        return ld * 0.46
    if kind == "male-in" and cab_spec.gender == MALE:
        return lc * 0.2
    return 0.0


def mated_reach(dev_spec, dev_pn: str, cab_spec, cab_pn: str, ld: float,
                lc: float, unknown: bool = False) -> float:
    """Lo que devuelve ``draw_mated`` con el de cable enchufado, sin
    dibujarlo."""
    if unknown or not cab_pn:
        return lc
    if engage(dev_spec, dev_pn, ld) > 0 and pair_coupling(
            dev_spec, dev_pn, cab_spec, cab_pn) == "thread":
        return lc
    return lc - (insertion(dev_spec, dev_pn, ld, cab_spec, cab_pn, lc)
                 or insertion(cab_spec, cab_pn, lc, dev_spec, dev_pn, ld))


def draw_mated(p: QPainter, front: QPointF, d: tuple[float, float],
               dev_spec, dev_pn: str, cab_spec, cab_pn: str,
               ld: float, lc: float, dev_ph: bool = False,
               cab_ph: bool = False, used: bool = True) -> float:
    """Conector del equipo (frente en ``front``, la pared hacia -d) y, si
    ``used``, el del cable enchufado como queda de verdad:

    * roscados (M12, IP67): la tuerca de acople del cable avanza sobre la
      rosca del equipo y la tapa;
    * a presión (DT, CEE): el frente del de cable entra en la boca del
      equipo y queda oculto.

    Devuelve dónde termina, desde ``front``, la parte de atrás del de
    cable (0 si no hay cable)."""
    vx, vy = d
    real = used and cab_pn and not (dev_ph or cab_ph)
    ov = engage(dev_spec, dev_pn, ld) if real else 0.0
    if ov > 0 and pair_coupling(dev_spec, dev_pn, cab_spec,
                                cab_pn) != "thread":
        ov = 0.0
    ins = insertion(dev_spec, dev_pn, ld, cab_spec, cab_pn, lc) \
        if real and not ov else 0.0

    up = vx < 0         # hacia la izquierda es el de cable el que se espeja

    def device(text=None):
        draw_side(p, front, (-vx, -vy), dev_spec, dev_pn, dev_ph,
                  text=text, length=ld, role=DEVICE, flip=not up)

    if not used:
        device()
        return 0.0
    # al revés: el del equipo es el que entra en la boca del de cable
    back = insertion(cab_spec, cab_pn, lc, dev_spec, dev_pn, ld) \
        if real and not ov and not ins else 0.0
    if back:
        device("")
        start = QPointF(front.x() - vx * back, front.y() - vy * back)
        draw_side(p, start, (vx, vy), cab_spec, cab_pn, cab_ph, length=lc,
                  flip=up)
        return lc - back
    if ins:
        # primero el de cable (queda adentro), encima el del equipo
        start = QPointF(front.x() - vx * ins, front.y() - vy * ins)
        draw_side(p, start, (vx, vy), cab_spec, cab_pn, cab_ph, length=lc,
                  text="", flip=up)
        device()
        return lc - ins
    device()
    start = QPointF(front.x() - vx * ov, front.y() - vy * ov)
    draw_side(p, start, (vx, vy), cab_spec, cab_pn, cab_ph,
              length=lc + ov, cover=ov, flip=up)
    return lc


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
    low, high = -(hh + 6) / 2, (hh + 6) / 2
    if not placeholder and atseries.applies(spec):
        low, high = (v * 1.04 for v in atseries.reach(spec))
    k = min((w - 2) / (L + tail), (h - 2) / (high - low))
    p.translate(1, h / 2 + (high + low) / 2 * k)
    p.scale(k, k)
    draw_cable_stub(p, L - 1, L + tail, 4)
    draw_side(p, QPointF(0, 0), (1.0, 0.0), spec, pn, placeholder)
    p.end()
    return pm


def mated_pixmap(dev_spec: FaceSpec | None, dev_pn: str,
                 cab_spec: FaceSpec | None, cab_pn: str, w: int = 280,
                 h: int = 70, ratio: float = 1.0,
                 dev_placeholder: bool = False,
                 cab_placeholder: bool = False, shell=None) -> QPixmap:
    """Vista previa de un puerto: la pared del equipo, su conector, el del
    cable enchufado y el cable saliendo (como se ve en el esquema). Si el
    primero es aéreo no hay pared: sale de otro cable. ``shell``: (ángulo,
    capuchón, medidas) del backshell que lleva el de cable, o None."""
    pm = QPixmap(round(w * ratio), round(h * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    if shell is not None:
        # (ángulo, capuchón) o (ángulo, capuchón, medidas)
        shell = (tuple(shell) + ({},))[:3]
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        ld, hd = dims(dev_spec, dev_pn, DEVICE, dev_placeholder)
        lc, hc = (dims(cab_spec, cab_pn, CABLE, cab_placeholder) if cab_pn
                  else (0.0, 0.0))
        tail = 18.0 if cab_pn else 0.0
        aerial = not dev_placeholder and is_aerial(dev_spec, dev_pn)
        wall = 18.0 if aerial else 6.0
        along = side = grip = 0.0
        if shell is not None and cab_pn:
            grip = shell_grip(lc)
            along, side = shell_extent(hc, *shell, grip=grip)
            if side:
                tail = 0.0
        total = wall + ld + lc + along + tail
        tall = max(max(hd, hc) * 1.5 + 4, side * 2 + hc)
        k = min((w - 8) / total, (h - 8) / tall)
        p.translate(4 + (w - 8 - total * k) / 2, h / 2 - side * k / 2)
        p.scale(k, k)
        if aerial:
            draw_cable_stub(p, 0, wall + 1, 6, "#6b6b6b")
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3a3a3a"))
            tall = max(hd, hc) * 1.5 + 4
            p.drawRoundedRect(QRectF(0, -tall / 2, wall, tall), 1.5, 1.5)

        back = draw_mated(p, QPointF(wall + ld, 0), (1.0, 0.0), dev_spec, dev_pn,
                          cab_spec, cab_pn, ld, lc, dev_placeholder,
                          cab_placeholder, used=bool(cab_pn))
        if cab_pn and along:
            angle, boot, body = shell
            out, (ox, oy) = draw_backshell(
                p, QPointF(wall + ld + back, 0), (1.0, 0.0), hc, angle, boot,
                overlap=grip, body=body)
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_DestinationOver)
            p.translate(out)
            p.rotate(_angle((ox, oy)))
            draw_cable_stub(p, -1, 18.0, 6, "#6b6b6b")
            p.restore()
        elif cab_pn:
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_DestinationOver)
            draw_cable_stub(p, wall + ld + back - 1, wall + ld + lc + tail, 6,
                            "#6b6b6b")
            p.restore()
    finally:
        # con el pintor abierto Qt se cae al soltar el dibujo
        p.end()
    return pm


# ---------------------------------------------------------------- backshells
# Lo que va detrás del conector del cable: backshell rígido (nylon negro,
# recto o a 90°, con la salida corrugada para el tubo) o capuchón flexible.
# El dibujo es proporcional al alto ``h`` del conector.
SHELL = QColor("#2f312f")
BOOT = QColor("#8e9290")


# cuánto del conector queda adentro del backshell: abraza la parte de
# atrás (el sello) y llega casi hasta la traba
SHELL_GRIP = 0.45


def shell_grip(conn_len: float) -> float:
    return conn_len * SHELL_GRIP


def shell_size(h: float, angle: int = 180, boot: bool = False,
               body: dict | None = None) -> tuple[float, float]:
    """(largo total, alto) del backshell visto de lado: del plano si se
    verificaron sus medidas (``body``), si no proporcional al alto ``h``
    del conector."""
    body = body or {}
    if body.get("length") and body.get("height"):
        return float(body["length"]), float(body["height"])
    if boot:
        return h * 1.4, h * 1.12
    if angle == 90:
        return h * 1.6, h * 1.16
    return h * 2.1, h * 1.16


def shell_extent(h: float, angle: int = 180, boot: bool = False,
                 body: dict | None = None, grip: float = 0.0
                 ) -> tuple[float, float]:
    """(a lo largo del eje, hacia el costado) que sobresale, desde la parte
    de atrás del conector hasta donde sale el cable. ``grip``: cuánto del
    conector queda adentro."""
    length, height = shell_size(h, angle, boot, body)
    if angle == 90 and not boot:
        return max(height * 0.5, length - grip - height * 0.4), height * 0.82
    return max(height * 0.4, length - grip), 0.0


def draw_backshell(p: QPainter, start: QPointF, d: tuple[float, float],
                   h: float, angle: int = 180, boot: bool = False,
                   turn: int = 1, overlap: float = 0.0,
                   body: dict | None = None, grip: float | None = None):
    """Dibuja el backshell encima de la parte de atrás del conector:
    ``start`` es donde termina el conector y ``overlap`` cuánto de él queda
    adentro; sale hacia ``d`` y, a 90°, dobla hacia ``turn`` (+1 o -1, a la
    izquierda o la derecha de ``d``). ``h`` es el alto del conector; las
    medidas son las del plano (``body``) si están. ``grip``: cuánto del
    conector abraza según el recorrido del cable (por omisión
    ``overlap``); lo que sobre de ``overlap`` solo alarga el cuerpo hacia
    atrás y no corre la salida. Devuelve (punto de salida del cable,
    dirección de salida)."""
    vx, vy = d
    along, side = shell_extent(h, angle, boot, body,
                               overlap if grip is None else grip)
    hh = shell_size(h, angle, boot, body)[1]      # alto del backshell
    x0 = -overlap
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(start)
    p.rotate(_angle(d))
    if turn < 0:
        p.scale(1, -1)
    sp = _Shaded(p, hh)
    if boot:
        # capuchón: goma que abraza el conector y se angosta hasta el cable
        sp.setPen(_pen(_mix(BOOT, QColor("#000000"), 0.45), 0.6))
        sp.setBrush(BOOT)
        L = along - x0
        neck = x0 + L * 0.45
        path = QPainterPath(QPointF(x0, -hh / 2))
        path.lineTo(neck, -hh / 2)
        path.cubicTo(QPointF(neck + L * 0.25, -hh * 0.45),
                     QPointF(neck + L * 0.3, -hh * 0.25),
                     QPointF(along, -hh * 0.22))
        path.lineTo(along, hh * 0.22)
        path.cubicTo(QPointF(neck + L * 0.3, hh * 0.25),
                     QPointF(neck + L * 0.25, hh * 0.45),
                     QPointF(neck, hh / 2))
        path.lineTo(x0, hh / 2)
        path.closeSubpath()
        sp.drawPath(path)
        _ribs(p, neck + L * 0.05, neck + L * 0.4, -hh * 0.32, hh * 0.32,
              hh * 0.1, _mix(BOOT, QColor("#000000"), 0.3))
        p.restore()
        return QPointF(start.x() + vx * along, start.y() + vy * along), d
    edge = _mix(SHELL, QColor("#000000"), 0.5)
    rib = QColor("#151615")
    sp.setPen(_pen(edge, 0.6))
    sp.setBrush(SHELL)
    tube = hh * 0.5
    if angle == 90:
        # cuerpo que abraza el conector y el codo hacia el costado
        bend = along - tube / 2
        sp.drawRoundedRect(QRectF(x0, -hh / 2, bend - x0, hh), 2, 2)
        path = QPainterPath(QPointF(bend - 1, -hh * 0.43))
        path.quadTo(QPointF(along + tube / 2, -hh * 0.43),
                    QPointF(along + tube / 2, hh * 0.3))
        path.lineTo(along + tube / 2, side - hh * 0.18)
        path.lineTo(along - tube / 2, side - hh * 0.18)
        path.lineTo(along - tube / 2, hh * 0.43)
        path.lineTo(bend - 1, hh * 0.43)
        path.closeSubpath()
        sp.drawPath(path)
        # salida corrugada, hacia el costado
        y0 = side - hh * 0.26
        sp.drawRoundedRect(QRectF(along - tube / 2 - 0.6, y0,
                                  tube + 1.2, hh * 0.26), 1, 1)
        p.setPen(_pen(rib, 0.6))
        y = y0 + hh * 0.06
        while y < side:
            p.drawLine(QPointF(along - tube / 2, y),
                       QPointF(along + tube / 2, y))
            y += hh * 0.08
        p.restore()
        sgn = 1 if turn >= 0 else -1
        # perpendicular a d, del lado de ``turn``
        nx, ny = -vy * sgn, vx * sgn
        return (QPointF(start.x() + vx * along + nx * side,
                        start.y() + vy * along + ny * side), (nx, ny))
    # recto: cuerpo, cono y la salida corrugada para el tubo
    L = along - x0
    b1 = x0 + L * 0.62
    b2 = x0 + L * 0.74
    sp.drawRoundedRect(QRectF(x0, -hh / 2, b1 - x0, hh), 2, 2)
    _poly(sp, [(b1 - 0.5, -hh * 0.44), (b2, -tube / 2), (b2, tube / 2),
               (b1 - 0.5, hh * 0.44)])
    sp.drawRoundedRect(QRectF(b2 - 0.5, -tube / 2 - 0.6, along - b2 + 0.5,
                              tube + 1.2), 1, 1)
    _ribs(p, b2, along, -tube / 2, tube / 2, hh * 0.08, rib)
    p.restore()
    return QPointF(start.x() + vx * along, start.y() + vy * along), d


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
    return d, d * 0.85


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
    # poliamida gris claro (o latón niquelado en las NPT), como los
    # prensaestopas reales: cuerpo hexagonal estriado contra la pared,
    # tuerca de cierre estriada y cúpula redondeada por donde sale el cable
    body = METAL if family == "NPT" else QColor("#e2e3e0")
    groove = _mix(body, QColor("#000000"), 0.3)
    nl = L * 0.3
    _hex(p, 0, nl, h, body)
    raw = p._p if isinstance(p, _Shaded) else p
    g = QColor(groove)
    g.setAlpha(110)
    raw.setPen(QPen(g, 0.25))
    for k in range(1, 6):                      # estrías a lo largo
        y = -h / 2 + h * k / 6
        raw.drawLine(QPointF(0.5, y), QPointF(nl - 0.5, y))
    cap0, cap1 = nl + L * 0.03, L * 0.68
    _hex(p, cap0, cap1 - cap0, h * 0.94, body)
    for k in range(1, 8):
        y = -h * 0.47 + h * 0.94 * k / 8
        raw.drawLine(QPointF(cap0 + 0.5, y), QPointF(cap1 - 0.5, y))
    dh = h * 0.86
    p.setPen(_mix(body, QColor("#000000"), 0.4))
    p.setBrush(body)
    dome = QPainterPath()
    dome.moveTo(cap1 - 0.3, -dh / 2)
    dome.quadTo(L, -dh / 2, L, -dh * 0.2)
    dome.lineTo(L, dh * 0.2)
    dome.quadTo(L, dh / 2, cap1 - 0.3, dh / 2)
    dome.closeSubpath()
    p.drawPath(dome)
    if text:
        ang = _angle(d)
        vertical = abs(math.sin(math.radians(ang))) > 0.5
        avail = (h if vertical else L) * 0.8
        ref = _font(20, True)
        fm = QFontMetricsF(ref)
        w = fm.horizontalAdvance(text)
        k = min(avail / max(w, 1.0), 9.0 / 20.0)
        raw.translate(L / 2, 0)
        raw.rotate(-ang)
        raw.scale(k, k)
        box = QRectF(-w / 2 - 3, -fm.height() / 2, w + 6, fm.height())
        # placa lisa bajo el texto: sobre las estrías no se lee
        raw.setPen(Qt.NoPen)
        raw.setBrush(QColor(255, 255, 255, 215))
        raw.drawRoundedRect(box, 3, 3)
        raw.setFont(ref)
        raw.setPen(QColor("#2e2e2c"))
        raw.drawText(box, Qt.AlignCenter, text)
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
