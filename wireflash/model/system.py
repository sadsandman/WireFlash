"""Modo Sistema: vista de arriba hacia abajo del proyecto.

El diseño empieza aquí: **bloques** (cajas NEMA / tableros y equipos de
campo) unidos por **cables** que salen por **puertos** (prensaestopas,
pasamuros o el conector del equipo). De cada caja se baja a su plancha
(modo Instalación) y de cada cable a su ensamblaje (modo Diagrama), que se
genera con los conectores de cada extremo.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from .harness import Endpoint, Harness, Wire, _filter, _new_id

BLOCK_ENCLOSURE = "enclosure"     # caja NEMA / tablero (tiene plancha)
BLOCK_DEVICE = "device"           # equipo de campo (motor, sensor, otro…)
BLOCK_INLINE = "inline"           # unión en línea: par de conectores pareja

PORT_GLAND = "gland"              # prensaestopas: el cable entra a la caja
PORT_BULKHEAD = "bulkhead"        # conector pasamuros en la pared de la caja
PORT_CONNECTOR = "connector"      # conector del equipo (p. ej. Deutsch)

SIDES = ("left", "right", "top", "bottom")

# prensaestopas habituales (rosca PG y métrica)
# Prensaestopas por tipo de rosca: (medida, sujeción mín. mm, máx. mm).
# Rangos de sujeción típicos de catálogo (orientativos: cada fabricante
# varía; se pueden escribir medidas propias).
GLAND_TYPES = {
    "PG": [("PG7", 3.0, 6.5), ("PG9", 4.0, 8.0), ("PG11", 5.0, 10.0),
           ("PG13.5", 6.0, 12.0), ("PG16", 10.0, 14.0),
           ("PG21", 13.0, 18.0), ("PG29", 18.0, 25.0)],
    "M": [("M12", 3.0, 6.5), ("M16", 4.5, 10.0), ("M20", 6.0, 12.0),
          ("M25", 9.0, 17.0), ("M32", 13.0, 21.0), ("M40", 19.0, 28.0)],
    "NPT": [('NPT 1/2"', 3.0, 9.5), ('NPT 3/4"', 6.0, 13.0),
            ('NPT 1"', 11.0, 18.0)],
}
GLAND_SIZES = [g[0] for v in GLAND_TYPES.values() for g in v]


def gland_range(size: str):
    """(mín, máx) de sujeción del prensaestopas, o None si no se conoce."""
    for v in GLAND_TYPES.values():
        for name, lo, hi in v:
            if name == size:
                return lo, hi
    return None


def gland_family(size: str) -> str:
    for fam, v in GLAND_TYPES.items():
        if any(name == size for name, *_ in v):
            return fam
    return ""

PORT_PREFIX = {PORT_GLAND: "PG", PORT_BULKHEAD: "XS", PORT_CONNECTOR: "J"}

GRID = 10.0


@dataclass
class SystemPort:
    """Punto por donde sale un cable de un bloque."""

    name: str
    kind: str = PORT_GLAND
    part_number: str = ""        # en el bloque: PG13.5, DT04-4P…
    library: str = ""
    # conector que lleva el CABLE en este puerto (la pareja del de arriba,
    # p. ej. DT06-4S para un DT04-4P); vacío = el mismo número de parte
    mate: str = ""
    side: str = "bottom"
    id: str = field(default_factory=_new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SystemPort":
        d = _filter(cls, d)
        if d.get("side") not in SIDES:
            d["side"] = "bottom"
        return cls(**d)


@dataclass
class SystemBlock:
    ref: str
    kind: str = BLOCK_ENCLOSURE
    name: str = ""
    part_number: str = ""        # tamaño de gabinete (PANEL_PRESETS) o PN
    x: float = 0.0
    y: float = 0.0
    w: float = 180.0
    h: float = 120.0
    panel_id: str = ""           # plancha del modo Instalación (cajas)
    ports: list = field(default_factory=list)
    id: str = field(default_factory=_new_id)

    def port(self, pid: str) -> Optional[SystemPort]:
        return next((p for p in self.ports if p.id == pid), None)

    def next_port_name(self, kind: str) -> str:
        prefix = PORT_PREFIX.get(kind, "P")
        used = {p.name for p in self.ports}
        n = 1
        while f"{prefix}{n}" in used:
            n += 1
        return f"{prefix}{n}"

    def add_port(self, kind: str = PORT_GLAND, part_number: str = "",
                 side: str = "bottom", name: str = "") -> SystemPort:
        p = SystemPort(name or self.next_port_name(kind), kind,
                       part_number=part_number, side=side)
        self.ports.append(p)
        return p

    def port_pos(self, port: SystemPort) -> tuple[float, float]:
        """Posición del puerto en el borde: los de un mismo lado se
        reparten a lo largo de ese lado, en su orden."""
        same = [p for p in self.ports if p.side == port.side]
        i = next((k for k, p in enumerate(same) if p is port), 0)
        t = (i + 1) / (len(same) + 1)
        if port.side == "left":
            return self.x, self.y + self.h * t
        if port.side == "right":
            return self.x + self.w, self.y + self.h * t
        if port.side == "top":
            return self.x + self.w * t, self.y
        return self.x + self.w * t, self.y + self.h

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ports"] = [p.to_dict() for p in self.ports]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "SystemBlock":
        d = _filter(cls, d)
        d["ports"] = [SystemPort.from_dict(p) for p in d.get("ports", [])
                      if isinstance(p, dict)]
        return cls(**d)


@dataclass
class SystemLink:
    """Cable entre dos puertos. El extremo ``a`` es el lado L del cable en
    su ensamblaje y el ``b`` el lado R."""

    ref: str
    a_block: str = ""
    a_port: str = ""
    b_block: str = ""
    b_port: str = ""
    part_number: str = ""
    library: str = ""
    cable_type: str = ""
    gauge: str = "22"
    conductor_colors: list = field(default_factory=list)
    length_mm: float = 0.0
    od_mm: float = 0.0           # diámetro exterior (para el prensaestopas)
    assembly: str = ""           # nombre del ensamblaje generado
    id: str = field(default_factory=_new_id)

    def label(self) -> str:
        t = self.cable_type or (f"{len(self.conductor_colors)}H "
                                f"{self.gauge}AWG"
                                if self.conductor_colors else "")
        return f"{self.ref} · {t}" if t else self.ref

    def end(self, side: str) -> tuple[str, str]:
        return ((self.a_block, self.a_port) if side == "a"
                else (self.b_block, self.b_port))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SystemLink":
        return cls(**_filter(cls, d))


class SystemDesign:
    def __init__(self) -> None:
        self.blocks: list[SystemBlock] = []
        self.links: list[SystemLink] = []

    def is_empty(self) -> bool:
        return not self.blocks and not self.links

    # ----- bloques -----------------------------------------------------
    def block(self, bid: str) -> Optional[SystemBlock]:
        return next((b for b in self.blocks if b.id == bid), None)

    def add_block(self, b: SystemBlock) -> SystemBlock:
        self.blocks.append(b)
        return b

    def remove_block(self, bid: str) -> None:
        self.blocks = [b for b in self.blocks if b.id != bid]
        self.links = [ln for ln in self.links
                      if ln.a_block != bid and ln.b_block != bid]

    def remove_port(self, block: SystemBlock, pid: str) -> None:
        block.ports = [p for p in block.ports if p.id != pid]
        self.links = [ln for ln in self.links
                      if (ln.a_block, ln.a_port) != (block.id, pid)
                      and (ln.b_block, ln.b_port) != (block.id, pid)]

    def next_ref(self, kind: str) -> str:
        prefix = {BLOCK_ENCLOSURE: "CAJA-",
                  BLOCK_INLINE: "UL-"}.get(kind, "EQ-")
        used = {b.ref for b in self.blocks}
        n = 1
        while f"{prefix}{n}" in used:
            n += 1
        return f"{prefix}{n}"

    def block_for_panel(self, panel_id: str) -> Optional[SystemBlock]:
        return next((b for b in self.blocks
                     if b.kind == BLOCK_ENCLOSURE and b.panel_id == panel_id
                     and panel_id), None)

    # ----- cables ------------------------------------------------------
    def link(self, lid: str) -> Optional[SystemLink]:
        return next((ln for ln in self.links if ln.id == lid), None)

    def add_link(self, ln: SystemLink) -> SystemLink:
        self.links.append(ln)
        return ln

    def remove_link(self, lid: str) -> None:
        self.links = [ln for ln in self.links if ln.id != lid]

    def next_link_ref(self) -> str:
        used = {ln.ref for ln in self.links}
        n = 1
        while f"W{n}" in used:
            n += 1
        return f"W{n}"

    def links_at(self, block_id: str, port_id: str = "") -> list:
        return [ln for ln in self.links
                if (ln.a_block == block_id and (not port_id
                                                or ln.a_port == port_id))
                or (ln.b_block == block_id and (not port_id
                                                or ln.b_port == port_id))]

    def endpoint(self, ln: SystemLink, side: str):
        bid, pid = ln.end(side)
        b = self.block(bid)
        return b, (b.port(pid) if b else None)

    def link_for_assembly(self, name: str) -> Optional[SystemLink]:
        return next((ln for ln in self.links
                     if ln.assembly and ln.assembly == name), None)

    def describe(self, ln: SystemLink) -> str:
        """«CAJA-1:PG1 → M1:J1»."""
        out = []
        for side in ("a", "b"):
            b, p = self.endpoint(ln, side)
            out.append(f"{b.ref if b else '?'}:{p.name if p else '?'}")
        return " → ".join(out)

    # ----- serialización ---------------------------------------------
    def to_dict(self) -> dict:
        return {"blocks": [b.to_dict() for b in self.blocks],
                "links": [ln.to_dict() for ln in self.links]}

    @classmethod
    def from_dict(cls, d: dict | None) -> "SystemDesign":
        s = cls()
        d = d if isinstance(d, dict) else {}
        s.blocks = [SystemBlock.from_dict(b) for b in d.get("blocks", [])
                    if isinstance(b, dict)]
        s.links = [SystemLink.from_dict(x) for x in d.get("links", [])
                   if isinstance(x, dict)]
        return s


# ===================================================================
#  Bajar a cada pieza
# ===================================================================
def build_assembly(design: SystemDesign, ln: SystemLink, name: str,
                   find_connector: Callable | None = None,
                   find_cable: Callable | None = None) -> Harness:
    """Ensamblaje del cable ``ln``: el cable y, en cada extremo que sale por
    un conector (del equipo o pasamuros), el conector que lo recibe con un
    hilo por conductor (conductor i → pin i). Los extremos que entran a una
    caja por prensaestopas quedan sueltos: se aterrizan en la plancha."""
    h = Harness(name)
    cab_part = find_cable(ln.library, ln.part_number) if (
        find_cable and ln.part_number) else None
    if cab_part is not None:
        cab = cab_part.instantiate(ln.ref, ln.length_mm, 400.0, 200.0)
    else:
        from .harness import Cable
        cab = Cable(ln.ref, part_number=ln.part_number,
                    cable_type=ln.cable_type, gauge=ln.gauge,
                    conductor_colors=list(ln.conductor_colors) or ["BK"],
                    length_mm=ln.length_mm, x=400.0, y=200.0)
    if ln.conductor_colors:
        cab.conductor_colors = list(ln.conductor_colors)
    h.add_cable(cab)
    used_refs: set[str] = set()
    for side, cside, x in (("a", "L", 100.0), ("b", "R", 680.0)):
        b, p = design.endpoint(ln, side)
        if p is None or p.kind == PORT_GLAND:
            continue
        # el cable lleva la PAREJA del conector del bloque
        pn = cable_connector_pn(p)
        part = find_connector("", pn) if (find_connector and pn) else None
        n = len(cab.conductor_colors)
        # referencia única: el nombre del puerto o «BLOQUE-PUERTO»
        ref = p.name if p.name not in used_refs else f"{b.ref}-{p.name}"
        if b is not None and b.kind == BLOCK_INLINE:
            ref = f"{b.ref}-{p.name}"
        used_refs.add(ref)
        if part is not None:
            con = part.instantiate(ref, x, 160.0)
        else:
            from .harness import Connector, Pin
            con = Connector(ref, part_number=pn, x=x, y=160.0,
                            pins=[Pin(str(i + 1)) for i in range(n)])
        # los pines miran hacia el cable
        con.side = "right" if side == "a" else "left"
        where = f"{b.ref if b else ''} {b.name if b else ''}".strip()
        if p.mate and p.part_number:
            where += f" · ↔ {p.part_number}"
        con.description = where or con.description
        h.add_connector(con)
        for i in range(min(n, len(con.pins))):
            h.add_wire(Wire(Endpoint("conn", con.id, con.pins[i].id),
                            Endpoint("cable", cab.id, f"{i}:{cside}")))
    return h


def cable_connector_pn(port: SystemPort) -> str:
    """Número de parte del conector que lleva el cable en ese puerto."""
    return (port.mate or port.part_number or "").strip()


def suggest_mate(part_number: str, find_mates: Callable | None) -> str:
    """Pareja sugerida por la librería para el conector del bloque
    (``find_mates(pn) -> [pn…]``)."""
    m = find_mates(part_number) if (find_mates and part_number) else []
    return m[0] if m else ""


def link_side_in_panel(design: SystemDesign, ln: SystemLink,
                       panel_id: str) -> str:
    """'a' / 'b' si ese extremo del cable entra a la caja de la plancha."""
    for side in ("a", "b"):
        b, _ = design.endpoint(ln, side)
        if b is not None and b.kind == BLOCK_ENCLOSURE \
                and b.panel_id == panel_id:
            return side
    return ""


def entry_points(panel, port: SystemPort, index: int = 0,
                 count: int = 1) -> list[list[float]]:
    """Chaqueta de un cable que entra a la plancha por el lado del
    prensaestopas: [punto interior, punto en el borde exterior]."""
    t = (index + 1) / (count + 1)
    w, h = panel.width, panel.height
    if port.side == "top":
        return [[w * t, 60.0], [w * t, -40.0]]
    if port.side == "left":
        return [[60.0, h * t], [-40.0, h * t]]
    if port.side == "right":
        return [[w - 60.0, h * t], [w + 40.0, h * t]]
    return [[w * t, h - 60.0], [w * t, h + 40.0]]
