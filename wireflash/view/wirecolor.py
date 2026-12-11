"""Dibujo de los colores de hilo, incluidos los de dos colores (base con
raya: blanco/naranja de los pares Ethernet, verde/amarillo de tierra)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

from ..model.harness import color_hex, stripe_hex


def base_color(code: str, default: str = "#888888") -> QColor:
    return QColor(color_hex(code, default))


def stripe_pen(code: str, width: float,
               cap=Qt.FlatCap) -> QPen | None:
    """Raya a trazos sobre el hilo (None si es de un solo color)."""
    s = stripe_hex(code)
    if not s:
        return None
    pen = QPen(QColor(s), width * 0.55, Qt.CustomDashLine, cap,
               Qt.RoundJoin)
    pen.setDashPattern([2.6, 2.2])
    return pen


def fill_shape(p: QPainter, shape: QPainterPath, code: str) -> None:
    """Rellena ``shape`` con la base y rayas diagonales del segundo color."""
    p.save()
    p.fillPath(shape, base_color(code))
    s = stripe_hex(code)
    if s:
        r = shape.boundingRect()
        p.setClipPath(shape, Qt.IntersectClip)
        p.setPen(QPen(QColor(s), max(1.0, min(r.width(), r.height()) * 0.22)))
        step = max(2.5, min(r.width(), r.height()) * 0.6)
        x = r.left() - r.height()
        while x < r.right():
            p.drawLine(QPointF(x, r.bottom()), QPointF(x + r.height(), r.top()))
            x += step
    p.restore()


def fill_rect(p: QPainter, rect: QRectF, code: str) -> None:
    path = QPainterPath()
    path.addRect(QRectF(rect))
    fill_shape(p, path, code)


def swatch_pixmap(code: str, w: int = 14, h: int = 14) -> QPixmap:
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    fill_rect(p, QRectF(0, 0, w, h), code)
    p.end()
    return pm

