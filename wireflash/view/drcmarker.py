"""Marcadores del DRC en los lienzos, como los de KiCad: una flecha del
color de la severidad cuya punta señala el problema. Tienen siempre el
mismo tamaño en pantalla; al pasar el mouse muestran el mensaje y con un
clic se elige esa violación en el diálogo del DRC."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem
from shiboken6 import isValid

from ..model import drc as R
from .discard import discard

SEV_COLOR = {R.ERROR: "#e53935", R.WARNING: "#fb8c00", R.INFO: "#1e88e5"}
SIZE = 22.0                      # px en pantalla


def _arrow() -> QPainterPath:
    """Flecha con la punta en (0, 0), apuntando abajo a la izquierda."""
    s = SIZE
    path = QPainterPath(QPointF(0, 0))
    path.lineTo(s * 0.28, -s * 0.72)
    path.lineTo(s * 0.42, -s * 0.52)
    path.lineTo(s * 0.92, -s * 1.02)
    path.lineTo(s * 1.02, -s * 0.92)
    path.lineTo(s * 0.52, -s * 0.42)
    path.lineTo(s * 0.72, -s * 0.28)
    path.closeSubpath()
    return path


_PATH = _arrow()


class DrcMarker(QGraphicsItem):
    def __init__(self, pos: QPointF, issue, text: str, on_click=None):
        super().__init__()
        self.issue = issue
        self.on_click = on_click
        self.setPos(pos)
        self.setZValue(1000)
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(text)
        self.setData(0, "drc-marker")

    def color(self) -> QColor:
        return QColor(SEV_COLOR.get(self.issue.severity, "#9e9e9e"))

    def boundingRect(self) -> QRectF:
        return _PATH.boundingRect().adjusted(-2, -2, 2, 2)

    def shape(self) -> QPainterPath:
        return _PATH

    def paint(self, p, opt, widget=None):
        p.setRenderHint(p.RenderHint.Antialiasing, True)
        c = self.color()
        p.setPen(QPen(c.darker(160), 1.2))
        p.setBrush(c)
        p.drawPath(_PATH)

    def mousePressEvent(self, e):
        if self.on_click is not None:
            self.on_click(self.issue)
        e.accept()


def set_markers(scene, markers, on_click=None) -> None:
    """Pone en ``scene`` los marcadores ``[(QPointF, issue, texto), …]`` y
    quita los anteriores."""
    for it in list(getattr(scene, "_drc_marker_items", [])):
        # la escena pudo borrarlos al rehacerse
        if isValid(it) and it.scene() is scene:
            discard(it)
    items = []
    seen = set()
    for pos, issue, text in markers:
        key = (round(pos.x(), 1), round(pos.y(), 1), issue.code)
        if key in seen:
            continue
        seen.add(key)
        it = DrcMarker(pos, issue, text, on_click)
        scene.addItem(it)
        items.append(it)
    scene._drc_marker_items = items


def markers_of(scene) -> list:
    return [it for it in getattr(scene, "_drc_marker_items", [])
            if isValid(it) and it.scene() is scene]
