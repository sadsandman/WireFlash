"""Conectores vistos de lado, como en los dibujos de instalación: el cuerpo
del conector con su sello y el cable saliendo por detrás.

Se usan en el modo Sistema, donde solo importa qué conector va con cuál
(D3-M con D3-F, M12 con M12…). El detalle de cada pin queda en el modo
Diagrama, con la cara del conector (``connface``).

Cada dibujo se hace en coordenadas locales: el frente (la cara que encaja
con la pareja) en x = 0 y la parte de atrás, por donde sale el cable, en
x = largo. ``draw_side`` lo ubica y lo gira donde haga falta.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPainter,
                           QPainterPath, QPen)

from .connface import CIRCULAR, FEMALE, MALE, FaceSpec

SEAL = QColor("#d35230")          # sello trasero naranja (Deutsch)
PLACEHOLDER = QColor("#ff6f00")


def _fam(spec: FaceSpec, pn: str) -> str:
    u = (pn or "").upper()
    if spec.family == "deutsch" or u.startswith(("AT0", "ATM0", "ATP0")):
        return "deutsch"
    if spec.family in ("m12", "cee", "dsub"):
        return spec.family
    if u.startswith(("7/8", "M23", "M16")):
        return "m12"
    if spec.shape == CIRCULAR:
        return "round"
    return ""


def short_label(spec: FaceSpec, pn: str) -> str:
    """Rótulo corto del cuerpo: D3-M, D8-F, M12 8F, CEE 16A…"""
    u = (pn or "").upper()
    g = {MALE: "M", FEMALE: "F"}.get(spec.gender, "")
    fam = _fam(spec, pn)
    n = spec.ways
    if fam == "deutsch":
        pre = "D"
        for k, v in (("DTM", "DM"), ("DTP", "DP"), ("HD", "HD"),
                     ("ATM", "AM"), ("ATP", "AP"), ("AT", "A")):
            if u.startswith(k):
                pre = v
                break
        return f"{pre}{n}-{g}" if g else f"{pre}{n}"
    if fam == "m12":
        head = u.split("-")[0] or "M12"
        return f"{head}-{n}{g}"
    if fam == "cee":
        amp = next((t for t in u.split("-") if t.endswith("A")), "")
        return f"CEE {amp}".strip()
    return pn if len(pn) <= 10 else pn[:9] + "…"


def body_height(spec: FaceSpec, pn: str) -> float:
    fam = _fam(spec, pn)
    n = max(1, spec.ways)
    if fam == "cee":
        return 26.0
    if fam in ("m12", "round"):
        return 16.0 if n <= 8 else 19.0
    return 12.0 + min(10.0, 1.4 * n) if n > 2 else 13.0


def body_length(spec: FaceSpec, pn: str) -> float:
    fam = _fam(spec, pn)
    if fam == "cee":
        return 34.0
    if fam in ("m12", "round"):
        return 36.0
    return 30.0 if spec.gender != FEMALE else 26.0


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


def _font(px: float, bold: bool = False) -> QFont:
    f = QFont()
    f.setPixelSize(max(1, round(px)))
    f.setBold(bold)
    return f
PLACEHOLDER_LEN = 24.0


# ---------------------------------------------------------------- formas
def _deutsch(p: QPainter, spec: FaceSpec, L: float, h: float) -> QColor:
    if spec.gender == FEMALE:
        body = QColor("#4f4f4f")
        p.setPen(QPen(QColor("#2b2b2b"), 0.8))
        # brazos de la traba, arriba y abajo
        p.setBrush(QColor("#3c3c3c"))
        for s in (-1, 1):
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
        p.drawRoundedRect(QRectF(0, -h / 2, L - 2, h), 1.5, 1.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ff6d00"))
        p.drawRect(QRectF(L - 2, -h / 2 + 0.5, 1.6, h - 1))
        return QColor("#ffffff")
    body = QColor("#a9aaa4")
    p.setPen(QPen(QColor("#8d8e88"), 0.8))
    # nariz que entra en la hembra
    p.setBrush(QColor("#b6b7af"))
    p.drawRoundedRect(QRectF(0, -h * 0.34, 9, h * 0.68), 1.2, 1.2)
    # brida
    p.setBrush(body)
    p.drawRoundedRect(QRectF(5, -h * 0.6, 8, h * 1.2), 1.2, 1.2)
    p.drawRect(QRectF(12, -h / 2, L - 15, h))
    p.setPen(Qt.NoPen)
    p.setBrush(SEAL)
    p.drawRect(QRectF(L - 3, -h / 2 - 0.5, 3, h + 1))
    return QColor("#ffffff")


def _circular(p: QPainter, spec: FaceSpec, L: float, h: float) -> QColor:
    nut = L * 0.38
    if spec.gender == MALE:
        # rosca macho: más angosta, se ve el hilo
        p.setPen(QPen(QColor("#7d6a2a"), 0.6))
        p.setBrush(QColor("#c9a227"))
        p.drawRect(QRectF(0, -h * 0.32, nut, h * 0.64))
        p.setPen(QPen(QColor("#8a7424"), 0.6))
        x = 1.5
        while x < nut - 1:
            p.drawLine(QPointF(x, -h * 0.32), QPointF(x + 1.6, h * 0.32))
            x += 2.4
    else:
        # tuerca de acople moleteada
        p.setPen(QPen(QColor("#6e6e6e"), 0.8))
        p.setBrush(QColor("#bdbdbd"))
        p.drawRoundedRect(QRectF(0, -h / 2, nut, h), 1.5, 1.5)
        p.setPen(QPen(QColor("#8f8f8f"), 0.6))
        x = 2.0
        while x < nut - 1:
            p.drawLine(QPointF(x, -h / 2 + 1.5), QPointF(x, h / 2 - 1.5))
            x += 2.2
    # cuerpo y bota
    p.setPen(QPen(QColor("#111111"), 0.8))
    p.setBrush(QColor("#2e2e2e"))
    boot = QPainterPath()
    boot.moveTo(nut, -h * 0.4)
    boot.lineTo(L * 0.72, -h * 0.4)
    boot.lineTo(L, -h * 0.26)
    boot.lineTo(L, h * 0.26)
    boot.lineTo(L * 0.72, h * 0.4)
    boot.lineTo(nut, h * 0.4)
    boot.closeSubpath()
    p.drawPath(boot)
    return QColor("#ffffff")


def _cee(p: QPainter, spec: FaceSpec, L: float, h: float) -> QColor:
    col = QColor(spec.color if spec.color not in ("", "#455a64")
                 else "#c62828")
    p.setPen(QPen(col.darker(150), 0.9))
    p.setBrush(col.darker(115))
    p.drawRoundedRect(QRectF(0, -h / 2, L * 0.3, h), 3, 3)     # collar
    p.setBrush(col)
    path = QPainterPath()
    path.moveTo(L * 0.28, -h * 0.44)
    path.lineTo(L * 0.8, -h * 0.38)
    path.lineTo(L, -h * 0.22)
    path.lineTo(L, h * 0.22)
    path.lineTo(L * 0.8, h * 0.38)
    path.lineTo(L * 0.28, h * 0.44)
    path.closeSubpath()
    p.drawPath(path)
    return QColor("#ffffff")


def _generic(p: QPainter, spec: FaceSpec, L: float, h: float) -> QColor:
    col = QColor(spec.color or "#455a64")
    p.setPen(QPen(col.darker(160), 0.8))
    p.setBrush(col.lighter(125))
    p.drawRoundedRect(QRectF(0, -h * 0.36, 7, h * 0.72), 1.2, 1.2)
    p.setBrush(col)
    p.drawRoundedRect(QRectF(5, -h / 2, L - 5, h), 2, 2)
    return QColor("#ffffff") if col.lightness() < 150 else QColor("#212121")


def _placeholder(p: QPainter, L: float, h: float) -> QColor:
    p.setPen(QPen(PLACEHOLDER, 1.4, Qt.DashLine))
    p.setBrush(QColor("#fff3e0"))
    p.drawRoundedRect(QRectF(0, -h / 2, L, h), 2, 2)
    return PLACEHOLDER


# ---------------------------------------------------------------- público
def side_length(spec: FaceSpec | None, pn: str, placeholder: bool = False
                ) -> float:
    if placeholder or spec is None:
        return PLACEHOLDER_LEN
    return body_length(spec, pn)


def _angle(d: tuple[float, float]) -> float:
    return math.degrees(math.atan2(d[1], d[0]))


def draw_side(p: QPainter, front: QPointF, d: tuple[float, float],
              spec: FaceSpec | None, pn: str, placeholder: bool = False,
              text: str | None = None, length: float | None = None
              ) -> float:
    """Dibuja el conector con el frente en ``front`` y la parte de atrás
    hacia ``d`` (vector unitario). Devuelve su largo."""
    L = length or side_length(spec, pn, placeholder)
    h = 16.0 if (placeholder or spec is None) else body_height(spec, pn)
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(front)
    p.rotate(_angle(d))
    if placeholder or spec is None:
        fg = _placeholder(p, L, h)
        label = "?" if text is None else text
    else:
        fam = _fam(spec, pn)
        if fam == "deutsch":
            fg = _deutsch(p, spec, L, h)
        elif fam in ("m12", "round"):
            fg = _circular(p, spec, L, h)
        elif fam == "cee":
            fg = _cee(p, spec, L, h)
        else:
            fg = _generic(p, spec, L, h)
        label = short_label(spec, pn) if text is None else text
    # zona del cuerpo donde cabe el rótulo (sin la nariz, la tuerca ni
    # el sello): el texto se achica hasta caber entero ahí dentro
    if placeholder or spec is None:
        a, b, hh = 2.0, L - 2.0, h * 0.8
    else:
        fam = _fam(spec, pn)
        if fam == "deutsch":
            a, b = ((1.5, L - 3.0) if spec.gender == FEMALE
                    else (6.0, L - 3.5))
            hh = h * 0.8
        elif fam in ("m12", "round"):
            a, b, hh = L * 0.38 + 1.0, L * 0.86, h * 0.62
        elif fam == "cee":
            a, b, hh = L * 0.3, L * 0.95, h * 0.55
        else:
            a, b, hh = 6.0, L - 1.5, h * 0.8
    _fit_text(p, a, b, hh, label, fg, placeholder, _angle(d))
    p.restore()
    return L


def _fit_text(p: QPainter, a: float, b: float, hh: float, label: str,
              color: QColor, bold: bool, ang: float) -> None:
    """Escribe ``label`` entre x = a y x = b (alto ``hh``), centrado y
    siempre legible: de abajo hacia arriba en los verticales, como en los
    planos."""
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


def draw_gland_side(p: QPainter, base: QPointF, d: tuple[float, float],
                    family: str = "", size: str = "") -> float:
    """Prensaestopas de lado: tuerca en la pared y la cúpula por donde
    entra el cable. Su tamaño sigue la rosca (PG7 chico, PG29 grande)."""
    h, L = gland_dims(size)
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(base)
    p.rotate(_angle(d))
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
    p.restore()
    return L
