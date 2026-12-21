"""Exportación a PDF con plantilla de hoja (marco + cajetín).

Por cada ensamblaje: una o varias páginas de **BOM** y una página de
**diagrama**. Cada hoja lleva el marco/cajetín de la plantilla elegida
(genérica o SVG), con los datos del proyecto sobrescritos.

Para el modo Instalación se genera además un **manual de instalación** por
plancha: vista general con su lista de materiales y una hoja por paso de
cableado (dibujo vectorial + tabla de hilos).
"""

from __future__ import annotations

import html
import math
import os
from datetime import date

from PySide6.QtCore import (
    QCoreApplication, QMarginsF, QPointF, QRectF, QSize, QSizeF, Qt)
from PySide6.QtGui import (
    QBitmap,
    QColor,
    QFont,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
    QPicture,
    QRegion,
    QTextDocument,
)

from ..model import reports
from ..model.install import (
    InstallRow, install_bom, rows_for, step_rows, wire_color_hex)
from ..view import buildsheet
from ..view import crimpsheet
from ..view import items
from ..view.installdraw import fmt_length, paint_panel, panel_bounds
from ..view.scene import HarnessScene
from ..view.templates import PAGE_SIZES, FrameTemplate
from ..model.configs import display_name
from ..model.revisions import title_fields as revision_fields

def _mm(v: float, dpi: float) -> float:
    return v / 25.4 * dpi


def _tr(text: str) -> str:
    """Traduce una etiqueta de reporte (contexto "reports"; los marcadores
    para lupdate viven en i18n.py)."""
    return QCoreApplication.translate("reports", text)


# ---- BOM como documento paginable --------------------------------------
def _bom_html(rows) -> str:
    body = []
    for r in rows:
        ind = "&nbsp;&nbsp;&nbsp;&nbsp;" if r.level == 1 else ""
        qty = f"{r.qty:g}" if isinstance(r.qty, float) else str(r.qty)
        body.append(
            "<tr>"
            f"<td>{html.escape(r.category)}</td>"
            f"<td>{ind}{html.escape(r.item)}</td>"
            f"<td>{html.escape(r.description)}</td>"
            f"<td align='right'>{qty}</td>"
            f"<td>{html.escape(r.unit)}</td>"
            "</tr>")
    head = ("<tr><th>" + _tr("Category") + "</th><th>"
            + _tr("Item") + "</th><th>" + _tr("Description") + "</th><th>"
            + _tr("Qty") + "</th><th>" + _tr("Unit") + "</th></tr>")
    return ("<table border='1' cellspacing='0' cellpadding='4' width='100%'>"
            f"{head}{''.join(body)}</table>")


def _bom_doc(h, content: QRectF, rows, title: str, pt: int = 9) -> QTextDocument:
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Helvetica", pt))
    doc.setPageSize(QSizeF(content.width(), content.height()))
    doc.setHtml(
        f"<h2>{html.escape(display_name(h))}</h2>"
        f"<h3>{html.escape(title)}</h3>{_bom_html(rows)}")
    return doc


def _draw_doc_page(painter, doc, content: QRectF, page_index: int) -> None:
    """Pinta la página ``page_index`` de ``doc`` en ``content``. El documento
    se maqueta en unidades de ``_layout_scale`` (su ancho de página dice la
    escala): así el texto sale a su tamaño real en puntos a cualquier dpi."""
    ps = doc.pageSize()
    k = content.width() / ps.width() if ps.width() > 0 else 1.0
    painter.save()
    painter.translate(content.x(), content.y())
    painter.scale(k, k)
    painter.translate(0, -page_index * ps.height())
    doc.drawContents(painter, QRectF(0, page_index * ps.height(),
                                     ps.width(), ps.height()))
    painter.restore()


def _cut_html(rows) -> str:
    body = []
    for r in rows:
        body.append(
            "<tr>"
            f"<td>{html.escape(r.cable)}</td>"
            f"<td>{html.escape(r.signal)}</td>"
            f"<td align='right'>{html.escape(str(r.gauge))}</td>"
            f"<td>{html.escape(r.color)}</td>"
            f"<td align='right'>{r.length_mm:g}</td>"
            f"<td>{html.escape(r.from_end)}</td>"
            f"<td>{html.escape(r.to_end)}</td>"
            f"<td align='right'>{html.escape(r.strip_text)}</td>"
            "</tr>")
    head = ("<tr><th>" + _tr("Cable") + "</th><th>" + _tr("Signal")
            + "</th><th>AWG</th><th>" + _tr("Color") + "</th><th>"
            + _tr("Length (mm)") + "</th><th>" + _tr("From") + "</th><th>"
            + _tr("To") + "</th><th>" + _tr("Strip (mm)") + "</th></tr>")
    return ("<table border='1' cellspacing='0' cellpadding='4' width='100%'>"
            f"{head}{''.join(body)}</table>")


def _cut_doc(h, content: QRectF, pt: int = 9) -> QTextDocument:
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Helvetica", pt))
    doc.setPageSize(QSizeF(content.width(), content.height()))
    doc.setHtml(f"<h2>{html.escape(display_name(h))}</h2>"
                f"<h3>{_tr('Cut list')}</h3>{_cut_html(reports.cut_list(h))}")
    return doc


_DIAGRAM_MAX_PX = 6000  # tope de seguridad para hojas grandes (A1/A2)
# Resolución de referencia del diseño: las unidades de la escena se tratan como
# píxeles a 96 dpi. Así cada componente se imprime SIEMPRE al mismo tamaño
# físico sin importar cuántos haya: un diagrama pequeño ya no se amplía para
# llenar la hoja (solo se reduce si no cabe).
_DESIGN_DPI = 96.0


