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
    return 27.0 if spec.gender != FEMALE else 25.0


GLAND_LEN = 17.0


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
    # rótulo a lo largo del cuerpo, siempre legible (de abajo hacia
    # arriba en los verticales, como en los planos)
    ang = _angle(d) % 360
    flip = 90 <= ang < 270 or abs(ang - 90) < 1
    x0 = 0.0
    if not (placeholder or spec is None) and _fam(spec, pn) in ("m12",
                                                                "round"):
        x0 = L * 0.38             # el rótulo va en el cuerpo, no en la tuerca
    p.translate(x0, 0)
    L -= x0
    p.translate(L / 2, 0)
    if flip:
        p.rotate(180)
    fs = max(6.0, min(10.0, h * 0.62))
    while fs > 6 and QFontMetricsF(_font(fs)).horizontalAdvance(label) > L - 2:
        fs -= 0.5
    f = _font(fs, placeholder)
    p.setFont(f)
    p.setPen(fg)
    p.drawText(QRectF(-L / 2, -h / 2, L, h), Qt.AlignCenter, label)
    p.restore()
    return L + x0


def draw_gland_side(p: QPainter, base: QPointF, d: tuple[float, float],
                    family: str = "") -> float:
    """Prensaestopas de lado: tuerca en la pared y la cúpula por donde
    entra el cable."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(base)
    p.rotate(_angle(d))
    nut = QColor("#d6d6d6") if family == "NPT" else QColor("#e4e4e0")
    p.setPen(QPen(QColor("#9a9a96"), 0.9))
    p.setBrush(nut)
    p.drawRect(QRectF(0, -10, 6, 20))
    p.setBrush(QColor("#f1f1ec"))
    dome = QPainterPath()
    dome.moveTo(5, -8.5)
    dome.lineTo(11, -8)
    dome.quadTo(GLAND_LEN, -7, GLAND_LEN, -4.5)
    dome.lineTo(GLAND_LEN, 4.5)
    dome.quadTo(GLAND_LEN, 7, 11, 8)
    dome.lineTo(5, 8.5)
    dome.closeSubpath()
    p.drawPath(dome)
    p.setPen(QPen(QColor("#c4c4be"), 0.7))
    p.drawLine(QPointF(9, -8), QPointF(9, 8))
    p.restore()
    return GLAND_LEN
