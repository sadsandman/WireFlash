"""Capa de modelo: datos y logica de dominio (sin GUI)."""

from __future__ import annotations

from . import reports
from .harness import (
    ASSEMBLY_EXT,
    ASSEMBLY_FIELDS,
    AWG_SIZES,
    DEFAULT_NOTE_FIELDS,
    PROJECT_EXT,
    WIRE_COLORS,
    Cable,
    Connector,
    Endpoint,
    Harness,
    Note,
    Pin,
    Splice,
    TextNote,
    Wire,
)
from .library import CablePart, ComponentLibrary, Part, TerminalPart
from .project import Project

__all__ = [
    "ASSEMBLY_EXT", "ASSEMBLY_FIELDS", "AWG_SIZES", "DEFAULT_NOTE_FIELDS",
    "PROJECT_EXT", "WIRE_COLORS",
    "Cable", "CablePart", "ComponentLibrary", "Connector", "Endpoint",
    "Harness", "Note", "Part", "Pin", "Project", "Splice", "TerminalPart",
    "TextNote", "Wire", "reports",
]