def _draw_diagram(painter, h, page: QRectF, content: QRectF, dpi: float,
                  title: str, page_name: str = "A4", landscape: bool = False,
                  diagram_scale: float = 1.0) -> None:
    """Dibuja el diagrama del ensamblaje **sin rejilla**, rasterizado a la
    resolución de destino del PDF (nítido) y con las proporciones de texto
    correctas (las fuentes en puntos no se deforman como al pintar vectorial
    sobre un dispositivo de alta resolución).

    WYSIWYG: la HOJA del diseño (``page_rect``) se mapea **1:1** sobre la página
    del PDF, de modo que cada componente sale en la MISMA posición y tamaño
    (relativos a la hoja) que en el software, sin depender de cuántos haya. Los
    componentes se pintan con fondo transparente ENCIMA del marco/cajetín que ya
    dibujó la plantilla, igual que en el lienzo."""
    painter.save()
    head_h = _mm(8, dpi)
    f = QFont("Helvetica", 11); f.setBold(True)
    painter.setFont(f); painter.setPen(QColor("#222222"))
    painter.drawText(QRectF(content.x(), content.y(), content.width(), head_h),
                     Qt.AlignLeft | Qt.AlignVCenter, title)

    s = HarnessScene(h)
    s.draw_grid = False
    s.show_frame = False
    s.page_name = page_name
    s.landscape = landscape
    # fondo transparente: solo se rasterizan los componentes (el papel blanco del
    # PDF y el marco/cajetín ya dibujados quedan debajo).
    s.setBackgroundBrush(QColor(0, 0, 0, 0))
    # región fuente = la hoja completa del diseño (constante).
    src = s.page_rect()

    # escala de PRESENTACIÓN: la hoja del diseño se mapea a la página del PDF
    # (1:1). El % del diagrama actúa como zoom adicional (puede recortar bordes).
    disp = min(page.width() / src.width(),
               page.height() / src.height()) * diagram_scale
    tw = src.width() * disp
    th = src.height() * disp

    # resolución del RASTER, independiente del tamaño en página: se limita para no
    # crear imágenes gigantes en dispositivos de alto dpi (p.ej. la vista previa a
    # 1200 dpi), SIN afectar el tamaño impreso (la imagen se escala al target).
    raster = min(disp, _DIAGRAM_MAX_PX / max(src.width(), src.height()))
    w = max(1, int(src.width() * raster))
    hpx = max(1, int(src.height() * raster))
    img = QImage(w, hpx, QImage.Format_ARGB32)
    img.fill(Qt.transparent)   # solo los componentes; el marco/cajetín va debajo
    ip = QPainter(img)
    ip.setRenderHint(QPainter.Antialiasing)
    ip.setRenderHint(QPainter.TextAntialiasing)
    ip.setRenderHint(QPainter.SmoothPixmapTransform)
    # modo impresion: componentes con fondo claro y texto oscuro (legible en papel)
    items.set_print_mode(True)
    try:
        s.render(ip, QRectF(0, 0, w, hpx), src)
    finally:
        items.set_print_mode(False)
    ip.end()

    # centrado en la página; recortado a la página para no salirse del papel.
    painter.setClipRect(page)
    target = QRectF(page.x() + (page.width() - tw) / 2,
                    page.y() + (page.height() - th) / 2, tw, th)
    painter.drawImage(target, img)
    painter.restore()


class _SheetName(str):
    """Nombre de la hoja que además lleva los campos propios del cajetín
    (revisión del ensamblaje o de la plancha)."""
    fields: dict = {}


def _sheet(obj) -> _SheetName:
    name = _SheetName(display_name(obj))
    name.fields = revision_fields(obj)
    return name


def _page_descriptors(assemblies, content: QRectF, bom_pt: int,
                      include_bom: bool = True,
                      include_cut: bool = False,
                      include_build: bool = False,
                      include_crimp: bool = False,
                      include_diagram: bool = True,
                      dpi: float = _DESIGN_DPI) -> list[tuple]:
    """Descriptores de página: (nombre_ensamblaje, doc|None, idx_pag,
    harness|None, extra|None). Por ensamblaje: 1) BOM de compras (opcional)
    · 2) tabla de corte (opcional) · 3) diagrama · 4) hojas de armado por
    cable (opcional) · 5) hojas de crimpado por puenteo (opcional).
    Compartido por PDF y SVG; las hojas incluidas se eligen en Preferencias
    ▸ Impresión y exportación. ``extra`` distingue por su primer elemento:
    ("build", hoja, rect_tabla, alto_gráfico) u ("crimp", hoja)."""
    descriptors: list[tuple] = []
    # las tablas se maquetan a escala de texto (ver ``_draw_doc_page``)
    k = _layout_scale(dpi)
    layout = QRectF(0, 0, content.width() / k, content.height() / k)
    for h in assemblies:
        if include_bom:
            compras = _bom_doc(h, layout, reports.purchase_bom(h),
                               _tr("Bill of materials — Purchasing (totals)"),
                               bom_pt)
            for pi in range(max(1, compras.pageCount())):
                descriptors.append((_sheet(h), compras, pi, None, None))
        if include_cut:
            corte = _cut_doc(h, layout, bom_pt)
            for pi in range(max(1, corte.pageCount())):
                descriptors.append((_sheet(h), corte, pi, None, None))
        if include_diagram:
            descriptors.append((_sheet(h), None, 0, h, None))
        if include_build:
            # una hoja por cable: gráfico arriba + tabla debajo; si la tabla
            # no cabe, las páginas extra continúan SOLO la tabla
            for sheet in reports.build_sheets(h):
                g_h = buildsheet.graphic_px_height(sheet, content.height(), dpi)
                lower = QRectF(content.x(), content.y() + g_h,
                               content.width(), content.height() - g_h)
                doc = buildsheet.table_doc(
                    sheet, QRectF(0, 0, lower.width() / k,
                                  lower.height() / k), bom_pt)
                for pi in range(max(1, doc.pageCount())):
                    descriptors.append(
                        (_sheet(h), doc, pi, None, ("build", sheet, lower, g_h)))
        if include_crimp:
            # una hoja por puenteo/red: solo gráfico (todo el detalle va en él)
            for sheet in reports.crimp_sheets(h):
                descriptors.append((_sheet(h), None, 0, None, ("crimp", sheet)))
    return descriptors


def _draw_extra_page(painter, content: QRectF, dpi: float,
                     doc, pi: int, extra) -> None:
    if extra[0] == "crimp":
        crimpsheet.draw_crimp(painter, content, dpi, extra[1])
        return
    _kind, sheet, lower, g_h = extra
    if pi == 0:
        buildsheet.draw_graphic(
            painter, QRectF(content.x(), content.y(), content.width(), g_h),
            dpi, sheet)
    _draw_doc_page(painter, doc, lower, pi)


def render_to_device(device, assemblies, fields_base: dict, *,
                      page_name: str, landscape: bool,
                      template: FrameTemplate | None,
                      bom_pt: int = 9, title_scale: float = 1.0,
                      diagram_scale: float = 1.0,
                      include_bom: bool = True,
                      include_cut: bool = False,
                      include_build: bool = False,
                      include_crimp: bool = False,
                      include_diagram: bool = True) -> None:
    """Pinta todas las páginas (BOM + diagrama) en ``device`` (un QPdfWriter o
    un QPrinter): así el PDF y la vista previa de impresión comparten el mismo
    render. El llamador ya debe haber fijado tamaño/orientación de página."""
    template = template or FrameTemplate.generic(fields_base.get("logo", ""))
    dpi = device.resolution()
    page = QRectF(0, 0, device.width(), device.height())
    content = template.content_rect(page, dpi)

    base = dict(fields_base)
    base.setdefault("date", date.today().isoformat())

    descriptors = _page_descriptors(assemblies, content, bom_pt,
                                    include_bom, include_cut,
                                    include_build, include_crimp,
                                    include_diagram, dpi)
    total = len(descriptors)

    painter = QPainter(device)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    try:
        for idx, (aname, doc, pi, diagram_h, extra) in enumerate(descriptors):
            if idx > 0:
                device.newPage()
            fields = dict(base)
            fields.update(assembly=aname, page=idx + 1, pages=total,
                          **getattr(aname, "fields", {}))
            template.draw(painter, page, dpi, fields, title_scale)
            if extra is not None:
                _draw_extra_page(painter, content, dpi, doc, pi, extra)
            elif doc is not None:
                _draw_doc_page(painter, doc, content, pi)
            else:
                _draw_diagram(painter, diagram_h, page, content, dpi,
                              f"{aname} — " + _tr("Diagram"), page_name,
                              landscape, diagram_scale)
    finally:
        painter.end()


