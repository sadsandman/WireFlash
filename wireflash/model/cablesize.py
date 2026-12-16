"""Diámetros reales (mm) de hilos y cables, para dibujarlos a escala.

El diámetro exterior de un cable es el de su hoja de datos (``od_mm``). Si
no se cargó, se calcula con sus conductores: cobre según el calibre,
aislamiento, cableado en círculo y chaqueta. Es una aproximación."""
from __future__ import annotations

import math

from .terminals import awg_value

# diámetro del círculo que encierra n hilos iguales, en diámetros de hilo
_BUNDLE = {1: 1.0, 2: 2.0, 3: 2.155, 4: 2.414, 5: 2.701, 6: 3.0, 7: 3.0,
           8: 3.304, 9: 3.613, 10: 3.813, 11: 3.924, 12: 4.029}
STRANDED = 1.15           # cobre flexible con respecto al alambre macizo
CORE_WALL = 0.4           # aislamiento de un conductor dentro de un cable
WIRE_WALL = 0.8           # aislamiento de un hilo suelto de tablero
JACKET_WALL = 0.8
UNKNOWN_OD = 7.0          # cable sin definir


def copper_od(gauge) -> float:
    """Diámetro del cobre flexible de ese calibre AWG (0 = no se sabe)."""
    g = awg_value(gauge)
    if g is None:
        return 0.0
    return 0.127 * 92 ** ((36.0 - g) / 39.0) * STRANDED


def wire_od(gauge) -> float:
    """Hilo suelto de tablero, con su aislamiento."""
    d = copper_od(gauge)
    return d + 2 * WIRE_WALL if d else 2.4


def core_od(gauge) -> float:
    """Conductor de un cable multiconductor, con su aislamiento."""
    d = copper_od(gauge)
    return d + 2 * CORE_WALL if d else 1.6


def estimated_od(cable) -> float:
    """Diámetro exterior calculado con los conductores del cable."""
    n = len(getattr(cable, "conductor_colors", None) or [])
    if not n:
        return UNKNOWN_OD
    k = _BUNDLE.get(n) or 1.155 * math.sqrt(n)
    shield = 0.6 if getattr(cable, "shield", "") else 0.0
    return round(core_od(cable.gauge) * k + shield + 2 * JACKET_WALL, 1)


def conductor_od(cable) -> float:
    """Cada conductor del cable con su aislamiento: el de la hoja de datos
    (``core_od_mm``) o el estimado por el calibre."""
    if cable is None:
        return 0.0
    return float(getattr(cable, "core_od_mm", 0) or 0) \
        or core_od(getattr(cable, "gauge", ""))


def cable_od(cable) -> float:
    """Diámetro exterior: el de la hoja de datos o el calculado."""
    if cable is None:
        return UNKNOWN_OD
    return float(getattr(cable, "od_mm", 0) or 0) or estimated_od(cable)
