"""Comandos básicos de los tres lienzos (Diagrama, Sistema, Instalación),
con las teclas de KiCad:

- M (o G): mover lo elegido siguiendo al mouse; clic para dejarlo, Esc o
  clic derecho para volver atrás.
- Flechas: correr lo elegido un paso de rejilla (con Mayús, diez).
- Inicio: encuadrar; F1 / F2: acercar / alejar.
- Ctrl+A: elegir todo. Ctrl+D: duplicar lo elegido.
- R en el Diagrama: girar el conector (su lado de salida) 90°.

Los demás (X/Y, Supr, E, W, J…) ya los tiene cada lienzo."""

from __future__ import annotations

import sys

from PySide6.QtCore import (QCoreApplication, QEvent, QObject, QPointF,
                            Qt, QT_TRANSLATE_NOOP)
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QGraphicsItem, QGraphicsView


def grid_step(scene) -> float:
    """El paso de rejilla del lienzo (el que usa su ``_snap``)."""
    mod = sys.modules.get(type(scene).__module__)
    try:
        return float(getattr(mod, "GRID", 10.0))
    except (TypeError, ValueError):
        return 10.0


def movable_selection(scene) -> list:
    """Lo elegido que se puede mover (sin las asas ni los hijos)."""
    return [it for it in scene.selectedItems()
            if it.flags() & QGraphicsItem.ItemIsMovable
            and it.parentItem() is None]


def nudge(scene, dx: float, dy: float) -> int:
    """Corre lo elegido (dx, dy) pasos de rejilla. Devuelve cuántos."""
    items = movable_selection(scene)
    step = grid_step(scene)
    for it in items:
        it.setPos(it.pos() + QPointF(dx * step, dy * step))
    return len(items)


def zoom(view: QGraphicsView, factor: float) -> None:
    if hasattr(view, "_auto_fit"):
        view._auto_fit = False
    view.scale(factor, factor)


def fit(view: QGraphicsView) -> None:
    for name in ("request_fit", "fit"):
        fn = getattr(view, name, None)
        if callable(fn):
            fn()
            return
    sc = view.scene()
    if sc is not None:
        view.fitInView(sc.itemsBoundingRect(), Qt.KeepAspectRatio)


def select_all(scene) -> int:
    n = 0
    for it in scene.items():
        if it.flags() & QGraphicsItem.ItemIsSelectable \
                and it.parentItem() is None and it.isVisible():
            it.setSelected(True)
            n += 1
    return n


