"""Sacar items de una escena sin destruirlos en el acto.

Un item que se saca de la escena con removeItem pasa a ser de Python y se
destruye apenas nadie lo referencia. Si eso ocurre mientras Qt todavía
está procesando un evento o un cambio de selección que lo incluye (soltar
un arrastre, seleccionar el cable dueño de unas asas…), Qt usa un objeto ya
destruido y el programa se cierra («pure virtual method called»). Aquí se
guardan hasta la siguiente vuelta del bucle de eventos."""
from PySide6.QtCore import QTimer

_pending: list = []


def _flush() -> None:
    _pending.clear()


def discard(item) -> None:
    """Saca ``item`` de su escena; se destruye en la próxima vuelta."""
    if item is None:
        return
    sc = item.scene()
    if sc is not None:
        sc.removeItem(item)
    if not _pending:
        QTimer.singleShot(0, _flush)
    _pending.append(item)


__all__ = ["discard"]
