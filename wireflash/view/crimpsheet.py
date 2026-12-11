"""Hoja de crimpado por puenteo (vista de crimpado).

Cada hoja es UNA red eléctrica (``reports.crimp_sheets``): sus extremos con
conector + terminal (aquí SÍ se muestran las imágenes de los terminales de la
librería), los tramos con calibre/longitud y la zona de empalmes si la red
los tiene. Dibujo vectorial compartido entre el widget en pantalla y el
export PDF/SVG, igual que la hoja de armado.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QScrollArea,
    QSplitter,
    QWidget,
)

from ..model import reports
from .wirecolor import base_color, stripe_pen
from ..model.library import resolve_instance_image, terminal_image_path
from .items import cached_pixmap


def _tr(text: str) -> str:
    return QCoreApplication.translate("crimpsheet", text)


def _term_label(term: reports.CrimpTerm) -> str:
    """PN del terminal y, si la librería lo sabe, el largo de pelado."""
    if not term.strip_mm:
        return term.terminal
    strip = _tr("strip {0} mm").format(f"{term.strip_mm:g}")
    return f"{term.terminal} · {strip}" if term.terminal else strip


def _mm(v: float, dpi: float) -> float:
    return v * dpi / 25.4


def _fmt_len(mm: float) -> str:
    if not mm:
        return ""
    if mm >= 100:
        return f"{mm / 10:g} cm"
    return f"{mm:g} mm"


def sheet_title(sheet: reports.CrimpSheet) -> str:
    ends = [x for x in (sheet.chain or [b.end for b in sheet.branches])
            if isinstance(x, reports.CrimpTerm)]
    detail = " · ".join(f"{t.conn_ref}:{t.pin}" for t in ends)
    return f"{sheet.title} — {detail}" if detail else sheet.title


# ----- geometría (mm) ---------------------------------------------------

_HEAD_MM = 10.0        # título de la hoja
_LANE_MM = 34.0        # alto de un ramal (deja sitio al bloque del conector)
_LANE_MIN_MM = 22.0
_GAP_MM = 3.0

# colores fijos: la hoja siempre se ve como papel (igual que el armado)
_INK = QColor("#222222")
_SOFT = QColor("#616161")
_BUBBLE_BG = QColor("#f6b26b")
_BUBBLE_BORDER = QColor("#c97b2d")
_SPLICE_BG = QColor("#fbe5d0")
_SPLICE_BORDER = QColor("#e2a06c")
_JACKET = QColor("#37474f")


def _lane_count(sheet: reports.CrimpSheet) -> int:
    if sheet.splices:
        n = len(sheet.branches)
        return max(1, (n + 1) // 2)     # ramales repartidos izquierda/derecha
    return 1


def crimp_height_mm(sheet: reports.CrimpSheet) -> float:
    return _HEAD_MM + _GAP_MM + _lane_count(sheet) * _LANE_MM + _GAP_MM


def _conn_pixmap(term: reports.CrimpTerm) -> QPixmap | None:
    return cached_pixmap(resolve_instance_image(term.conn_library, term.conn_image))


def _term_pixmap(term: reports.CrimpTerm) -> QPixmap | None:
    if not term.terminal:
        return None
    return cached_pixmap(terminal_image_path(term.terminal))


def _draw_pixmap_in(p: QPainter, pm: QPixmap, area: QRectF) -> None:
    scaled = pm.scaled(area.size().toSize(), Qt.KeepAspectRatio,
                       Qt.SmoothTransformation)
    p.drawPixmap(QPointF(area.x() + (area.width() - scaled.width()) / 2,
                         area.y() + (area.height() - scaled.height()) / 2),
                 scaled)


def _draw_end(p: QPainter, dpi: float, zone: QRectF, y: float,
              term: reports.CrimpTerm | None, right: bool) -> float:
    """Dibuja un extremo (imagen del terminal · burbuja de pin · conector) en
    ``zone``, con la línea del hilo llegando a la altura ``y``. Devuelve la X
    donde debe terminar la línea del tramo."""
    f6 = QFont("Helvetica", 6)
    f7 = QFont("Helvetica", 7)
    f8 = QFont("Helvetica", 8); f8.setBold(True)
    if term is None:
        p.setFont(f7); p.setPen(_SOFT)
        p.drawText(zone, Qt.AlignVCenter | (Qt.AlignLeft if right else Qt.AlignRight),
                   _tr("(unconnected)"))
        return zone.left() if right else zone.right()

    tpm = _term_pixmap(term)
    bub_w, bub_h = _mm(9, dpi), _mm(6.5, dpi)
    img_w = _mm(10, dpi)
    conn_w = _mm(16, dpi)
    gap = _mm(1.5, dpi)

    # posiciones desde el centro hacia afuera:
    # [línea] · imagen del terminal · burbuja del pin · imagen+nombre conector
    if right:
        x = zone.left()
        term_img_rect = QRectF(x, y - _mm(4, dpi), img_w, _mm(8, dpi))
        x_after_img = x + (img_w + gap if tpm else 0)
        bubble = QRectF(x_after_img, y - bub_h / 2, bub_w, bub_h)
        conn_rect = QRectF(bubble.right() + gap, zone.top() + _mm(1, dpi),
                           conn_w, zone.height() - _mm(9, dpi))
        line_end = term_img_rect.left() if tpm else bubble.left()
    else:
        x = zone.right()
        term_img_rect = QRectF(x - img_w, y - _mm(4, dpi), img_w, _mm(8, dpi))
        x_after_img = x - (img_w + gap if tpm else 0)
        bubble = QRectF(x_after_img - bub_w, y - bub_h / 2, bub_w, bub_h)
        conn_rect = QRectF(bubble.left() - gap - conn_w,
                           zone.top() + _mm(1, dpi), conn_w,
                           zone.height() - _mm(9, dpi))
        line_end = term_img_rect.right() if tpm else bubble.right()

    if tpm:
        _draw_pixmap_in(p, tpm, term_img_rect)

    # burbuja con el número de pin (naranja, como la lámina de referencia)
    p.setPen(QPen(_BUBBLE_BORDER, max(1.0, _mm(0.3, dpi))))
    p.setBrush(_BUBBLE_BG)
    p.drawRoundedRect(bubble, bub_h / 2.5, bub_h / 2.5)
    p.setBrush(Qt.NoBrush)
    p.setFont(f8); p.setPen(_INK)
    p.drawText(bubble, Qt.AlignCenter, term.pin)
    # señal del pin encima, PN del terminal debajo (solo esta vista los une)
    if term.pin_name:
        p.setFont(f7); p.setPen(_SOFT)
        p.drawText(QRectF(bubble.x() - _mm(8, dpi), bubble.top() - _mm(4.5, dpi),
                          bubble.width() + _mm(16, dpi), _mm(4, dpi)),
                   Qt.AlignCenter, term.pin_name)
    if term.terminal or term.strip_mm:
        p.setFont(f6); p.setPen(_SOFT)
        p.drawText(QRectF(bubble.x() - _mm(10, dpi), bubble.bottom() + _mm(0.5, dpi),
                          bubble.width() + _mm(20, dpi), _mm(4, dpi)),
                   Qt.AlignCenter, _term_label(term))

    # conector: imagen (si tiene) con el nombre debajo; sin imagen, el nombre
    # va centrado a la altura de la línea (no queda colgando al fondo)
    cpm = _conn_pixmap(term)
    label = term.conn_ref
    if term.conn_pn:
        label += "\n" + term.conn_pn
    p.setFont(f7); p.setPen(_INK)
    if cpm:
        _draw_pixmap_in(p, cpm, conn_rect)
        name_rect = QRectF(conn_rect.x() - _mm(6, dpi), conn_rect.bottom(),
                           conn_rect.width() + _mm(12, dpi), _mm(8, dpi))
        p.drawText(name_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                   label)
    else:
        name_rect = QRectF(conn_rect.x() - _mm(6, dpi), y - _mm(6, dpi),
                           conn_rect.width() + _mm(12, dpi), _mm(12, dpi))
        p.drawText(name_rect, Qt.AlignHCenter | Qt.AlignVCenter
                   | Qt.TextWordWrap, label)
    return line_end


def _draw_seg_line(p: QPainter, dpi: float, x0: float, x1: float, y: float,
                   seg: reports.CrimpSeg) -> None:
    """Un tramo horizontal: conductor de color (hilo) o chaqueta (cable),
    con calibre/longitud encima y detalle debajo."""
    if x1 < x0:
        x0, x1 = x1, x0
    if seg.kind == "cable":
        pen = QPen(_JACKET, _mm(2.4, dpi), Qt.SolidLine, Qt.FlatCap)
        p.setPen(pen)
        p.drawLine(QPointF(x0, y), QPointF(x1, y))
        below = seg.ref + (f" · {seg.detail}" if seg.detail else "")
    else:
        col = base_color(seg.color)
        outline = QPen(QColor("#555555"), _mm(1.5, dpi), Qt.SolidLine, Qt.FlatCap)
        p.setPen(outline)
        p.drawLine(QPointF(x0, y), QPointF(x1, y))
        p.setPen(QPen(col, _mm(1.0, dpi), Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(x0, y), QPointF(x1, y))
        sp = stripe_pen(seg.color, _mm(1.0, dpi))
        if sp is not None:
            p.setPen(sp)
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
        below = seg.color + (f" · {seg.detail}" if seg.detail else "")

    label = f"AWG {seg.gauge}"
    if seg.length_mm:
        label += f" · {_fmt_len(seg.length_mm)}"
    f7 = QFont("Helvetica", 7)
    p.setFont(f7); p.setPen(_INK)
    p.drawText(QRectF(x0, y - _mm(5.5, dpi), x1 - x0, _mm(4.5, dpi)),
               Qt.AlignCenter, label)
    p.setFont(QFont("Helvetica", 6)); p.setPen(_SOFT)
    p.drawText(QRectF(x0, y + _mm(1, dpi), x1 - x0, _mm(4, dpi)),
               Qt.AlignCenter, below)


def _draw_inline_term(p: QPainter, dpi: float, x: float, y: float,
                      term: reports.CrimpTerm) -> None:
    """Pin intermedio de una cadena (dos hilos crimpados en el mismo pin)."""
    text = f"{term.conn_ref}:{term.pin}"
    f8 = QFont("Helvetica", 8); f8.setBold(True)
    p.setFont(f8)
    # la burbuja crece con el texto (XS12:10 no cabe en la de un pin)
    bub_w = max(_mm(9, dpi),
                p.fontMetrics().horizontalAdvance(text) + _mm(3, dpi))
    bub_h = _mm(6.5, dpi)
    bubble = QRectF(x - bub_w / 2, y - bub_h / 2, bub_w, bub_h)
    p.setPen(QPen(_BUBBLE_BORDER, max(1.0, _mm(0.3, dpi))))
    p.setBrush(_BUBBLE_BG)
    p.drawRoundedRect(bubble, bub_h / 2.5, bub_h / 2.5)
    p.setBrush(Qt.NoBrush)
    p.setPen(_INK)
    p.drawText(bubble, Qt.AlignCenter, text)
    if term.terminal or term.strip_mm:
        p.setFont(QFont("Helvetica", 6)); p.setPen(_SOFT)
        p.drawText(QRectF(x - _mm(14, dpi), bubble.bottom() + _mm(0.5, dpi),
                          _mm(28, dpi), _mm(4, dpi)),
                   Qt.AlignCenter, _term_label(term))


def draw_crimp(painter: QPainter, rect: QRectF, dpi: float,
               sheet: reports.CrimpSheet) -> None:
    """Pinta la hoja de crimpado completa dentro de ``rect`` (vectorial)."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)

    head_h = _mm(_HEAD_MM, dpi)
    f = QFont("Helvetica", 13); f.setBold(True)
    painter.setFont(f); painter.setPen(_INK)
    painter.drawText(QRectF(rect.x(), rect.y(), rect.width(), head_h),
                     Qt.AlignLeft | Qt.AlignVCenter,
                     _tr("Crimping — {0}").format(sheet.title))

    top = rect.y() + head_h + _mm(_GAP_MM, dpi)
    avail = rect.height() - (top - rect.y()) - _mm(_GAP_MM, dpi)
    lanes = _lane_count(sheet)
    lane_h = min(_mm(_LANE_MM, dpi),
                 max(_mm(_LANE_MIN_MM, dpi), avail / lanes))
    w = rect.width()
    x0 = rect.x()
    end_w = 0.26 * w

    if not sheet.splices:
        # cadena: extremo · tramos (con pines intermedios) · extremo
        y = top + lane_h / 2 - _mm(3, dpi)
        chain = sheet.chain
        first = chain[0] if chain else None
        last = chain[-1] if len(chain) > 1 else None
        lane_l = QRectF(x0, top, end_w, lane_h)
        lane_r = QRectF(x0 + w - end_w, top, end_w, lane_h)
        xl = _draw_end(painter, dpi, lane_l, y,
                       first if isinstance(first, reports.CrimpTerm) else None,
                       right=False)
        xr = _draw_end(painter, dpi, lane_r, y,
                       last if isinstance(last, reports.CrimpTerm) else None,
                       right=True)
        inner = chain[1:-1] if len(chain) > 2 else []
        segs = [s for s in inner if isinstance(s, reports.CrimpSeg)]
        if segs:
            span = (xr - xl) / len(segs)
            x = xl
            pins = []
            for item in inner:
                if isinstance(item, reports.CrimpSeg):
                    _draw_seg_line(painter, dpi, x, x + span, y, item)
                    x += span
                elif isinstance(item, reports.CrimpTerm):
                    pins.append((x, item))
            # los pines intermedios encima de los tramos que llegan a ellos
            for px, item in pins:
                _draw_inline_term(painter, dpi, px, y, item)
        painter.restore()
        return

    # con empalmes: caja central y ramales repartidos a ambos lados
    left = sheet.branches[0::2]
    right = sheet.branches[1::2]
    n_rows = max(len(left), len(right), 1)
    box_w = _mm(16, dpi)
    box = QRectF(x0 + w / 2 - box_w / 2, top,
                 box_w, n_rows * lane_h)
    painter.setPen(QPen(_SPLICE_BORDER, max(1.0, _mm(0.35, dpi))))
    painter.setBrush(_SPLICE_BG)
    painter.drawRoundedRect(box, _mm(2.5, dpi), _mm(2.5, dpi))
    painter.setBrush(Qt.NoBrush)
    f8 = QFont("Helvetica", 8); f8.setBold(True)
    painter.setFont(f8); painter.setPen(_INK)
    painter.drawText(QRectF(box.x() - _mm(10, dpi), box.top() - _mm(5, dpi),
                            box.width() + _mm(20, dpi), _mm(4.5, dpi)),
                     Qt.AlignCenter, _tr("SPLICES"))
    painter.setFont(QFont("Helvetica", 7)); painter.setPen(_SOFT)
    painter.drawText(box.adjusted(0, _mm(1, dpi), 0, 0),
                     Qt.AlignHCenter | Qt.AlignTop, " ".join(sheet.splices))

    for side_branches, is_right in ((left, False), (right, True)):
        for row, br in enumerate(side_branches):
            y = top + row * lane_h + lane_h / 2 - _mm(3, dpi)
            if is_right:
                zone = QRectF(x0 + w - end_w, top + row * lane_h, end_w, lane_h)
                x_end = _draw_end(painter, dpi, zone, y, br.end, right=True)
                x_start = box.right()
            else:
                zone = QRectF(x0, top + row * lane_h, end_w, lane_h)
                x_end = _draw_end(painter, dpi, zone, y, br.end, right=False)
                x_start = box.left()
            segs = br.segs or [reports.CrimpSeg("wire", "BK", "", 0.0)]
            # hacia la izquierda el avance es negativo (se dibuja del centro
            # hacia afuera); _draw_seg_line normaliza x0/x1
            span = (x_end - x_start) / len(segs)
            x = x_start
            for seg in segs:
                _draw_seg_line(painter, dpi, x, x + span, y, seg)
                x += span
            mark_w, mark_h = _mm(2.6, dpi), _mm(3.6, dpi)
            mx = box.right() if is_right else box.left() - mark_w
            painter.fillRect(QRectF(mx, y - mark_h / 2, mark_w, mark_h),
                             QColor("#111111"))
    painter.restore()