def apply_page(device, page_name: str, landscape: bool) -> None:
    device.setPageSize(QPageSize(PAGE_SIZES.get(page_name, QPageSize.A4)))
    device.setPageOrientation(
        QPageLayout.Landscape if landscape else QPageLayout.Portrait)
    device.setPageMargins(QMarginsF(0, 0, 0, 0))


def export_pdf(assemblies, path: str, fields_base: dict, *,
               page_name: str = "A4", landscape: bool = False,
               template: FrameTemplate | None = None,
               bom_pt: int = 9, title_scale: float = 1.0,
               diagram_scale: float = 1.0,
               include_bom: bool = True, include_cut: bool = False,
               include_build: bool = False,
               include_crimp: bool = False,
               include_diagram: bool = True) -> None:
    """Genera el PDF. ``fields_base`` lleva project/author/version (y opcional
    logo); ``assembly``, ``page`` y ``pages`` los completa esta función."""
    writer = QPdfWriter(path)
    apply_page(writer, page_name, landscape)
    writer.setResolution(300)
    render_to_device(writer, assemblies, fields_base,
                       page_name=page_name, landscape=landscape,
                       template=template, bom_pt=bom_pt,
                       title_scale=title_scale, diagram_scale=diagram_scale,
                       include_bom=include_bom, include_cut=include_cut,
                       include_build=include_build,
                       include_crimp=include_crimp,
                       include_diagram=include_diagram)


def _draw_diagram_vector(painter, h, page: QRectF, content: QRectF, dpi: float,
                         title: str, page_name: str = "A4",
                         landscape: bool = False,
                         diagram_scale: float = 1.0) -> None:
    """Variante VECTORIAL de ``_draw_diagram`` para el SVG: pinta la escena
    directamente sobre el painter (sin raster intermedio), así el archivo
    queda escalable sin pérdida. A 96 dpi el mapeo hoja→página es 1:1, por lo
    que las fuentes en puntos no se deforman."""
    painter.save()
    head_h = _mm(8, dpi)
    f = QFont("Helvetica", 11); f.setBold(True)
    painter.setFont(f); painter.setPen(QColor("#222222"))
    painter.drawText(QRectF(content.x(), content.y(), content.width(), head_h),
                     Qt.AlignLeft | Qt.AlignVCenter, title)

    s = HarnessScene(h)
    s.draw_grid = False
    s.show_frame = False
    s.page_name = page_name
    s.landscape = landscape
    s.setBackgroundBrush(QColor(0, 0, 0, 0))
    src = s.page_rect()
    disp = min(page.width() / src.width(),
               page.height() / src.height()) * diagram_scale
    tw, th = src.width() * disp, src.height() * disp
    target = QRectF(page.x() + (page.width() - tw) / 2,
                    page.y() + (page.height() - th) / 2, tw, th)
    painter.setClipRect(page)
    items.set_print_mode(True)
    try:
        s.render(painter, target, src)
    finally:
        items.set_print_mode(False)
    painter.restore()


def export_svg(assemblies, path: str, fields_base: dict, *,
               page_name: str = "A4", landscape: bool = False,
               template: FrameTemplate | None = None,
               bom_pt: int = 9, title_scale: float = 1.0,
               diagram_scale: float = 1.0,
               include_bom: bool = True, include_cut: bool = False,
               include_build: bool = False,
               include_crimp: bool = False,
               include_diagram: bool = True) -> list[str]:
    """Genera las MISMAS hojas que el PDF pero como SVG. Un SVG no admite
    varias páginas: si sale más de una hoja, se numeran
    ``nombre-01.svg``, ``nombre-02.svg``… Devuelve las rutas escritas."""
    from PySide6.QtSvg import QSvgGenerator
    from ..view.templates import page_size_mm

    template = template or FrameTemplate.generic(fields_base.get("logo", ""))
    dpi = _DESIGN_DPI      # 1:1 con las unidades de la escena (nítido y vectorial)
    wmm, hmm = page_size_mm(page_name, landscape)
    page = QRectF(0, 0, _mm(wmm, dpi), _mm(hmm, dpi))
    content = template.content_rect(page, dpi)

    base = dict(fields_base)
    base.setdefault("date", date.today().isoformat())
    descriptors = _page_descriptors(assemblies, content, bom_pt,
                                    include_bom, include_cut,
                                    include_build, include_crimp,
                                    include_diagram, dpi)
    total = len(descriptors)

    root, ext = os.path.splitext(path)
    ext = ext or ".svg"
    files: list[str] = []
    for idx, (aname, doc, pi, diagram_h, extra) in enumerate(descriptors):
        fname = path if total == 1 else f"{root}-{idx + 1:02d}{ext}"
        gen = QSvgGenerator()
        gen.setFileName(fname)
        gen.setResolution(int(dpi))
        gen.setSize(QSize(int(page.width()), int(page.height())))
        gen.setViewBox(page)
        gen.setTitle(aname)
        gen.setDescription(base.get("project", ""))
        painter = QPainter(gen)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        try:
            fields = dict(base)
            fields.update(assembly=aname, page=idx + 1, pages=total,
                          **getattr(aname, "fields", {}))
            template.draw(painter, page, dpi, fields, title_scale)
            if extra is not None:
                _draw_extra_page(painter, content, dpi, doc, pi, extra)
            elif doc is not None:
                _draw_doc_page(painter, doc, content, pi)
            else:
                _draw_diagram_vector(painter, diagram_h, page, content, dpi,
                                     f"{aname} — " + _tr("Diagram"), page_name,
                                     landscape, diagram_scale)
        finally:
            painter.end()
        files.append(fname)
    return files


def preview_pdf(parent, assemblies, fields_base: dict, *,
                page_name: str = "A4", landscape: bool = False,
                template: FrameTemplate | None = None,
                bom_pt: int = 9, title_scale: float = 1.0,
                diagram_scale: float = 1.0,
                include_bom: bool = True, include_cut: bool = False,
                include_build: bool = False,
                include_crimp: bool = False) -> None:
    """Abre una vista previa de impresión (mismas páginas que el PDF). Desde el
    diálogo se puede imprimir o guardar como PDF con el botón de impresora."""
    from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

    printer = QPrinter(QPrinter.HighResolution)
    apply_page(printer, page_name, landscape)

    dlg = QPrintPreviewDialog(printer, parent)
    dlg.setWindowTitle(_tr("Print preview"))
    dlg.paintRequested.connect(
        lambda pr: render_to_device(pr, assemblies, fields_base,
                                     page_name=page_name, landscape=landscape,
                                     template=template, bom_pt=bom_pt,
                                     title_scale=title_scale,
                                     diagram_scale=diagram_scale,
                                     include_bom=include_bom,
                                     include_cut=include_cut,
                                     include_build=include_build,
                                     include_crimp=include_crimp))
    try:
        dlg.resize(int(parent.width() * 0.8), int(parent.height() * 0.85))
    except Exception:
        pass
    dlg.exec()


