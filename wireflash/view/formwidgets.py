"""Piezas pequeñas compartidas por los diálogos: envolver un layout en un
widget y el botón-muestra de color."""

from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QPushButton, QWidget


def wrap_layout(layout):
    w = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    w.setLayout(layout)
    return w


class ColorButton(QPushButton):
    """Botón-muestrario: enseña el color actual y abre el selector al pulsar.
    ``on_change`` se invoca en cada cambio (para refrescar la previsualización)."""

    def __init__(self, color: str, on_change=None, parent=None) -> None:
        super().__init__(parent)
        self._on_change = None
        self.setFixedSize(64, 22)
        self.set_color(color)
        self._on_change = on_change
        self.clicked.connect(self._pick)

    def set_color(self, color: str) -> None:
        self._color = QColor(color).name()
        self.setStyleSheet(f"background:{self._color}; "
                           "border:1px solid #808a93; border-radius:3px;")
        self.setToolTip(self._color)
        if self._on_change is not None:
            self._on_change()

    def color(self) -> str:
        return self._color

    def _pick(self) -> None:
        # OJO: el padre debe ser la VENTANA, no este botón: el botón lleva un
        # stylesheet con su color de fondo y el QColorDialog lo heredaría
        # (salía todo el diálogo pintado de ese color).
        c = QColorDialog.getColor(QColor(self._color), self.window(),
                                  self.tr("Choose color"))
        if c.isValid():
            self.set_color(c.name())