def crimp_px_height(sheet: reports.CrimpSheet, content_height: float,
                    dpi: float) -> float:
    """Alto del gráfico en px de dispositivo (topado al alto disponible)."""
    return min(_mm(crimp_height_mm(sheet), dpi), content_height)


# ----- widget en pantalla (vista de crimpado) ---------------------------

class _CrimpCanvas(QWidget):
    """Pinta UNA hoja de crimpado a tamaño completo (dentro de un scroll)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sheet: reports.CrimpSheet | None = None
        self.setAutoFillBackground(False)

    def set_sheet(self, sheet: reports.CrimpSheet | None) -> None:
        self._sheet = sheet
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
        self.setMinimumHeight(int(2 * margin
                                  + _mm(crimp_height_mm(self._sheet), dpi)))

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        # la hoja siempre se ve como papel (igual que el PDF), venga el tema
        # que venga: fondo blanco y texto oscuro
        p.fillRect(self.rect(), QColor("#ffffff"))
        if not self._sheet:
            p.setPen(QColor("#888888"))
            p.drawText(self.rect(), Qt.AlignCenter,
                       _tr("No connections to crimp in this assembly"))
            p.end()
            return
        dpi = self._dpi()
        margin = _mm(8, dpi)
        content = QRectF(margin, margin, self.width() - 2 * margin,
                         max(self.height(), self.minimumHeight()) - 2 * margin)
        draw_crimp(p, content, dpi, self._sheet)
        p.end()


class CrimpModeWidget(QWidget):
    """Vista de crimpado: lista de puenteos/redes a la izquierda y la hoja
    del seleccionado a la derecha. Se regenera del diagrama, no es editable."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sheets: list[reports.CrimpSheet] = []

        self.listw = QListWidget()
        self.listw.setMaximumWidth(300)
        self.listw.currentRowChanged.connect(self._show_row)

        self.canvas = _CrimpCanvas()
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
        self._sheets = reports.crimp_sheets(h)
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
