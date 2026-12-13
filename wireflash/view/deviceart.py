"""Imagen (SVG, PNG, JPG…) de un equipo de campo de la librería, recortada a
su cuerpo y estirada a sus medidas reales."""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPixmap

from ..model.deviceimage import WHOLE, clean_crop
from ..model.library import find_device

_CACHE: dict = {}
MAX_PX = 2000          # lado mayor de un recorte o una foto en memoria


def load_image(path: str):
    """QSvgRenderer o QPixmap de ese archivo, o None si no se puede leer."""
    if not path or not os.path.isfile(path):
        return None
    if path.lower().endswith(".svg"):
        from PySide6.QtSvg import QSvgRenderer
        r = QSvgRenderer(path)
        return r if r.isValid() else None
    # con la orientación que guardó la cámara
    rd = QImageReader(path)
    rd.setAutoTransform(True)
    img = rd.read()
    if img.isNull():
        return None
    if max(img.width(), img.height()) > 2 * MAX_PX:
        img = img.scaled(2 * MAX_PX, 2 * MAX_PX, Qt.KeepAspectRatio,
                         Qt.SmoothTransformation)
    return QPixmap.fromImage(img)


def image_size(art) -> tuple[float, float]:
    """Ancho y alto de la imagen, en sus propias unidades."""
    if hasattr(art, "viewBoxF"):
        r = art.viewBoxF()
        if r.width() > 0 and r.height() > 0:
            return r.width(), r.height()
        s = art.defaultSize()
        return float(max(1, s.width())), float(max(1, s.height()))
    return float(art.width()), float(art.height())


def paint_whole(p: QPainter, art, rect: QRectF) -> None:
    if hasattr(art, "viewBoxF"):
        art.render(p, rect)
    else:
        p.drawPixmap(rect, art, QRectF(art.rect()))


def rendered(art, side: int = 700) -> QImage:
    """La imagen entera en píxeles, con ese lado mayor."""
    w, h = image_size(art)
    k = side / max(w, h)
    img = QImage(max(1, round(w * k)), max(1, round(h * k)),
                 QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    paint_whole(p, art, QRectF(img.rect()))
    p.end()
    return img


def content_crop(art) -> tuple:
    """Recorte sin los márgenes: lo transparente o del color de la esquina
    (fondo blanco de una foto de catálogo)."""
    img = rendered(art).convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    bg = QColor(img.pixelColor(0, 0))

    def empty(x: int, y: int) -> bool:
        c = img.pixelColor(x, y)
        if c.alpha() < 20:
            return True
        return bg.alpha() >= 20 and max(
            abs(c.red() - bg.red()), abs(c.green() - bg.green()),
            abs(c.blue() - bg.blue())) < 28

    def first(outer, inner, at):
        for a in outer:
            # dos píxeles seguidos: un punto suelto no cuenta
            run = 0
            for b in inner:
                run = 0 if empty(*at(a, b)) else run + 1
                if run >= 2:
                    return a
        return None

    xs, ys = range(w), range(h)
    top = first(ys, xs, lambda a, b: (b, a))
    if top is None:
        return WHOLE
    bottom = first(reversed(ys), xs, lambda a, b: (b, a))
    left = first(xs, ys, lambda a, b: (a, b))
    right = first(reversed(xs), ys, lambda a, b: (a, b))
    if left is None or right is None or bottom is None:
        return WHOLE
    return clean_crop((left / w, top / h, (right - left + 1) / w,
                       (bottom - top + 1) / h))


def device_art(part):
    """Dibujo del cuerpo del equipo, listo para pintar, o None. Un SVG sin
    recortar queda vectorial; recortado pasa a píxeles, porque al exportar a
    SVG no se guardan recortes."""
    path = part.image_abs() if part is not None and part.image else ""
    if not path or not os.path.isfile(path):
        return None
    crop = clean_crop(getattr(part, "crop", None))
    key = (path, os.path.getmtime(path), crop)
    if key not in _CACHE:
        art = load_image(path)
        if art is not None and crop != WHOLE:
            w, h = image_size(art)
            if hasattr(art, "viewBoxF"):
                side = min(6000.0, MAX_PX * max(w, h)
                           / max(w * crop[2], h * crop[3]))
                art = QPixmap.fromImage(rendered(art, int(side)))
                w, h = float(art.width()), float(art.height())
            art = art.copy(round(crop[0] * w), round(crop[1] * h),
                           max(1, round(crop[2] * w)),
                           max(1, round(crop[3] * h)))
        _CACHE[key] = art
    return _CACHE[key]


def paint_device_art(p: QPainter, part_number: str, rect: QRectF) -> bool:
    """Pinta el equipo de la librería en ``rect``. False si no tiene imagen
    o no está en ninguna librería cargada."""
    art = device_art(find_device(part_number))
    if art is None:
        return False
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    paint_whole(p, art, rect)
    p.restore()
    return True