class MoveTool(QObject):
    """Mover a lo KiCad: lo elegido sigue al mouse hasta el clic."""

    def __init__(self, view: QGraphicsView) -> None:
        super().__init__(view)
        self.view = view
        self._starts: dict = {}
        self._anchor = None

    @property
    def active(self) -> bool:
        return bool(self._starts)

    def _cursor_scene(self) -> QPointF:
        vp = self.view.viewport()
        return self.view.mapToScene(vp.mapFromGlobal(QCursor.pos()))

    def start(self) -> int:
        sc = self.view.scene()
        if sc is None or self.active:
            return 0
        items = movable_selection(sc)
        if not items:
            # como en KiCad: sin selección, se mueve lo que está bajo el mouse
            at = self.view.itemAt(self.view.viewport().mapFromGlobal(
                QCursor.pos()))
            while at is not None and at.parentItem() is not None:
                at = at.parentItem()
            if at is not None and at.flags() & QGraphicsItem.ItemIsMovable:
                sc.clearSelection()
                at.setSelected(True)
                items = [at]
        if not items:
            return 0
        self._starts = {it: QPointF(it.pos()) for it in items}
        self._anchor = self._cursor_scene()
        self.view.viewport().setMouseTracking(True)
        self.view.viewport().installEventFilter(self)
        self.view.viewport().setCursor(Qt.SizeAllCursor)
        return len(items)

    def _follow(self) -> None:
        d = self._cursor_scene() - self._anchor
        for it, p in self._starts.items():
            if it.scene() is not None:
                it.setPos(p + d)

    def finish(self, keep: bool = True) -> None:
        if not self.active:
            return
        if not keep:
            for it, p in self._starts.items():
                if it.scene() is not None:
                    it.setPos(p)
        self._starts = {}
        self._anchor = None
        self.view.viewport().removeEventFilter(self)
        self.view.viewport().unsetCursor()

    def eventFilter(self, obj, ev) -> bool:
        if not self.active:
            return False
        t = ev.type()
        if t == QEvent.MouseMove:
            self._follow()
            return True
        if t == QEvent.MouseButtonPress:
            self.finish(keep=ev.button() == Qt.LeftButton)
            return True
        if t in (QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            return True
        return False


class CanvasKeys(QObject):
    """Filtro de teclas para una vista. ``duplicate``: lo que hace Ctrl+D
    (copiar y pegar lo elegido); ``status``: mensajes a la barra."""

    def __init__(self, view: QGraphicsView, duplicate=None,
                 status=None) -> None:
        super().__init__(view)
        self.view = view
        self.mover = MoveTool(view)
        self._duplicate = duplicate
        self._status = status or (lambda text: None)
        view.installEventFilter(self)

    # ----- comandos (también los usa la paleta) -----------------------
    def move(self) -> bool:
        n = self.mover.start()
        if n:
            self._status(QCoreApplication.translate(
                "CanvasKeys", "Moving {0} item(s): click to place them, Esc "
                "or right click to cancel").format(n))
        else:
            self._status(QCoreApplication.translate(
                "CanvasKeys", "Select something to move (or point at it)"))
        return bool(n)

    def rotate(self) -> bool:
        sc = self.view.scene()
        fn = getattr(sc, "rotate_selected", None)
        if callable(fn):
            fn()
            return True
        return False

    def _has_selection(self) -> bool:
        sc = self.view.scene()
        return sc is not None and bool(sc.selectedItems())

    # ----- teclas -------------------------------------------------------
    def _handles(self, ev) -> bool:
        """¿Esta tecla es nuestra (con lo que hay ahora en el lienzo)?"""
        key, mods = ev.key(), ev.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        if self.mover.active:
            return key == Qt.Key_Escape
        if ctrl:
            if key == Qt.Key_A:
                return True
            return key == Qt.Key_D and self._has_selection() \
                and self._duplicate is not None
        if mods & (Qt.AltModifier | Qt.MetaModifier):
            return False
        if key in (Qt.Key_M, Qt.Key_G, Qt.Key_Home, Qt.Key_F1, Qt.Key_F2):
            return True
        if key == Qt.Key_R:
            return callable(getattr(self.view.scene(), "rotate_selected",
                                    None)) and self._is_diagram()
        if key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            sc = self.view.scene()
            return sc is not None and bool(movable_selection(sc))
        return False

    def _is_diagram(self) -> bool:
        return hasattr(self.view.scene(), "flip_selected")

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        if t == QEvent.ShortcutOverride and self._handles(ev):
            # le gana al atajo de la ventana (Ctrl+D = duplicar ensamblaje)
            ev.accept()
            return True
        if t != QEvent.KeyPress or not self._handles(ev):
            return False
        key = ev.key()
        sc = self.view.scene()
        ctrl = bool(ev.modifiers() & Qt.ControlModifier)
        if self.mover.active:
            self.mover.finish(keep=False)
            self._status(QCoreApplication.translate("CanvasKeys",
                                                    "Move cancelled"))
        elif ctrl and key == Qt.Key_A:
            self._status(QCoreApplication.translate(
                "CanvasKeys", "{0} item(s) selected").format(select_all(sc)))
        elif ctrl and key == Qt.Key_D and self._duplicate is not None:
            self._duplicate()
        elif key in (Qt.Key_M, Qt.Key_G):
            self.move()
        elif key == Qt.Key_R:
            self.rotate()
        elif key == Qt.Key_Home:
            fit(self.view)
        elif key == Qt.Key_F1:
            zoom(self.view, 1.25)
        elif key == Qt.Key_F2:
            zoom(self.view, 1 / 1.25)
        else:
            big = 10 if ev.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(key, 0) * big
            dy = {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(key, 0) * big
            nudge(sc, dx, dy)
        return True


# teclas de los lienzos para la lista de atajos y la paleta (el texto se
# traduce al mostrarlo, en el contexto "CanvasKeys")
CANVAS_KEYS = (
    ("M / G", QT_TRANSLATE_NOOP("CanvasKeys",
                                "Move the selection with the mouse")),
    ("←↑→↓", QT_TRANSLATE_NOOP("CanvasKeys", "Nudge the selection one grid "
                               "step (Shift: ten)")),
    ("R", QT_TRANSLATE_NOOP("CanvasKeys", "Rotate: devices and blocks; "
                            "connector output side in the Diagram")),
    ("X / Y", QT_TRANSLATE_NOOP("CanvasKeys", "Mirror the connector output "
                                "side (Diagram)")),
    ("E", QT_TRANSLATE_NOOP("CanvasKeys", "Edit the selected item "
                            "(Diagram)")),
    ("Del", QT_TRANSLATE_NOOP("CanvasKeys", "Delete the selection")),
    ("Ctrl+A", QT_TRANSLATE_NOOP("CanvasKeys", "Select all")),
    ("Ctrl+D", QT_TRANSLATE_NOOP("CanvasKeys", "Duplicate the selection")),
    ("Home", QT_TRANSLATE_NOOP("CanvasKeys", "Fit the view")),
    ("F1 / F2", QT_TRANSLATE_NOOP("CanvasKeys", "Zoom in / out")),
    ("Esc", QT_TRANSLATE_NOOP("CanvasKeys", "Cancel the current action")),
    ("W / J / S", QT_TRANSLATE_NOOP("CanvasKeys", "Wire / jumper / select "
                                    "tool (Installation)")),
)

__all__ = ["CANVAS_KEYS", "CanvasKeys", "MoveTool", "fit", "grid_step",
           "movable_selection", "nudge", "select_all", "zoom"]
