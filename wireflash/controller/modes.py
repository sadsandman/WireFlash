"""Modos de la ventana principal y lo que la ventana espera de cada uno.

``Mode`` es también el índice de la página en el área central, así que
sigue valiendo como entero (``set_mode(3)`` == ``set_mode(Mode.INSTALL)``).

Instalación y Sistema son widgets con su propio documento, selección e
historial. La ventana les delega las acciones de edición a través de
``ModeWidget`` en vez de preguntar en qué modo está en cada acción.
"""

from __future__ import annotations

from enum import IntEnum
from typing import Protocol


class Mode(IntEnum):
    DIAGRAM = 0
    BUILD = 1       # hojas de armado por cable
    CRIMP = 2       # hojas de crimpado por red
    INSTALL = 3
    SYSTEM = 4

    @property
    def has_own_panels(self) -> bool:
        """Modos que traen sus paneles en vez de usar los del diagrama."""
        return self in (Mode.INSTALL, Mode.SYSTEM)


class ModeWidget(Protocol):
    """Lo que un modo con documento propio ofrece a la ventana (menús
    Edición y Colocar, atajos)."""

    def undo(self) -> bool: ...

    def redo(self) -> bool: ...

    def copy_selection(self) -> int: ...

    def cut_selection(self) -> None: ...

    def paste(self) -> object: ...

    def delete_selected(self) -> object: ...

    def tool_actions(self) -> list: ...
