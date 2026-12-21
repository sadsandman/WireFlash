"""Terminales de cableado y bornes: tipos, calibres y compatibilidad.

Un *terminal* es lo que se crimpa en la punta de un hilo (puntera/tubular,
ojo, horquilla, pin, faston, contacto de conector). Un *borne* es el punto
del equipo donde se conecta (tornillo, resorte, perno…). Este módulo no
depende de Qt: lo usan el DRC, el modo Instalación y los reportes.

Calibres en AWG (texto): "24", "14", "1/0"… Se comparan como números donde
un número menor es un hilo más grueso; "1/0" = 0, "2/0" = -1, etc.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --- tipos de terminal ------------------------------------------------------
TERM_FERRULE = "ferrule"      # puntera / tubular
TERM_RING = "ring"            # ojo
TERM_FORK = "fork"            # horquilla
TERM_PIN = "pin"              # pin macho
TERM_BLADE = "blade"          # faston / lengüeta
TERM_CONTACT = "contact"      # contacto de conector (crimp)
TERM_BARE = ""                # hilo desnudo (sin terminal)

TERM_TYPES = (TERM_FERRULE, TERM_RING, TERM_FORK, TERM_PIN, TERM_BLADE,
              TERM_CONTACT)

# --- tipos de borne (punto de conexión del equipo) --------------------------
PAD_ANY = ""                  # sin especificar: no se verifica
PAD_SCREW = "screw"           # tornillo de apriete (caja/brida)
PAD_SPRING = "spring"         # resorte / push-in
PAD_STUD = "stud"             # perno roscado (para ojo/horquilla)
PAD_TAB = "tab"               # lengüeta macho (para faston hembra)

PAD_TYPES = (PAD_ANY, PAD_SCREW, PAD_SPRING, PAD_STUD, PAD_TAB)

# qué terminales acepta cada tipo de borne (si el borne no da su propia lista)
PAD_ACCEPTS = {
    PAD_SCREW: (TERM_BARE, TERM_FERRULE, TERM_PIN, TERM_FORK),
    PAD_SPRING: (TERM_BARE, TERM_FERRULE, TERM_PIN),
    PAD_STUD: (TERM_RING, TERM_FORK),
    PAD_TAB: (TERM_BLADE,),
}

# terminales que se montan en un perno y deben coincidir con su medida
STUD_TERMS = (TERM_RING, TERM_FORK)


def awg_value(text) -> float | None:
    """'14' -> 14.0; '1/0' -> 0.0; '2/0' -> -1.0; vacío/ilegible -> None."""
    s = str(text or "").strip().upper().replace("AWG", "").strip()
    if not s:
        return None
    if s.endswith("/0"):
        try:
            return 1.0 - float(s[:-2])
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def awg_range(a, b) -> tuple[float, float] | None:
    """Rango (más fino, más grueso) como números AWG (fino = número mayor).
    Acepta los extremos en cualquier orden; uno vacío = mismo valor."""
    va, vb = awg_value(a), awg_value(b)
    if va is None and vb is None:
        return None
    if va is None:
        va = vb
    if vb is None:
        vb = va
    assert va is not None and vb is not None
    return max(va, vb), min(va, vb)


def awg_in_range(gauge, rng: tuple[float, float] | None) -> bool | None:
    """True/False si el calibre cabe en el rango; None si no se puede saber."""
    g = awg_value(gauge)
    if g is None or rng is None:
        return None
    thin, thick = rng
    return thick - 1e-9 <= g <= thin + 1e-9


def fits_gauge(term, gauge) -> bool:
    """¿El terminal admite ese calibre? Sin calibre o sin rango, sí."""
    return awg_in_range(gauge, awg_range(term.awg_from,
                                         term.awg_to)) is not False


def fmt_awg_range(a, b) -> str:
    rng = awg_range(a, b)
    if rng is None:
        return ""

    def f(v: float) -> str:
        if v <= 0:
            return f"{int(1 - v)}/0"
        return f"{v:g}"
    thin, thick = rng
    return f(thin) if thin == thick else f"{f(thin)}–{f(thick)}"


def stud_value(text) -> float | None:
    """'M4' -> 4.0; '#10' se deja sin valor (no métrico)."""
    s = str(text or "").strip().upper()
    if s.startswith("M"):
        try:
            return float(s[1:].replace(",", "."))
        except ValueError:
            return None
    return None


# --- especificación de un terminal (de la librería) -------------------------
@dataclass
class TermSpec:
    part_number: str = ""
    type: str = TERM_BARE
    awg_from: str = ""
    awg_to: str = ""
    stud: str = ""
    wires: int = 1            # hilos por terminal: 1, 2 (doble) o 3 (triple)
    color: str = ""
    description: str = ""

    @property
    def range(self) -> tuple[float, float] | None:
        return awg_range(self.awg_from, self.awg_to)

    @classmethod
    def from_part(cls, part) -> "TermSpec":
        return cls(part_number=getattr(part, "part_number", ""),
                   type=getattr(part, "term_type", "") or "",
                   awg_from=getattr(part, "awg_from", "") or "",
                   awg_to=getattr(part, "awg_to", "") or "",
                   stud=getattr(part, "stud", "") or "",
                   wires=max(1, int(getattr(part, "wires", 1) or 1)),
                   color=getattr(part, "term_color", "") or "",
                   description=getattr(part, "description", "") or "")


# --- especificación de un borne (de la huella del equipo) -------------------
@dataclass
class PadSpec:
    type: str = PAD_ANY
    awg_from: str = ""
    awg_to: str = ""
    stud: str = ""
    max_entries: int = 0      # terminales/hilos por borne (0 = sin límite)
    accepts: list = field(default_factory=list)   # vacío = según el tipo

    @property
    def range(self) -> tuple[float, float] | None:
        return awg_range(self.awg_from, self.awg_to)

    def accepted(self) -> tuple | None:
        """Tipos de terminal aceptados (None = cualquiera)."""
        if self.accepts:
            return tuple(self.accepts)
        return PAD_ACCEPTS.get(self.type)

    def is_empty(self) -> bool:
        return (not self.type and not self.awg_from and not self.awg_to
                and not self.stud and not self.max_entries and not self.accepts)

    def to_dict(self) -> dict:
        d: dict = {}
        if self.type:
            d["type"] = self.type
        if self.awg_from:
            d["awg_from"] = str(self.awg_from)
        if self.awg_to:
            d["awg_to"] = str(self.awg_to)
        if self.stud:
            d["stud"] = self.stud
        if self.max_entries:
            d["max_entries"] = int(self.max_entries)
        if self.accepts:
            d["accepts"] = list(self.accepts)
        return d

    @classmethod
    def from_dict(cls, d: dict | None) -> "PadSpec":
        d = d or {}
        try:
            n = int(d.get("max_entries", 0) or 0)
        except (TypeError, ValueError):
            n = 0
        acc = d.get("accepts") or []
        return cls(type=str(d.get("type", "") or ""),
                   awg_from=str(d.get("awg_from", "") or ""),
                   awg_to=str(d.get("awg_to", "") or ""),
                   stud=str(d.get("stud", "") or ""),
                   max_entries=max(0, n),
                   accepts=[str(a) for a in acc] if isinstance(acc, list) else [])

    def merged(self, override: "PadSpec | None") -> "PadSpec":
        """Esta spec (por defecto) con los campos que defina ``override``."""
        if override is None or override.is_empty():
            return self
        return PadSpec(type=override.type or self.type,
                       awg_from=override.awg_from or self.awg_from,
                       awg_to=override.awg_to or self.awg_to,
                       stud=override.stud or self.stud,
                       max_entries=override.max_entries or self.max_entries,
                       accepts=override.accepts or self.accepts)


def entries_for(wire_terms: list[TermSpec | None]) -> int:
    """Cuántas *entradas* ocupan en un borne los hilos dados según su
    terminal: los hilos con el mismo terminal doble/triple comparten una."""
    singles = 0
    shared: dict[str, tuple[int, int]] = {}
    for t in wire_terms:
        if t is not None and t.wires > 1:
            n, cap = shared.get(t.part_number, (0, t.wires))
            shared[t.part_number] = (n + 1, cap)
        else:
            singles += 1
    return singles + sum(-(-n // cap) for n, cap in shared.values())