# =====================================================================
#  Esquema del sistema (modo Sistema)
# =====================================================================
# escalas de dibujo: la primera en que el esquema entra en la hoja
_SCALES = (1, 2, 2.5, 4, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150,
           200, 250, 300, 400, 500, 1000)


def _painted_rect(scene) -> QRectF:
    """Zona del esquema que de verdad tiene dibujo, con sus rótulos."""
    r = scene.itemsBoundingRect().adjusted(-200, -100, 200, 100)
    k = min(1.0, 1600.0 / max(r.width(), r.height()))
    img = QImage(max(1, math.ceil(r.width() * k)),
                 max(1, math.ceil(r.height() * k)),
                 QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.scale(k, k)
    p.translate(-r.topLeft())
    scene.paint_on_paper(p)
    p.end()
    used = QRegion(QBitmap.fromImage(img.createAlphaMask())).boundingRect()
    if used.isEmpty():
        return r
    return QRectF(r.x() + used.x() / k, r.y() + used.y() / k,
                  used.width() / k, used.height() / k).adjusted(-4, -4, 4, 4)


def _draw_system(painter, scene, src: QRectF, content: QRectF,
                 dpi: float) -> None:
    """El esquema centrado en la hoja, a una escala de dibujo normal (sus
    unidades son milímetros), que se anota junto al título."""
    head = _mm(8, dpi)
    area = content.adjusted(0, head, 0, 0)
    fit = max(_mm(src.width(), dpi) / area.width(),
              _mm(src.height(), dpi) / area.height())
    n = next((s for s in _SCALES if s >= fit), fit)
    painter.save()
    f = QFont("Helvetica", 11)
    f.setBold(True)
    painter.setFont(f)
    painter.setPen(QColor("#222222"))
    painter.drawText(
        QRectF(content.x(), content.y(), content.width(), head),
        Qt.AlignLeft | Qt.AlignVCenter,
        _tr("System diagram") + " — " + _tr("Scale 1:{0}").format(f"{n:g}"))
    k = _mm(1.0, dpi) / n
    painter.translate(area.center())
    painter.scale(k, k)
    painter.translate(-src.center())
    scene.paint_on_paper(painter)
    painter.restore()


def export_system(design, path: str, fields_base: dict, *, svg: bool = False,
                  page_name: str = "A4", landscape: bool = False,
                  template: FrameTemplate | None = None,
                  title_scale: float = 1.0, **_other_opts) -> None:
    """Esquema del modo Sistema en una hoja, PDF o SVG, todo vectorial."""
    from ..view.systemscene import SystemScene
    from ..view.templates import page_size_mm

    template = template or FrameTemplate.generic(fields_base.get("logo", ""))
    if svg:
        from PySide6.QtSvg import QSvgGenerator
        dpi = _DESIGN_DPI
        wmm, hmm = page_size_mm(page_name, landscape)
        page = QRectF(0, 0, _mm(wmm, dpi), _mm(hmm, dpi))
        device = QSvgGenerator()
        device.setFileName(path)
        device.setResolution(int(dpi))
        device.setSize(QSize(int(page.width()), int(page.height())))
        device.setViewBox(page)
        device.setTitle(_tr("System diagram"))
        device.setDescription(fields_base.get("project", ""))
    else:
        device = QPdfWriter(path)
        apply_page(device, page_name, landscape)
        device.setResolution(300)
        dpi = device.resolution()
        page = QRectF(0, 0, device.width(), device.height())
    scene = SystemScene(design)
    src = _painted_rect(scene)
    fields = dict(fields_base)
    fields.setdefault("date", date.today().isoformat())
    fields.update(assembly=_tr("System diagram"), page=1, pages=1)
    painter = QPainter()
    if not painter.begin(device):
        raise OSError(path)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    try:
        template.draw(painter, page, dpi, fields, title_scale)
        _draw_system(painter, scene, src, template.content_rect(page, dpi),
                     dpi)
    finally:
        painter.end()


# =====================================================================
#  Manual de instalación (modo Instalación)
# =====================================================================
# fracción del área útil que ocupa el dibujo cuando le sigue una tabla
_INSTALL_FIG_FRAC = 0.62
_INSTALL_GAP_MM = 3.0       # separación vertical entre bloques
_INSTALL_CAPTION_MM = 6.0   # alto reservado para el pie de figura

# categorías de la BOM de instalación -> texto fuente (traducible)
_INSTALL_CATEGORY = {"device": "Device", "rail": "Rail", "wire": "Wire",
                     "terminal": "Terminal", "jumper": "Jumper",
                     "cable": "Cable"}
_ZOOM_MARGIN = 0.20         # margen del recuadro ampliado de un paso
_ZOOM_MIN_MM = 120.0        # lado mínimo del recuadro ampliado
_ZOOM_MAX_FRAC = 0.60       # se amplía solo si el recuadro es menor que esto


def _install_bom_html(rows, continued_title: str = "") -> str:
    body = []
    for r in rows:
        qty = f"{r.qty:g}" if isinstance(r.qty, float) else str(r.qty)
        unit = _tr("pcs") if r.unit == "pcs" else r.unit
        cat = _tr(_INSTALL_CATEGORY.get(r.category, r.category))
        body.append(
            "<tr>"
            f"<td>{html.escape(cat)}</td>"
            f"<td>{html.escape(r.part_number)}</td>"
            f"<td>{html.escape(r.description)}</td>"
            f"<td align='right'>{qty}</td>"
            f"<td>{html.escape(unit)}</td>"
            "</tr>")
    head = ("<thead><tr><th>" + _tr("Category") + "</th><th>"
            + _tr("Part number") + "</th><th>" + _tr("Description")
            + "</th><th>" + _tr("Qty") + "</th><th>" + _tr("Unit")
            + "</th></tr></thead>")
    title = continued_title or _tr("Bill of materials")
    return (f"<h3>{html.escape(title)}</h3>"
            "<table border='1' cellspacing='0' cellpadding='3' width='100%'>"
            f"{head}{''.join(body)}</table>")


def _color_cell(code: str) -> str:
    """Celda de color: muestra (cuadro relleno, o contorno si es muy claro)
    seguida del código."""
    from ..model.harness import stripe_hex
    c = QColor(wire_color_hex(code))
    if c.lightness() > 225:
        mark = "<font color='#9e9e9e'>&#9633;</font>"
    else:
        mark = f"<font color='{c.name()}'>&#9632;</font>"
    s = stripe_hex(code)
    if s:                               # dos colores: base y raya
        mark += f"<font color='{s}'>&#9632;</font>"
    return f"<td>{mark}&nbsp;{html.escape(code)}</td>"


def _step_table_html(rows, continued_title: str = "") -> str:
    body = []
    for r in rows:
        if r.kind == "jumper":
            # puente: sin color, calibre ni longitud; bornes en una celda
            body.append(
                "<tr>"
                f"<td align='right'>{r.index}</td>"
                f"<td>{html.escape(_tr('Jumper'))}</td>"
                "<td></td><td></td>"
                f"<td colspan='2'>{html.escape(r.from_label)}</td>"
                f"<td>{html.escape(r.terminal)}</td>"
                f"<td>{html.escape(r.signal)}</td>"
                "<td></td>"
                "</tr>")
            continue
        item = r.item or _tr("Wire")
        length = fmt_length(r.length_mm).removesuffix(" cm")
        body.append(
            "<tr>"
            f"<td align='right'>{r.index}</td>"
            f"<td>{html.escape(item)}</td>"
            f"{_color_cell(r.color)}"
            f"<td align='right'>{html.escape(str(r.gauge))}</td>"
            f"<td>{html.escape(r.from_label)}</td>"
            f"<td>{html.escape(r.to_label)}</td>"
            f"<td>{html.escape(r.terminal)}</td>"
            f"<td>{html.escape(r.signal)}</td>"
            f"<td align='right'>{html.escape(length)}</td>"
            "</tr>")
    head = ("<thead><tr><th>#</th><th>" + _tr("Item") + "</th><th>"
            + _tr("Color") + "</th><th>AWG</th><th>" + _tr("From")
            + "</th><th>" + _tr("To") + "</th><th>" + _tr("Terminal")
            + "</th><th>" + _tr("Signal") + "</th><th>"
            + _tr("Length (cm)") + "</th></tr></thead>")
    pre = f"<h3>{html.escape(continued_title)}</h3>" if continued_title else ""
    return (f"{pre}<table border='1' cellspacing='0' cellpadding='3' "
            f"width='100%'>{head}{''.join(body)}</table>")


def _jumper_rows(panel, jumpers, start: int) -> list[InstallRow]:
    """Filas de tabla de los puentes (numeradas desde ``start`` + 1): los
    bornes unidos van en «De/A» y el PN en la columna de terminal."""
    rows = []
    for n, j in enumerate(jumpers, start + 1):
        pads = [panel.pad_label(pr) for pr in j.pads]
        text = ", ".join(pads) if len(pads) <= 4 else f"{pads[0]} … {pads[-1]}"
        rows.append(InstallRow(n, "jumper", "", "", "", text, "",
                               j.label(), "", 0.0))
    return rows


def _layout_scale(dpi: float) -> float:
    """Factor entre unidades de maquetación de QTextDocument (dpi lógico por
    defecto de Qt, el mismo que reporta un QPicture) y el dispositivo de
    destino. Las tablas se maquetan en esas unidades y se pintan escaladas:
    así el texto en puntos sale a su tamaño físico real a cualquier dpi."""
    return dpi / QPicture().logicalDpiY()


def _flow_doc(text: str, width: float, pt: int, k: float) -> QTextDocument:
    """Documento sin paginar de ``width`` px de dispositivo (``k`` =
    ``_layout_scale``). Su alto en el dispositivo es ``size().height()*k``."""
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Helvetica", pt))
    doc.setHtml(text)
    doc.setTextWidth(width / k)
    return doc


def _paged_doc(text: str, rect: QRectF, pt: int, k: float) -> QTextDocument:
    """Documento paginado al tamaño de ``rect`` (en unidades de maquetación)."""
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Helvetica", pt))
    doc.setPageSize(QSizeF(rect.width() / k, rect.height() / k))
    doc.setHtml(text)
    return doc


def _draw_scaled_doc(painter, doc: QTextDocument, x: float, y: float,
                     k: float, page_index: int = -1) -> None:
    """Pinta ``doc`` en (x, y) escalado por ``k``. Con ``page_index`` >= 0
    pinta solo esa página de un documento paginado."""
    painter.save()
    painter.translate(x, y)
    painter.scale(k, k)
    if page_index >= 0:
        # se pinta SOLO la franja de la página: QSvgGenerator no escribe
        # recortes, así que un setClipRect no basta (y en PDF dejaría el
        # resto de filas como texto oculto)
        ps = doc.pageSize()
        painter.translate(0, -page_index * ps.height())
        doc.drawContents(painter, QRectF(0, page_index * ps.height(),
                                         ps.width(), ps.height()))
    else:
        doc.drawContents(painter)
    painter.restore()


def _rows_that_fit(make_html, rows, width: float, height: float,
                   pt: int, k: float) -> int:
    """Cuántas filas (desde el principio) caben en ``height`` (búsqueda
    binaria sobre el alto real de la tabla maquetada)."""
    lo, hi = 0, len(rows)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        doc = _flow_doc(make_html(rows[:mid]), width, pt, k)
        if doc.size().height() * k <= height:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _step_points(panel, sid: str) -> tuple[list, set]:
    """Bornes y quiebres (mm) de los hilos, cables y puentes del paso
    ``sid`` y los ids de los equipos que tocan."""
    pts: list = []
    touched: set = set()
    wires, cables = panel.items_in_step(sid)
    for w in wires:
        pts += panel.wire_path(w)
        touched |= {w.a.device, w.b.device}
    for c in cables:
        pts += panel.cable_path(c)
        for pr in c.ends.values():
            pos = panel.pad_pos(pr)
            if pos is not None:
                pts.append(pos)
                touched.add(pr.device)
    for j in panel.jumpers_in_step(sid):
        for pr in j.pads:
            pos = panel.pad_pos(pr)
            if pos is not None:
                pts.append(pos)
                touched.add(pr.device)
    return pts, touched


def _step_view(panel, sid: str, bounds: QRectF) -> QRectF | None:
    """Recuadro (mm) de lo que toca el paso ``sid``: sus puntos más los
    equipos implicados, con margen y lado mínimo. ``None`` si el paso está
    vacío o el recuadro no es bastante menor que la plancha (no vale la
    pena ampliar)."""
    pts, touched = _step_points(panel, sid)
    if not pts:
        return None
    pts = list(pts)
    for did in touched:
        d = panel.device(did)
        if d is not None:
            dw, dh = d.size()
            pts += [(d.x, d.y), (d.x + dw, d.y + dh)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    w = max((max(xs) - min(xs)) * (1 + _ZOOM_MARGIN), _ZOOM_MIN_MM)
    h = max((max(ys) - min(ys)) * (1 + _ZOOM_MARGIN), _ZOOM_MIN_MM)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    view = _clamp_rect(QRectF(cx - w / 2, cy - h / 2, w, h), bounds)
    if (view.width() * view.height()
            >= _ZOOM_MAX_FRAC * bounds.width() * bounds.height()):
        return None
    return view


def _clamp_rect(r: QRectF, bounds: QRectF) -> QRectF:
    """``r`` desplazado (y recortado si hace falta) para quedar dentro de
    ``bounds``."""
    w, h = min(r.width(), bounds.width()), min(r.height(), bounds.height())
    x = min(max(r.center().x() - w / 2, bounds.left()), bounds.right() - w)
    y = min(max(r.center().y() - h / 2, bounds.top()), bounds.bottom() - h)
    return QRectF(x, y, w, h)


def _fit_view(view: QRectF, box: QRectF, bounds: QRectF) -> QRectF:
    """Amplía ``view`` a la proporción de ``box`` (más contexto alrededor
    en vez de franjas vacías), sin salir de ``bounds``."""
    ar = box.width() / max(box.height(), 1e-6)
    w, h = view.width(), view.height()
    if w / h < ar:
        w = h * ar
    else:
        h = w / ar
    c = view.center()
    return _clamp_rect(QRectF(c.x() - w / 2, c.y() - h / 2, w, h), bounds)


def _record_panel(panel, current, origin: QRectF,
                  clip: bool = False) -> QPicture:
    """Graba la plancha (en mm) en un QPicture con ``origin.topLeft()`` en
    (0, 0) y, con ``clip``, recortada a ``origin``. El desplazamiento y el
    recorte van DENTRO del picture: aplicados en el painter de destino no
    se respetan al reproducirlo sobre un QPdfWriter."""
    pic = QPicture()
    pp = QPainter(pic)
    try:
        pp.translate(-origin.x(), -origin.y())
        if clip:
            pp.setClipRect(origin)
        paint_panel(pp, panel, current)
    finally:
        pp.end()
    return pic


def _place_picture(painter, pic, x: float, y: float, s: float) -> None:
    """Reproduce ``pic`` (grabado con ``_record_panel``) con su origen en
    (x, y) y 1 mm = ``s`` px. drawPicture ya escala por la relación de dpi
    picture→dispositivo: se compensa."""
    dev = painter.device()
    painter.translate(x, y)
    painter.scale(s * pic.logicalDpiX() / dev.logicalDpiX(),
                  s * pic.logicalDpiY() / dev.logicalDpiY())
    painter.drawPicture(0, 0, pic)


def _draw_locator(painter, panel, current, bounds: QRectF, src: QRectF,
                  fig: QRectF, drawn: QRectF, focus: list, s: float,
                  dpi: float) -> None:
    """Miniatura de ubicación: la plancha completa en pequeño con un
    rectángulo rojo en la zona ampliada. Va en el hueco lateral de la
    figura si lo hay; si no, en la esquina que tape menos puntos del paso
    (``focus``, en mm)."""
    side = min(min(fig.width(), fig.height()) * 0.30, _mm(55, dpi))
    sm = side / max(bounds.width(), bounds.height())
    pad = _mm(1.2, dpi)
    gap = _mm(2, dpi)
    bw, bh = bounds.width() * sm + 2 * pad, bounds.height() * sm + 2 * pad
    if fig.right() - drawn.right() >= bw + gap:
        bx, by = drawn.right() + gap, drawn.top()
    elif drawn.left() - fig.left() >= bw + gap:
        bx, by = drawn.left() - gap - bw, drawn.top()
    else:
        inset = _mm(1, dpi)
        on_page = [QPointF(drawn.x() + (px - src.x()) * s,
                           drawn.y() + (py - src.y()) * s)
                   for px, py in focus]
        if on_page:
            cx = sum(q.x() for q in on_page) / len(on_page)
            cy = sum(q.y() for q in on_page) / len(on_page)
        else:
            cx, cy = drawn.center().x(), drawn.center().y()
        best = None
        for bx in (drawn.right() - inset - bw, drawn.left() + inset):
            for by in (drawn.bottom() - inset - bh, drawn.top() + inset):
                r = QRectF(bx, by, bw, bh).adjusted(-gap, -gap, gap, gap)
                hidden = sum(1 for q in on_page if r.contains(q))
                far = -abs(r.center().x() - cx) - abs(r.center().y() - cy)
                key = (hidden, far)
                if best is None or key < best[0]:
                    best = (key, bx, by)
        _, bx, by = best
    box = QRectF(bx, by, bw, bh)
    painter.save()
    painter.setPen(QPen(QColor("#616161"), _mm(0.25, dpi)))
    painter.setBrush(QColor("#ffffff"))
    painter.drawRect(box)
    painter.restore()

    painter.save()
    _place_picture(painter, _record_panel(panel, current, bounds),
                   bx + pad, by + pad, sm)
    painter.restore()

    zone = QRectF(bx + pad + (src.x() - bounds.x()) * sm,
                  by + pad + (src.y() - bounds.y()) * sm,
                  src.width() * sm, src.height() * sm)
    painter.save()
    painter.setPen(QPen(QColor("#e53935"), _mm(0.5, dpi)))
    painter.setBrush(Qt.NoBrush)
    painter.drawRect(zone)
    painter.restore()


def _draw_panel_figure(painter, panel, area: QRectF, current, caption: str,
                       dpi: float, zoom: float = 1.0,
                       view: QRectF | None = None,
                       mark: QRectF | None = None,
                       focus: list | None = None) -> None:
    """Dibuja la plancha (en mm) ajustada a ``area`` conservando la
    proporción, con el pie de figura justo debajo. Es VECTORIAL: se graba en
    un QPicture (las fuentes en puntos quedan proporcionadas a la plancha
    como en el lienzo) y se reproduce escalado sobre el dispositivo.

    Con ``view`` (recuadro en mm) se amplía a esa zona, recortando el resto,
    y se añade la miniatura de ubicación; el dispositivo debe respetar
    recortes (QSvgGenerator no lo hace). ``mark`` resalta una zona con un
    rectángulo rojo discontinuo sobre la vista completa."""
    cap_h = _mm(_INSTALL_CAPTION_MM, dpi)
    fig = QRectF(area.x(), area.y(), area.width(),
                 max(1.0, area.height() - cap_h))
    b = panel_bounds(panel)
    src = _fit_view(view, fig, b) if view is not None else b
    # el factor de diagrama solo REDUCE: el dibujo nunca sale de su recuadro
    # (el SVG no admite recortes y taparía la tabla)
    s = min(fig.width() / src.width(),
            fig.height() / src.height()) * min(zoom, 1.0)
    w, h = src.width() * s, src.height() * s
    x = fig.x() + max(0.0, (fig.width() - w) / 2)
    y = fig.y() + max(0.0, (fig.height() - h) / 2)
    drawn = QRectF(x, y, w, h)

    painter.save()
    if view is None:
        painter.setClipRect(fig)
    _place_picture(painter, _record_panel(panel, current, src, view is not None),
                   x, y, s)
    painter.restore()

    if view is not None:
        painter.save()
        painter.setPen(QPen(QColor("#9e9e9e"), _mm(0.25, dpi)))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(drawn)
        painter.restore()
        _draw_locator(painter, panel, current, b, src, fig, drawn,
                      focus or [], s, dpi)
    elif mark is not None:
        painter.save()
        pen = QPen(QColor("#e53935"), _mm(0.5, dpi))
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(QRectF(x + (mark.x() - b.x()) * s,
                                y + (mark.y() - b.y()) * s,
                                mark.width() * s, mark.height() * s))
        painter.restore()

    painter.save()
    f = QFont("Helvetica", 8)
    f.setItalic(True)
    painter.setFont(f)
    painter.setPen(QColor("#424242"))
    painter.drawText(QRectF(area.x(), min(y + h, fig.bottom()),
                            area.width(), cap_h),
                     Qt.AlignHCenter | Qt.AlignVCenter, caption)
    painter.restore()


def _install_pages(panel, content: QRectF, dpi: float, bom_pt: int = 9,
                   first_figure: int = 1, include_bom: bool = True,
                   diagram_scale: float = 1.0, term_wires=None,
                   zoom_steps: bool = True,
                   can_clip: bool = True) -> list[tuple]:
    """Páginas del manual de una plancha: ``[(nombre, dibujar(painter))]``.

    1) Vista general: plancha completa + BOM de instalación debajo.
    2) Una hoja por paso: encabezado (+ nota), dibujo con el paso resaltado
       y lo anterior atenuado, pie de figura y tabla de hilos debajo.
    Si una tabla no cabe bajo el dibujo, las filas restantes continúan en
    hojas extra que usan toda el área útil (encabezado de tabla repetido).
    Las figuras se numeran desde ``first_figure``.

    Con ``zoom_steps`` la hoja de un paso que ocupa una zona pequeña de la
    plancha se amplía a esa zona con una miniatura de ubicación. Si el
    dispositivo no recorta (``can_clip`` = False, SVG) se dibuja la vista
    completa con la zona marcada."""
    pages: list[tuple] = []
    gap = _mm(_INSTALL_GAP_MM, dpi)
    width = content.width()
    k = _layout_scale(dpi)
    bounds = panel_bounds(panel)
    n_steps = len(panel.steps)

    def heading_doc(title_html, note):
        """Encabezado + nota, sin pasar del 30 % del alto útil: una nota
        muy larga se recorta por líneas y termina en «…»."""
        lines = note.strip().splitlines() if note.strip() else []
        limit = content.height() * 0.30
        cut = False
        while True:
            body = "<br>".join(html.escape(x) for x in lines)
            if cut:
                body += " …"
            doc = _flow_doc(title_html + (f"<p>{body}</p>" if body else ""),
                            width, bom_pt, k)
            if not lines or doc.size().height() * k <= limit:
                return doc
            lines = lines[:-1]
            cut = True

    def add_sheet(heading_html, current, caption, rows, make_html,
                  cont_title, note="", view=None, focus=None):
        head = heading_doc(heading_html, note)
        mark = None
        if view is not None and not can_clip:
            view, mark = None, view
        top = content.y() + head.size().height() * k + gap
        avail = content.bottom() - top
        # alto que necesita el dibujo a todo el ancho (+ pie de figura): una
        # plancha apaisada no llena el alto reservado y la tabla sube
        natural = (width * bounds.height() / bounds.width()
                   * min(diagram_scale, 1.0) + _mm(_INSTALL_CAPTION_MM, dpi))
        first = None
        if rows:
            fig_h = min(avail * _INSTALL_FIG_FRAC, natural)
            table_top = top + fig_h + gap
            n_fit = _rows_that_fit(make_html, rows, width,
                                   content.bottom() - table_top, bom_pt, k)
            if n_fit:
                first = _flow_doc(make_html(rows[:n_fit]), width, bom_pt, k)
            if n_fit == len(rows):
                # la tabla cabe entera: el dibujo aprovecha el espacio libre
                fig_h = min(natural,
                            avail - 2 * gap - first.size().height() * k)
                table_top = top + fig_h + gap
        else:
            fig_h, table_top, n_fit = avail, content.bottom(), 0
        fig = QRectF(content.x(), top, width, max(1.0, fig_h))

        def draw(painter, head=head, fig=fig, first=first,
                 table_top=table_top, view=view, mark=mark):
            _draw_scaled_doc(painter, head, content.x(), content.y(), k)
            _draw_panel_figure(painter, panel, fig, current, caption, dpi,
                               diagram_scale, view, mark, focus)
            if first is not None:
                _draw_scaled_doc(painter, first, content.x(), table_top, k)
        pages.append((_sheet(panel), draw))

        rest = rows[n_fit:]
        if rest:
            doc = _paged_doc(make_html(rest, cont_title), content, bom_pt, k)
            for pi in range(max(1, doc.pageCount())):
                pages.append((_sheet(panel),
                              lambda painter, doc=doc, pi=pi:
                              _draw_scaled_doc(painter, doc, content.x(),
                                               content.y(), k, pi)))

    # ---- vista general -------------------------------------------------
    title = f"{display_name(panel)} — " + _tr("Overview")
    bom = install_bom(panel, term_wires) if include_bom else []
    add_sheet(f"<h2>{html.escape(title)}</h2>", None,
              _tr("Figure {0}: {1}").format(first_figure, _tr("Overview")),
              bom,
              lambda rs, ct="": _install_bom_html(rs, ct),
              _tr("Bill of materials") + " " + _tr("(continued)"))

    # ---- una hoja por paso ---------------------------------------------
    for i, step in enumerate(panel.steps):
        label = _tr("Wiring step {0} of {1}").format(i + 1, n_steps)
        heading = f"<h2>{html.escape(label)}: {html.escape(step.title)}</h2>"
        rows = step_rows(panel, step.id)
        rows += _jumper_rows(panel, panel.jumpers_in_step(step.id), len(rows))
        view = _step_view(panel, step.id, bounds) if zoom_steps else None
        caption = _tr("Figure {0}: {1}").format(first_figure + 1 + i, label)
        if view is not None and can_clip:
            caption += " " + _tr("(detail)")
        add_sheet(heading, i, caption, rows,
                  lambda rs, ct="": _step_table_html(rs, ct),
                  label + " " + _tr("(continued)"), step.note, view,
                  _step_points(panel, step.id)[0])

    # ---- hilos/cables sin paso: no se omiten del manual ------------------
    loose_w, loose_c = panel.unassigned()
    loose_j = panel.unassigned_jumpers()
    if loose_w or loose_c or loose_j:
        label = _tr("Wiring without step")
        rows = rows_for(panel, loose_w, loose_c)
        rows += _jumper_rows(panel, loose_j, len(rows))
        add_sheet(f"<h2>{html.escape(label)}</h2>", None,
                  _tr("Figure {0}: {1}").format(first_figure + 1 + n_steps,
                                               label),
                  rows,
                  lambda rs, ct="": _step_table_html(rs, ct),
                  label + " " + _tr("(continued)"))
    return pages


def _install_descriptors(panels, content: QRectF, dpi: float, bom_pt: int,
                         include_bom: bool, diagram_scale: float,
                         term_wires=None, zoom_steps: bool = True,
                         can_clip: bool = True) -> list:
    """Páginas de todas las planchas con la numeración de figuras corrida."""
    out: list = []
    fig = 1
    for panel in panels:
        out.extend(_install_pages(panel, content, dpi, bom_pt, fig,
                                  include_bom, diagram_scale, term_wires,
                                  zoom_steps, can_clip))
        loose_w, loose_c = panel.unassigned()
        loose = loose_w or loose_c or panel.unassigned_jumpers()
        fig += 1 + len(panel.steps) + (1 if loose else 0)
    return out


def _render_install_to_device(device, panels, fields_base: dict, *,
                              template: FrameTemplate | None,
                              bom_pt: int = 9, title_scale: float = 1.0,
                              diagram_scale: float = 1.0,
                              include_bom: bool = True, term_wires=None,
                              zoom_steps: bool = True) -> None:
    """Pinta el manual de instalación en ``device`` (QPdfWriter o QPrinter),
    con el mismo marco/cajetín que el resto de exportaciones."""
    template = template or FrameTemplate.generic(fields_base.get("logo", ""))
    dpi = device.resolution()
    page = QRectF(0, 0, device.width(), device.height())
    content = template.content_rect(page, dpi)
    base = dict(fields_base)
    base.setdefault("date", date.today().isoformat())

    pages = _install_descriptors(panels, content, dpi, bom_pt, include_bom,
                                 diagram_scale, term_wires, zoom_steps)
    total = len(pages)
    painter = QPainter(device)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    try:
        for idx, (pname, draw) in enumerate(pages):
            if idx > 0:
                device.newPage()
            fields = dict(base)
            fields.update(assembly=pname, page=idx + 1, pages=total,
                          **getattr(pname, "fields", {}))
            template.draw(painter, page, dpi, fields, title_scale)
            draw(painter)
    finally:
        painter.end()


def export_install_pdf(panels, path: str, fields_base: dict, *,
                       page_name: str = "A4", landscape: bool = False,
                       template: FrameTemplate | None = None,
                       bom_pt: int = 9, title_scale: float = 1.0,
                       diagram_scale: float = 1.0,
                       include_bom: bool = True, term_wires=None,
                       zoom_steps: bool = True, **_harness_opts) -> None:
    """Genera el manual de instalación de ``panels`` en un único PDF.
    Acepta las mismas opciones que ``export_pdf``; las propias de los
    ensamblajes (tabla de corte, armado, crimpado) se ignoran.
    ``term_wires(pn) -> int`` (hilos por terminal) se pasa a ``install_bom``;
    ``zoom_steps`` amplía las hojas de paso a la zona que tocan."""
    writer = QPdfWriter(path)
    apply_page(writer, page_name, landscape)
    writer.setResolution(300)
    _render_install_to_device(writer, panels, fields_base, template=template,
                              bom_pt=bom_pt, title_scale=title_scale,
                              diagram_scale=diagram_scale,
                              include_bom=include_bom, term_wires=term_wires,
                              zoom_steps=zoom_steps)


def export_install_svg(panels, path: str, fields_base: dict, *,
                       page_name: str = "A4", landscape: bool = False,
                       template: FrameTemplate | None = None,
                       bom_pt: int = 9, title_scale: float = 1.0,
                       diagram_scale: float = 1.0,
                       include_bom: bool = True, term_wires=None,
                       zoom_steps: bool = True,
                       **_harness_opts) -> list[str]:
    """Mismas hojas que ``export_install_pdf`` en SVG vectorial; con varias
    hojas se numeran ``nombre-01.svg``, ``nombre-02.svg``… Devuelve las
    rutas escritas. QSvgGenerator no escribe recortes: en vez de ampliar un
    paso se dibuja la plancha completa con su zona marcada en rojo."""
    from PySide6.QtSvg import QSvgGenerator
    from ..view.templates import page_size_mm

    template = template or FrameTemplate.generic(fields_base.get("logo", ""))
    dpi = _DESIGN_DPI
    wmm, hmm = page_size_mm(page_name, landscape)
    page = QRectF(0, 0, _mm(wmm, dpi), _mm(hmm, dpi))
    content = template.content_rect(page, dpi)
    base = dict(fields_base)
    base.setdefault("date", date.today().isoformat())
    pages = _install_descriptors(panels, content, dpi, bom_pt, include_bom,
                                 diagram_scale, term_wires, zoom_steps,
                                 can_clip=False)
    total = len(pages)

    root, ext = os.path.splitext(path)
    ext = ext or ".svg"
    files: list[str] = []
    for idx, (pname, draw) in enumerate(pages):
        fname = path if total == 1 else f"{root}-{idx + 1:02d}{ext}"
        gen = QSvgGenerator()
        gen.setFileName(fname)
        gen.setResolution(int(dpi))
        gen.setSize(QSize(int(page.width()), int(page.height())))
        gen.setViewBox(page)
        gen.setTitle(pname)
        gen.setDescription(base.get("project", ""))
        painter = QPainter(gen)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        try:
            fields = dict(base)
            fields.update(assembly=pname, page=idx + 1, pages=total,
                          **getattr(pname, "fields", {}))
            template.draw(painter, page, dpi, fields, title_scale)
            draw(painter)
        finally:
            painter.end()
        files.append(fname)
    return files


def preview_install_pdf(parent, panels, fields_base: dict, *,
                        page_name: str = "A4", landscape: bool = False,
                        template: FrameTemplate | None = None,
                        bom_pt: int = 9, title_scale: float = 1.0,
                        diagram_scale: float = 1.0,
                        include_bom: bool = True, term_wires=None,
                        zoom_steps: bool = True, **_harness_opts) -> None:
    """Vista previa de impresión del manual de instalación (mismas hojas
    que el PDF)."""
    from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

    printer = QPrinter(QPrinter.HighResolution)
    apply_page(printer, page_name, landscape)

    dlg = QPrintPreviewDialog(printer, parent)
    dlg.setWindowTitle(_tr("Print preview"))
    dlg.paintRequested.connect(
        lambda pr: _render_install_to_device(
            pr, panels, fields_base, template=template, bom_pt=bom_pt,
            title_scale=title_scale, diagram_scale=diagram_scale,
            include_bom=include_bom, term_wires=term_wires,
            zoom_steps=zoom_steps))
    try:
        dlg.resize(int(parent.width() * 0.8), int(parent.height() * 0.85))
    except Exception:
        pass
    dlg.exec()
