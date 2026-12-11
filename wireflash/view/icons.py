"""Iconos vectoriales generados en runtime (sin archivos externos).

Cada funcion devuelve un QIcon dibujado con QPainter sobre un QPixmap
transparente, con estilo plano tipo KiCad. Se usan colores de tono medio para
que contrasten tanto en una barra clara como oscura. Asi la barra de
herramientas no depende de recursos en disco y es facil agregar mas iconos.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF)

_SZ = 24


def _make(draw) -> QIcon:
    pm = QPixmap(_SZ, _SZ)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    draw(p)
    p.end()
    return QIcon(pm)


def _stroke(p, color, w=1.7):
    pen = QPen(QColor(color), w)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


# --- archivo / proyecto ---------------------------------------------------
def new_icon() -> QIcon:
    def d(p):
        _stroke(p, "#1976d2")
        path = QPainterPath()
        path.moveTo(6, 3); path.lineTo(14, 3); path.lineTo(18, 7)
        path.lineTo(18, 21); path.lineTo(6, 21); path.closeSubpath()
        p.drawPath(path)
        p.drawLine(14, 3, 14, 7); p.drawLine(14, 7, 18, 7)
    return _make(d)


def open_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#ef6c00"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QBrush(QColor("#ffb74d")))
        path = QPainterPath()
        path.moveTo(3, 7); path.lineTo(9, 7); path.lineTo(11, 9)
        path.lineTo(21, 9); path.lineTo(21, 19); path.lineTo(3, 19)
        path.closeSubpath()
        p.drawPath(path)
    return _make(d)


def save_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#00838f"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QBrush(QColor("#4dd0e1")))
        path = QPainterPath()
        path.moveTo(4, 4); path.lineTo(18, 4); path.lineTo(20, 6)
        path.lineTo(20, 20); path.lineTo(4, 20); path.closeSubpath()
        p.drawPath(path)
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawRect(QRectF(8, 4, 8, 6))      # obturador
        p.drawRect(QRectF(7, 13, 10, 7))    # etiqueta
    return _make(d)


def pdf_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#c62828"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QBrush(QColor("#ef9a9a")))
        path = QPainterPath()
        path.moveTo(6, 3); path.lineTo(14, 3); path.lineTo(18, 7)
        path.lineTo(18, 21); path.lineTo(6, 21); path.closeSubpath()
        p.drawPath(path)
        f = p.font(); f.setPointSize(6); f.setBold(True); p.setFont(f)
        p.setPen(QColor("#b71c1c"))
        p.drawText(QRectF(4, 11, 16, 9), Qt.AlignCenter, "PDF")
    return _make(d)


def svg_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#6a1b9a"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QBrush(QColor("#ce93d8")))
        path = QPainterPath()
        path.moveTo(6, 3); path.lineTo(14, 3); path.lineTo(18, 7)
        path.lineTo(18, 21); path.lineTo(6, 21); path.closeSubpath()
        p.drawPath(path)
        f = p.font(); f.setPointSize(6); f.setBold(True); p.setFont(f)
        p.setPen(QColor("#4a148c"))
        p.drawText(QRectF(4, 11, 16, 9), Qt.AlignCenter, "SVG")
    return _make(d)


# --- texto libre (anotaciones) ---------------------------------------------
def text_icon() -> QIcon:
    def d(p):
        f = p.font(); f.setPointSize(13); f.setBold(True); p.setFont(f)
        p.setPen(QColor("#455a64"))
        p.drawText(QRectF(2, 2, 20, 17), Qt.AlignCenter, "T")
        # cursor de inserción a la derecha
        p.setPen(QPen(QColor("#1976d2"), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(17, 6, 17, 18)
        p.drawLine(15, 6, 19, 6)
        p.drawLine(15, 18, 19, 18)
    return _make(d)


# --- vista previa de impresión -------------------------------------------
def preview_icon() -> QIcon:
    def d(p):
        # hoja
        p.setPen(QPen(QColor("#455a64"), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QBrush(QColor("#eceff1")))
        path = QPainterPath()
        path.moveTo(5, 3); path.lineTo(13, 3); path.lineTo(17, 7)
        path.lineTo(17, 20); path.lineTo(5, 20); path.closeSubpath()
        p.drawPath(path)
        # lupa
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#1976d2"), 1.8))
        p.drawEllipse(QRectF(11, 11, 7, 7))
        p.setPen(QPen(QColor("#1976d2"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(17, 17, 21, 21)
    return _make(d)


# --- voltear (mirror) -----------------------------------------------------
def _flip(p, horizontal: bool):
    p.setPen(QPen(QColor("#90a4ae"), 1.0, Qt.DashLine))
    if horizontal:
        p.drawLine(12, 3, 12, 21)
    else:
        p.drawLine(3, 12, 21, 12)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor("#2e7d32")))
    if horizontal:
        p.drawPolygon(QPolygonF([QPointF(10, 7), QPointF(10, 17), QPointF(3, 12)]))
        p.drawPolygon(QPolygonF([QPointF(14, 7), QPointF(14, 17), QPointF(21, 12)]))
    else:
        p.drawPolygon(QPolygonF([QPointF(7, 10), QPointF(17, 10), QPointF(12, 3)]))
        p.drawPolygon(QPolygonF([QPointF(7, 14), QPointF(17, 14), QPointF(12, 21)]))


# --- actualizar / sincronizar desde librerías ----------------------------
def sync_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#00838f"), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        rect = QRectF(5, 5, 14, 14)
        p.drawArc(rect, 55 * 16, 150 * 16)     # arco superior
        p.drawArc(rect, 235 * 16, 150 * 16)    # arco inferior
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("#00838f")))
        # puntas de flecha en los extremos para sugerir el giro
        p.drawPolygon(QPolygonF([QPointF(18.5, 6.0), QPointF(20.0, 11.0),
                                 QPointF(14.8, 9.6)]))
        p.drawPolygon(QPolygonF([QPointF(5.5, 18.0), QPointF(4.0, 13.0),
                                 QPointF(9.2, 14.4)]))
    return _make(d)


def flip_h_icon() -> QIcon:
    return _make(lambda p: _flip(p, True))


def flip_v_icon() -> QIcon:
    return _make(lambda p: _flip(p, False))


# --- encajar hoja ---------------------------------------------------------
def fit_icon() -> QIcon:
    def d(p):
        _stroke(p, "#455a64", 1.6)
        p.drawRect(QRectF(4, 5, 16, 14))
        p.setPen(QPen(QColor("#2e7d32"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        # flechas hacia las esquinas
        p.drawLine(8, 9, 11, 12); p.drawLine(8, 9, 8, 11); p.drawLine(8, 9, 10, 9)
        p.drawLine(16, 15, 13, 12); p.drawLine(16, 15, 16, 13); p.drawLine(16, 15, 14, 15)
    return _make(d)


# --- modos diagrama / armado (estilo esquema-PCB de KiCad) -----------------
def diagram_icon() -> QIcon:
    def d(p):
        _stroke(p, "#455a64", 1.6)
        p.drawRect(QRectF(3, 5, 6, 6))
        p.drawRect(QRectF(15, 13, 6, 6))
        p.setPen(QPen(QColor("#1976d2"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(9, 8, 12, 8); p.drawLine(12, 8, 12, 16); p.drawLine(12, 16, 15, 16)
    return _make(d)


def crimp_icon() -> QIcon:
    def d(p):
        # hilo que remata en un terminal crimpado (burbuja de pin)
        p.setPen(QPen(QColor("#e53935"), 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(3, 12, 10, 12)
        p.setPen(QPen(QColor("#455a64"), 1.4))
        p.setBrush(QBrush(QColor("#f6b26b")))
        p.drawEllipse(QRectF(10, 8, 8, 8))
        _stroke(p, "#455a64", 1.4)
        p.drawLine(20, 9, 20, 15)
    return _make(d)


def build_icon() -> QIcon:
    def d(p):
        # cable al centro con conductores abanicados a ambos lados
        p.setPen(QPen(QColor("#455a64"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QBrush(QColor(69, 90, 100, 40)))
        p.drawRoundedRect(QRectF(9, 6, 6, 12), 2, 2)
        for y, col in ((8, "#e53935"), (12, "#43a047"), (16, "#1e88e5")):
            p.setPen(QPen(QColor(col), 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, y, 9, y)
            p.drawLine(15, y, 21, y)
    return _make(d)


def install_icon() -> QIcon:
    def d(p):
        # caja/tablero con riel DIN, dos equipos y un hilo
        p.setPen(QPen(QColor("#8d5524"), 1.4))
        p.setBrush(QBrush(QColor("#c87533")))
        p.drawRoundedRect(QRectF(3, 2.5, 18, 19), 2, 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("#e8dfb0")))
        p.drawRect(QRectF(4.5, 10, 15, 4))
        p.setBrush(QBrush(QColor("#f5f5f5")))
        p.setPen(QPen(QColor("#616161"), 0.8))
        p.drawRect(QRectF(6, 6.5, 4.5, 11))
        p.drawRect(QRectF(12.5, 6.5, 4.5, 11))
        p.setPen(QPen(QColor("#e53935"), 1.6, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath(QPointF(8.2, 17.5))
        path.lineTo(8.2, 19.5)
        path.lineTo(14.8, 19.5)
        path.lineTo(14.8, 17.5)
        p.drawPath(path)
    return _make(d)


def system_icon() -> QIcon:
    def d(p):
        # dos cajas unidas por un cable y un equipo de campo
        p.setPen(QPen(QColor("#455a64"), 1.2))
        p.setBrush(QBrush(QColor("#cfd8dc")))
        p.drawRoundedRect(QRectF(2, 3, 8, 9), 1.5, 1.5)
        p.drawRoundedRect(QRectF(14, 3, 8, 9), 1.5, 1.5)
        p.setBrush(QBrush(QColor("#fff59d")))
        p.drawRoundedRect(QRectF(8, 16, 8, 6), 1.5, 1.5)
        p.setPen(QPen(QColor("#212121"), 1.6, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath(QPointF(6, 12))
        path.lineTo(6, 14)
        path.lineTo(18, 14)
        path.lineTo(18, 12)
        p.drawPath(path)
        p.drawLine(QPointF(12, 14), QPointF(12, 16))
    return _make(d)


# --- herramientas de Sistema / Instalación ---------------------------------
def select_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#263238"), 1.2, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        p.setBrush(QBrush(QColor("#eceff1")))
        p.drawPolygon(QPolygonF([QPointF(6, 3), QPointF(6, 19),
                                 QPointF(10, 15.5), QPointF(13, 21),
                                 QPointF(15.5, 20), QPointF(12.5, 14.5),
                                 QPointF(17.5, 14)]))
    return _make(d)


def cable_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#00897b"), 3.0, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        path = QPainterPath(QPointF(4, 18))
        path.cubicTo(QPointF(10, 18), QPointF(14, 6), QPointF(20, 6))
        p.drawPath(path)
        p.setPen(QPen(QColor("#455a64"), 1.0))
        p.setBrush(QBrush(QColor("#ff8f00")))
        p.drawEllipse(QPointF(4, 18), 2.6, 2.6)
        p.drawEllipse(QPointF(20, 6), 2.6, 2.6)
    return _make(d)


def enclosure_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#616161"), 1.2))
        p.setBrush(QBrush(QColor("#c4c3c4")))
        p.drawRoundedRect(QRectF(5, 3, 14, 16), 1.5, 1.5)
        p.setBrush(QBrush(QColor("#404040")))
        p.setPen(Qt.NoPen)
        p.drawRect(QRectF(2.5, 5, 2.5, 12))
        p.drawRect(QRectF(19, 5, 2.5, 12))
        p.setPen(QPen(QColor("#9a9a96"), 0.8))
        p.setBrush(QBrush(QColor("#f1f1ec")))
        p.drawRect(QRectF(8, 19, 3, 2.5))
        p.drawRect(QRectF(13, 19, 3, 2.5))
    return _make(d)


def device_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#212121"), 1.2))
        p.setBrush(QBrush(QColor("#424242")))
        p.drawRoundedRect(QRectF(3, 9, 18, 12), 2.5, 2.5)
        p.setBrush(QBrush(QColor("#ff8f00")))
        p.setPen(QPen(QColor("#e65100"), 0.8))
        p.drawRect(QRectF(9.5, 3, 5, 6))
    return _make(d)


def joint_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#00897b"), 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(2, 12), QPointF(7, 12))
        p.drawLine(QPointF(17, 12), QPointF(22, 12))
        p.setPen(QPen(QColor("#37474f"), 1.0))
        p.setBrush(QBrush(QColor("#78909c")))
        p.drawRoundedRect(QRectF(7, 7.5, 5, 9), 1.2, 1.2)
        p.setBrush(QBrush(QColor("#b0bec5")))
        p.drawRoundedRect(QRectF(12, 7.5, 5, 9), 1.2, 1.2)
    return _make(d)


def port_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#616161"), 1.0))
        p.setBrush(QBrush(QColor("#c4c3c4")))
        p.drawRect(QRectF(3, 3, 18, 9))
        p.setPen(QPen(QColor("#9a9a96"), 0.9))
        p.setBrush(QBrush(QColor("#f1f1ec")))
        p.drawRect(QRectF(8.5, 12, 7, 3))
        path = QPainterPath(QPointF(9, 15))
        path.lineTo(9, 18)
        path.quadTo(12, 21, 15, 18)
        path.lineTo(15, 15)
        p.drawPath(path)
        p.setPen(QPen(QColor("#2e7d32"), 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(18, 16), QPointF(22, 16))
        p.drawLine(QPointF(20, 14), QPointF(20, 18))
    return _make(d)


def delete_icon() -> QIcon:
    def d(p):
        _stroke(p, "#c62828", 1.6)
        p.drawLine(5, 7, 19, 7)
        p.drawLine(10, 4, 14, 4)
        path = QPainterPath(QPointF(7, 7))
        path.lineTo(8, 20)
        path.lineTo(16, 20)
        path.lineTo(17, 7)
        p.drawPath(path)
        p.drawLine(10.5, 10, 10.5, 17)
        p.drawLine(13.5, 10, 13.5, 17)
    return _make(d)


def open_down_icon() -> QIcon:
    def d(p):
        _stroke(p, "#455a64", 1.5)
        p.drawRect(QRectF(4, 13, 16, 8))
        p.setPen(QPen(QColor("#1976d2"), 2.0, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        p.drawLine(12, 3, 12, 15)
        p.drawLine(8, 11, 12, 15)
        p.drawLine(16, 11, 12, 15)
    return _make(d)


def generate_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#616161"), 1.0))
        p.setBrush(QBrush(QColor("#cfd8dc")))
        p.drawRoundedRect(QRectF(2, 3, 8, 8), 1.2, 1.2)
        p.setBrush(QBrush(QColor("#c87533")))
        p.drawRoundedRect(QRectF(14, 13, 8, 8), 1.2, 1.2)
        p.setBrush(QBrush(QColor("#fafafa")))
        p.drawRoundedRect(QRectF(2, 14, 8, 7), 1.2, 1.2)
        p.setPen(QPen(QColor("#2e7d32"), 1.8, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(11, 7), QPointF(18, 7))
        p.drawLine(QPointF(18, 7), QPointF(18, 11))
        p.drawLine(QPointF(16, 9.5), QPointF(18, 11.5))
        p.drawLine(QPointF(20, 9.5), QPointF(18, 11.5))
        p.drawLine(QPointF(6, 11.5), QPointF(6, 13.5))
    return _make(d)


def drc_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#2e7d32"), 1.3))
        p.setBrush(QBrush(QColor("#c8e6c9")))
        path = QPainterPath(QPointF(12, 2.5))
        path.lineTo(20, 5.5)
        path.lineTo(20, 12)
        path.quadTo(20, 18, 12, 21.5)
        path.quadTo(4, 18, 4, 12)
        path.lineTo(4, 5.5)
        path.closeSubpath()
        p.drawPath(path)
        p.setPen(QPen(QColor("#1b5e20"), 2.0, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        p.drawLine(QPointF(8, 12), QPointF(11, 15))
        p.drawLine(QPointF(11, 15), QPointF(16.5, 8.5))
    return _make(d)


def wire_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#e53935"), 2.2, Qt.SolidLine, Qt.RoundCap,
                      Qt.RoundJoin))
        path = QPainterPath(QPointF(4, 19))
        path.lineTo(4, 10)
        path.lineTo(20, 10)
        path.lineTo(20, 5)
        p.drawPath(path)
        p.setPen(QPen(QColor("#455a64"), 1.0))
        p.setBrush(QBrush(QColor("#b0bec5")))
        p.drawEllipse(QPointF(4, 19), 2.2, 2.2)
        p.drawEllipse(QPointF(20, 5), 2.2, 2.2)
    return _make(d)


def jumper_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#455a64"), 1.0))
        p.setBrush(QBrush(QColor("#cfd8dc")))
        for x in (4, 10, 16):
            p.drawRect(QRectF(x, 11, 4, 9))
        p.setPen(QPen(QColor("#e53935"), 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(6, 8), QPointF(18, 8))
        for x in (6, 12, 18):
            p.drawLine(QPointF(x, 8), QPointF(x, 12))
    return _make(d)


def rail_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#757575"), 1.0))
        p.setBrush(QBrush(QColor("#bdbdbd")))
        p.drawRect(QRectF(2, 9, 20, 6))
        p.setBrush(QBrush(QColor("#eeeeee")))
        for x in (4, 9, 14, 19):
            p.drawRect(QRectF(x, 11, 2, 2))
    return _make(d)


def duct_icon() -> QIcon:
    def d(p):
        p.setPen(QPen(QColor("#9e9e9e"), 1.0))
        p.setBrush(QBrush(QColor("#9e9e9e")))
        p.drawRect(QRectF(2, 7, 20, 10))
        p.setPen(QPen(QColor("#e0e0e0"), 1.4))
        for x in range(4, 22, 3):
            p.drawLine(QPointF(x, 7), QPointF(x, 11))
    return _make(d)


def rotate_icon() -> QIcon:
    def d(p):
        _stroke(p, "#1976d2", 1.8)
        p.drawArc(QRectF(5, 5, 14, 14), 30 * 16, 280 * 16)
        p.drawLine(QPointF(18, 4), QPointF(18.2, 9))
        p.drawLine(QPointF(18.2, 9), QPointF(13.5, 8.5))
    return _make(d)


def library_icon() -> QIcon:
    def d(p):
        for i, col in enumerate(("#1976d2", "#43a047", "#ef6c00")):
            p.setPen(QPen(QColor("#37474f"), 0.8))
            p.setBrush(QBrush(QColor(col)))
            p.drawRect(QRectF(4 + i * 5, 4, 4, 16))
        p.save()
        p.translate(19, 5)
        p.rotate(15)
        p.setBrush(QBrush(QColor("#8e24aa")))
        p.drawRect(QRectF(0, 0, 4, 15))
        p.restore()
    return _make(d)
