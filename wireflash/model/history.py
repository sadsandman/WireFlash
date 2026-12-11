"""Deshacer / rehacer por instantáneas.

Cada modo guarda el estado completo de lo que edita (``to_dict()``) y esta
clase decide qué va a cada pila. No depende de Qt: el temporizador que agrupa
ediciones seguidas vive en el widget, que llama a ``commit`` al vencer.

Regla común a todos los modos: antes de deshacer o rehacer se confirma el
cambio pendiente, así un cambio nuevo invalida el rehacer.
"""

from __future__ import annotations


class SnapshotHistory:
    def __init__(self, state: dict | None = None, limit: int = 100) -> None:
        self.limit = limit
        self.last: dict | None = state
        self._undo: list[dict] = []
        self._redo: list[dict] = []

    # ----- estado -----------------------------------------------------
    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def reset(self, state: dict | None) -> None:
        """Olvida todo: ``state`` es el nuevo punto de partida."""
        self._undo.clear()
        self._redo.clear()
        self.last = state

    def rebase(self, state: dict | None) -> None:
        """Nuevo punto de partida sin tocar las pilas (p.ej. al volver a
        mostrar una plancha cuyo historial se conserva)."""
        self.last = state

    def commit(self, state: dict) -> bool:
        """Registra ``state`` si cambió. Devuelve True si se apiló algo."""
        if self.last is None:
            self.last = state
            return False
        if state == self.last:
            return False
        self._undo.append(self.last)
        del self._undo[:-self.limit]
        self._redo.clear()
        self.last = state
        return True

    # ----- deshacer / rehacer ----------------------------------------
    def undo(self, current: dict) -> dict | None:
        """Estado al que volver (o None si no hay nada que deshacer)."""
        self.commit(current)
        if not self._undo:
            return None
        self._redo.append(self.last)
        self.last = self._undo.pop()
        return self.last

    def redo(self, current: dict) -> dict | None:
        self.commit(current)
        if not self._redo:
            return None
        self._undo.append(self.last)
        self.last = self._redo.pop()
        return self.last
