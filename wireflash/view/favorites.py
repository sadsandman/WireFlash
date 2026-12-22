"""Favoritos: componentes marcados con una estrella (arriba a la izquierda
de su miniatura) que aparecen primero en la librería y en los selectores
visuales. Se guardan por número de parte en la configuración del
programa, así que valen en todas las vistas y en todos los proyectos."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyledItemDelegate

_KEY = "favorites/part_numbers"
PN_ROLE = Qt.UserRole + 40      # número de parte del ítem (None = sin estrella)
RANK_ROLE = Qt.UserRole + 41    # orden original, para reordenar
STAR = 18.0                     # lado del área de la estrella

_favs: set[str] | None = None


def _settings():
    from PySide6.QtCore import QSettings
    return QSettings("WireFlash", "WireFlash")


def favorites() -> set[str]:
    global _favs
    if _favs is None:
        v = _settings().value(_KEY, [])
        if isinstance(v, str):
            v = [v]
        _favs = {str(x) for x in (v or []) if str(x)}
    return _favs


def is_favorite(pn: str) -> bool:
    return bool(pn) and pn in favorites()


class _Hub(QObject):
    changed = Signal(str)


_hub = _Hub()


def hub() -> _Hub:
    """Avisa (``changed(pn)``) cada vez que se marca o desmarca uno."""
    return _hub


def toggle(pn: str) -> bool:
    """Marca o desmarca ``pn``; devuelve si quedó como favorito."""
    if not pn:
        return False
    f = favorites()
    if pn in f:
        f.discard(pn)
    else:
        f.add(pn)
    _settings().setValue(_KEY, sorted(f))
    _hub.changed.emit(pn)
    return pn in f


def star_rect(item_rect: QRectF) -> QRectF:
    return QRectF(item_rect.left() + 2, item_rect.top() + 2, STAR, STAR)


def _star_path(r: QRectF) -> QPainterPath:
    import math
    c = r.center()
    ro, ri = r.width() / 2 - 1, r.width() / 4.6
    path = QPainterPath()
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5
        rad = ro if k % 2 == 0 else ri
        pt = QPointF(c.x() + rad * math.cos(a), c.y() + rad * math.sin(a))
        if k == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    return path


def paint_star(p: QPainter, r: QRectF, on: bool, hover: bool) -> None:
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    path = _star_path(r)
    if on:
        p.setPen(QPen(QColor("#8a6d00"), 1.2))
        p.setBrush(QColor("#ffc107"))
    else:
        p.setPen(QPen(QColor("#9e9e9e" if hover else "#7a7a7a"), 1.2))
        p.setBrush(QColor(255, 255, 255, 60 if hover else 0))
    p.drawPath(path)
    p.restore()


class StarDelegate(QStyledItemDelegate):
    """Dibuja la estrella de cada ítem con número de parte y la alterna con
    un clic (sin elegir ni arrastrar el ítem)."""

    def paint(self, p, option, index):
        super().paint(p, option, index)
        pn = index.data(PN_ROLE)
        if not pn:
            return
        from PySide6.QtWidgets import QStyle
        paint_star(p, star_rect(QRectF(option.rect)), is_favorite(pn),
                   bool(option.state & QStyle.State_MouseOver))

    def editorEvent(self, event, model, option, index):
        pn = index.data(PN_ROLE)
        if pn and event.type() in (QEvent.MouseButtonPress,
                                   QEvent.MouseButtonRelease,
                                   QEvent.MouseButtonDblClick):
            if event.button() == Qt.LeftButton and star_rect(
                    QRectF(option.rect)).contains(event.position()):
                if event.type() == QEvent.MouseButtonRelease:
                    toggle(pn)
                return True
        return super().editorEvent(event, model, option, index)


def resort(grid) -> None:
    """Pone los favoritos primero en una QListWidget (después de los ítems
    sin número de parte, como «Ninguno»), respetando el orden original."""
    cur = grid.currentItem()
    bar = grid.verticalScrollBar().value()
    items = [grid.takeItem(0) for _ in range(grid.count())]
    items.sort(key=lambda it: (
        0 if not it.data(PN_ROLE) else 1 if is_favorite(it.data(PN_ROLE))
        else 2, it.data(RANK_ROLE) or 0))
    grid.blockSignals(True)
    for it in items:
        grid.addItem(it)
    grid.blockSignals(False)
    if cur is not None:
        grid.setCurrentItem(cur)
    grid.verticalScrollBar().setValue(bar)


def install(grid) -> None:
    """Estrellas en ``grid`` y reordenar cuando cambie un favorito (en esta
    u otra vista). Cada ítem lleva PN_ROLE y RANK_ROLE."""
    grid.setMouseTracking(True)
    grid.setItemDelegate(StarDelegate(grid))

    def again(_pn, g=grid):
        try:
            resort(g)
            g.viewport().update()
        except RuntimeError:        # la lista ya no existe
            pass
    _hub.changed.connect(again)
    grid.destroyed.connect(lambda *_: _disconnect(again))


def _disconnect(fn) -> None:
    try:
        _hub.changed.disconnect(fn)
    except (RuntimeError, TypeError):
        pass


def prepare(grid, pn_of) -> None:
    """Anota en cada ítem su número de parte (``pn_of(item)``; None = sin
    estrella) y su orden actual, y pone los favoritos primero."""
    for row in range(grid.count()):
        it = grid.item(row)
        it.setData(PN_ROLE, pn_of(it) or None)
        it.setData(RANK_ROLE, row)
    resort(grid)


__all__ = ["favorites", "is_favorite", "toggle", "hub", "install", "prepare",
           "resort", "PN_ROLE", "RANK_ROLE"]
