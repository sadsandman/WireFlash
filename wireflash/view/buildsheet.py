"""Hoja de armado por cable (modo Armado, estilo esquema→PCB de KiCad).

Dibujo compartido entre el widget en pantalla y el export PDF/SVG: el cable
al centro con sus conductores de color abanicados hacia los pines de cada
extremo, y debajo la tabla de armado. Todo se genera del diagrama
(``reports.build_sheets``): misma fuente de verdad, otra representación.
"""

from __future__ import annotations

import html

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QScrollArea,
    QSplitter,
    QWidget,
)

from ..model import reports
from .wirecolor import base_color, paint_shield, paint_twist, stripe_pen
from ..model.harness import DRAIN_CODE, twist_groups


def _tr(text: str) -> str:
    return QCoreApplication.translate("buildsheet", text)


def _mm(v: float, dpi: float) -> float:
    return v * dpi / 25.4


def sheet_title(sheet: reports.BuildSheet) -> str:
    if sheet.kind == "loose":
        return _tr("Jumpers / loose wires")
    # el tipo legible ("4H 22AWG") ya suele incluir el calibre: no duplicar
    bits = [sheet.cable_type.strip() or f"AWG {sheet.gauge}"]
    if sheet.length_mm:
        bits.append(f"{sheet.length_mm:g} mm")
    detail = " · ".join(bits)
    title = _tr("Cable {0}").format(sheet.ref)
    return f"{title} — {detail}" if detail else title


def _end_text(end: reports.BuildEnd) -> str:
    return end.label or "—"


def _table_html(sheet: reports.BuildSheet) -> str:
    loose = sheet.kind == "loose"
    cols = ["#", _tr("Color"), "AWG", _tr("From"), _tr("Term."),
            _tr("To"), _tr("Term."), _tr("Signal")]
    if loose:
        cols.append(_tr("Cut from"))
    cols.append(_tr("Length (mm)"))
    head = "<tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in cols) + "</tr>"
    body = []
    for r in sheet.rows:
        cells = [str(r.index), html.escape(r.color), html.escape(r.gauge),
                 html.escape(_end_text(r.a)), html.escape(r.a.terminal),
                 html.escape(_end_text(r.b)), html.escape(r.b.terminal),
                 html.escape(r.signal)]
        if loose:
            cells.append(html.escape(r.origin))
        cells.append(f"{r.length_mm:g}")
        body.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    return ("<table border='1' cellspacing='0' cellpadding='3' width='100%'>"
            + head + "".join(body) + "</table>")


def table_doc(sheet: reports.BuildSheet, content: QRectF,
              pt: int = 9) -> QTextDocument:
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Helvetica", pt))
    doc.setPageSize(QSizeF(content.width(), content.height()))
    doc.setHtml(_table_html(sheet))
    return doc


# ----- gráfico (cable al centro, conductores abanicados) ---------------

_ROW_MM = 7.0        # alto de fila del gráfico
_ROW_MIN_MM = 3.5    # compresión mínima si no cabe
_HEAD_MM = 9.0       # título
_GAP_MM = 3.0


def graphic_height_mm(sheet: reports.BuildSheet) -> float:
    return _HEAD_MM + _GAP_MM + len(sheet.rows) * _ROW_MM + _GAP_MM


def draw_graphic(painter: QPainter, rect: QRectF, dpi: float,
                 sheet: reports.BuildSheet) -> None:
    """Pinta título + gráfico de conductores dentro de ``rect`` (vectorial)."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)

    head_h = _mm(_HEAD_MM, dpi)
    f = QFont("Helvetica", 13)
    f.setBold(True)
    painter.setFont(f)
    painter.setPen(QColor("#222222"))
    painter.drawText(QRectF(rect.x(), rect.y(), rect.width(), head_h),
                     Qt.AlignLeft | Qt.AlignVCenter, sheet_title(sheet))

    rows = sheet.rows
    if not rows:
        painter.restore()
        return
    top = rect.y() + head_h + _mm(_GAP_MM, dpi)
    avail = rect.height() - (top - rect.y()) - _mm(_GAP_MM, dpi)
    row_h = min(_mm(_ROW_MM, dpi),
                max(_mm(_ROW_MIN_MM, dpi), avail / len(rows)))

    w = rect.width()
    x0 = rect.x()
    lbl_w = 0.20 * w                      # columnas de etiquetas de pin
    cab_x0, cab_x1 = x0 + 0.34 * w, x0 + 0.66 * w   # caja del cable
    line_pen_w = max(1.0, _mm(0.6, dpi))

    fs = QFont("Helvetica", 9)
    painter.setFont(fs)

    is_cable = sheet.kind == "cable"
    if is_cable:
        # caja del cable al centro, abarcando todas las filas
        box = QRectF(cab_x0, top, cab_x1 - cab_x0, row_h * len(rows))
        painter.setPen(QPen(QColor("#37474f"), max(1.0, _mm(0.35, dpi))))
        painter.setBrush(QColor(0, 0, 0, 12))
        painter.drawRoundedRect(box, _mm(1.5, dpi), _mm(1.5, dpi))
        painter.setBrush(Qt.NoBrush)
        fb = QFont("Helvetica", 10)
        fb.setBold(True)
        painter.setFont(fb)
        label = sheet.ref
        if sheet.cable_type:
            label += "\n" + sheet.cable_type
        painter.drawText(box.adjusted(_mm(1.5, dpi), 0, -_mm(1.5, dpi), 0),
                         Qt.AlignCenter | Qt.TextWordWrap, label)
        painter.setFont(fs)

    for i, r in enumerate(rows):
        y = top + i * row_h + row_h / 2
        col = base_color(r.color)
        stripe = stripe_pen(r.color, line_pen_w)
        # borde fino oscuro para que el blanco/amarillo se vean en papel
        outline = QPen(QColor("#555555"), line_pen_w + max(1.0, _mm(0.25, dpi)),
                       Qt.SolidLine, Qt.FlatCap)
        wire = QPen(col, line_pen_w, Qt.SolidLine, Qt.FlatCap)

        seg_l = (x0 + lbl_w + _mm(1, dpi), cab_x0 if is_cable else x0 + w / 2)
        seg_r = (cab_x1 if is_cable else x0 + w / 2, x0 + w - lbl_w - _mm(1, dpi))
        for (sx, ex), end in ((seg_l, r.a), (seg_r, r.b)):
            if not end.label and is_cable:
                continue                     # conductor sin conectar: sin línea
            for pen in (outline, wire, stripe):
                if pen is None:
                    continue
                painter.setPen(pen)
                painter.drawLine(QPointF(sx, y), QPointF(ex, y))

        # código de color sobre la línea, junto al cable (gris si el
        # conductor no está conectado: no lleva línea pero existe)
        connected = bool(r.a.label or r.b.label)
        painter.setPen(QColor("#222222" if connected else "#9e9e9e"))
        code_x = (cab_x0 - _mm(14, dpi)) if is_cable else (x0 + w / 2 - _mm(6, dpi))
        painter.drawText(QRectF(code_x, y - row_h / 2, _mm(12, dpi), row_h / 2),
                         Qt.AlignRight | Qt.AlignBottom, r.color)

        # etiquetas de pin en los extremos
        painter.drawText(QRectF(x0, y - row_h / 2, lbl_w, row_h),
                         Qt.AlignRight | Qt.AlignVCenter, _end_text(r.a))
        painter.drawText(QRectF(x0 + w - lbl_w, y - row_h / 2, lbl_w, row_h),
                         Qt.AlignLeft | Qt.AlignVCenter, _end_text(r.b))
    if is_cable:
        _paint_shield_twist(painter, sheet, top, row_h, x0 + lbl_w,
                            cab_x0, cab_x1, x0 + w - lbl_w, dpi)
    painter.restore()


def _paint_shield_twist(painter, sheet, top, row_h, l0, cab_x0, cab_x1, r1,
                        dpi) -> None:
    """Pares trenzados (cruces en cada tramo) y pantalla (elipse en el
    corte de la chaqueta, a los dos lados de la caja del cable)."""
    ink = QColor("#37474f")
    colors = [r.color for r in sheet.rows]
    row = lambda i: top + i * row_h + row_h / 2
    rows = sheet.rows
    for g in twist_groups(colors, sheet.twist):
        for x, side in (((l0 + cab_x0 - _mm(14, dpi)) / 2, "a"),
                        ((cab_x1 + r1) / 2, "b")):
            for a, b in zip(g, g[1:]):
                # solo donde hay tramo dibujado (extremo conectado)
                if getattr(rows[a], side).label and getattr(rows[b], side).label:
                    paint_twist(painter, x, row(a), row(b), _mm(3, dpi), ink)
    if sheet.shield:
        cond = [i for i, c in enumerate(colors) if c != DRAIN_CODE]
        if not cond:
            return
        ya = row(cond[0]) - row_h / 2 + _mm(0.6, dpi)
        yb = row(cond[-1]) + row_h / 2 - _mm(0.6, dpi)
        ew = _mm(3.2, dpi)
        for cx in (cab_x0 - _mm(1.8, dpi), cab_x1 + _mm(1.8, dpi)):
            paint_shield(painter, QRectF(cx - ew / 2, ya, ew, yb - ya),
                         sheet.shield, ink)


def graphic_px_height(sheet: reports.BuildSheet, content_height: float,
                      dpi: float) -> float:
    """Alto del gráfico en px de dispositivo, topado para dejar sitio a la
    tabla (las tablas largas paginan con páginas extra vía ``table_doc``)."""
    return min(_mm(graphic_height_mm(sheet), dpi), content_height * 0.55)


# ----- widget en pantalla (modo Armado) ---------------------------------

class _SheetCanvas(QWidget):
    """Pinta UNA hoja de armado a tamaño completo (dentro de un scroll)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sheet: reports.BuildSheet | None = None
        self.setAutoFillBackground(False)

    def set_sheet(self, sheet: reports.BuildSheet | None) -> None:
        self._sheet = sheet
        self.updateGeometry()
        self._resize_to_content()
        self.update()

    def _dpi(self) -> float:
        return float(self.logicalDpiX() or 96)

    def _resize_to_content(self) -> None:
        if not self._sheet:
            self.setMinimumHeight(0)
            return
        dpi = self._dpi()
        margin = _mm(8, dpi)
        w = max(200.0, self.width() - 2 * margin)
        doc = table_doc(self._sheet, QRectF(0, 0, w, 10), 9)
        doc.setTextWidth(w)
        g_h = _mm(graphic_height_mm(self._sheet), dpi)
        self.setMinimumHeight(int(2 * margin + g_h + doc.size().height() + margin))

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._resize_to_content()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        # la hoja siempre se ve como papel (igual que el PDF), venga el tema
        # que venga: fondo blanco y texto oscuro
        p.fillRect(self.rect(), QColor("#ffffff"))
        if not self._sheet:
            p.setPen(QColor("#888888"))
            p.drawText(self.rect(), Qt.AlignCenter,
                       _tr("No cables to build in this assembly"))
            p.end()
            return
        dpi = self._dpi()
        margin = _mm(8, dpi)
        content = QRectF(margin, margin, self.width() - 2 * margin,
                         self.height() - 2 * margin)
        g_h = _mm(graphic_height_mm(self._sheet), dpi)
        draw_graphic(p, QRectF(content.x(), content.y(), content.width(), g_h),
                     dpi, self._sheet)
        doc = table_doc(self._sheet,
                        QRectF(0, 0, content.width(), 1e6), 9)
        doc.setTextWidth(content.width())
        p.translate(content.x(), content.y() + g_h)
        doc.drawContents(p)
        p.end()


class BuildModeWidget(QWidget):
    """Modo Armado: lista de cables a la izquierda y su hoja a la derecha."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sheets: list[reports.BuildSheet] = []

        self.listw = QListWidget()
        self.listw.setMaximumWidth(260)
        self.listw.currentRowChanged.connect(self._show_row)

        self.canvas = _SheetCanvas()
        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setWidgetResizable(True)

        split = QSplitter()
        split.addWidget(self.listw)
        split.addWidget(scroll)
        split.setStretchFactor(1, 1)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

    def set_harness(self, h) -> None:
        """Regenera las hojas desde el diagrama, conservando la selección."""
        current = self.listw.currentRow()
        self._sheets = reports.build_sheets(h)
        self.listw.blockSignals(True)
        self.listw.clear()
        for s in self._sheets:
            self.listw.addItem(sheet_title(s))
        self.listw.blockSignals(False)
        if self._sheets:
            row = min(max(current, 0), len(self._sheets) - 1)
            self.listw.setCurrentRow(row)
            self._show_row(row)
        else:
            self.canvas.set_sheet(None)

    def _show_row(self, row: int) -> None:
        if 0 <= row < len(self._sheets):
            self.canvas.set_sheet(self._sheets[row])
