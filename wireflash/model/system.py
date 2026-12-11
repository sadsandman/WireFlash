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
BLOCK_FREE = "free"               # extremo de cable al aire (su conector)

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

# Conector auxiliar: sirve para armar el sistema y generar los
# ensamblajes antes de elegir los conectores reales. El DRC lo marca como
# error mientras siga en el diseño.
PLACEHOLDER_PN = "AUX-CONN"
PLACEHOLDER_COLOR = "#ff6f00"


def is_placeholder(part_number: str) -> bool:
    return (part_number or "").strip().upper() == PLACEHOLDER_PN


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
    # posición fija a lo largo de su lado (0…1, desde la izquierda o desde
    # arriba), tomada del gabinete de la librería; < 0 = repartida
    pos: float = -1.0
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
        if kind != PORT_GLAND and not part_number:
            part_number = PLACEHOLDER_PN
        p = SystemPort(name or self.next_port_name(kind), kind,
                       part_number=part_number, side=side)
        self.ports.append(p)
        return p

    def port_pos(self, port: SystemPort) -> tuple[float, float]:
        """Posición del puerto en el borde: los de un mismo lado se
        reparten a lo largo de ese lado, en su orden."""
        span = self.h if port.side in ("left", "right") else self.w
        if port.pos is not None and port.pos >= 0:
            off = span * min(1.0, port.pos)
        else:
            same = [p for p in self.ports if p.side == port.side
                    and (p.pos is None or p.pos < 0)]
            i = next((k for k, p in enumerate(same) if p is port), 0)
            t = (i + 1) / (len(same) + 1)
            off = span * t
            # sobre la cuadrícula (si caben), para que los cables de dos
            # bloques se puedan poner en línea
            if span / (len(same) + 1) >= GRID:
                off = round(off / GRID) * GRID
        if port.side == "left":
            return self.x, self.y + off
        if port.side == "right":
            return self.x + self.w, self.y + off
        if port.side == "top":
            return self.x + off, self.y
        return self.x + off, self.y + self.h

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
        prefix = {BLOCK_ENCLOSURE: "CAJA-", BLOCK_INLINE: "UL-",
                  BLOCK_FREE: "X-"}.get(kind, "EQ-")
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
    sync_assembly(design, ln, h, find_connector, find_cable)
    return h


def _cable_sig(ln: SystemLink) -> str:
    return "|".join([ln.ref, ln.part_number, ln.cable_type, ln.gauge,
                     ",".join(ln.conductor_colors), f"{ln.length_mm:g}"])


def _new_cable(ln: SystemLink, find_cable: Callable | None):
    part = find_cable(ln.library, ln.part_number) if (
        find_cable and ln.part_number) else None
    if part is not None:
        cab = part.instantiate(ln.ref, ln.length_mm, 400.0, 200.0)
    else:
        from .harness import Cable
        cab = Cable(ln.ref, part_number=ln.part_number,
                    cable_type=ln.cable_type, gauge=ln.gauge,
                    conductor_colors=list(ln.conductor_colors) or ["BK"],
                    length_mm=ln.length_mm, x=400.0, y=200.0)
    if ln.conductor_colors:
        cab.conductor_colors = list(ln.conductor_colors)
    return cab


def _new_connector(pn: str, ref: str, n: int, x: float, y: float,
                   find_connector: Callable | None):
    from .harness import Connector, Pin
    part = find_connector("", pn) if (find_connector and pn) else None
    if is_placeholder(pn):
        # el auxiliar toma tantos pines como conductores tenga el cable
        con = Connector(ref, part_number=PLACEHOLDER_PN, x=x, y=y,
                        color=PLACEHOLDER_COLOR,
                        pins=[Pin(str(i + 1)) for i in range(max(n, 1))])
        if part is not None:
            con.library = part.library
            con.sku = part.sku
        return con
    if part is not None:
        return part.instantiate(ref, x, y)
    return Connector(ref, part_number=pn, x=x, y=y,
                     pins=[Pin(str(i + 1)) for i in range(max(n, 1))])


def _end_ref(design: SystemDesign, ln: SystemLink, side: str) -> str:
    b, p = design.endpoint(ln, side)
    if p is None:
        return side.upper()
    if b is not None and b.kind == BLOCK_INLINE:
        return f"{b.ref}-{p.name}"
    if b is not None and b.kind == BLOCK_FREE:
        return b.ref
    other_b, other_p = design.endpoint(ln, "b" if side == "a" else "a")
    if (side == "b" and other_p is not None and other_p.name == p.name
            and other_p.kind != PORT_GLAND):
        return f"{b.ref if b else ''}-{p.name}"
    return p.name


def sync_assembly(design: SystemDesign, ln: SystemLink, h: Harness,
                  find_connector: Callable | None = None,
                  find_cable: Callable | None = None) -> bool:
    """Lleva el ensamblaje ``h`` al estado del cable ``ln`` del sistema.

    El sistema manda: el cable (tipo, conductores, largo) y el conector de
    cada extremo se actualizan cuando cambian **en el sistema**. Lo que se
    haya cambiado solo en el ensamblaje (posiciones, terminales, hilos
    extra) se conserva. Devuelve True si cambió algo."""
    changed = False
    # --- cable ---------------------------------------------------------
    cab = next((c for c in h.cables if c.origin == ln.id), None)
    if cab is None:
        cab = next((c for c in h.cables
                    if not c.origin and c.ref == ln.ref), None)
        if cab is None and len(h.cables) == 1 and not h.cables[0].origin:
            cab = h.cables[0]
        if cab is not None:
            # ensamblaje de antes de la sincronización: se adopta tal cual
            cab.origin, cab.origin_sig = ln.id, _cable_sig(ln)
            changed = True
    sig = _cable_sig(ln)
    cable_new = cab is None
    if cab is None:
        cab = _new_cable(ln, find_cable)
        cab.origin, cab.origin_sig = ln.id, sig
        h.add_cable(cab)
        changed = True
    elif cab.origin_sig != sig:
        new = _new_cable(ln, find_cable)
        for attr in ("ref", "part_number", "cable_type", "gauge",
                     "conductor_colors", "length_mm", "library", "sku",
                     "manufacturer", "description", "image"):
            setattr(cab, attr, getattr(new, attr))
        cab.origin_sig = sig
        h.prune_orphan_wires()
        changed = cable_new = True
    n = len(cab.conductor_colors)

    # --- conectores de cada extremo -------------------------------------
    for side, cside, x in (("a", "L", 100.0), ("b", "R", 620.0)):
        b, p = design.endpoint(ln, side)
        tag = f"{ln.id}:{side}"
        con = next((c for c in h.connectors if c.origin == tag), None)
        if p is None or p.kind == PORT_GLAND:
            if con is not None:
                h.remove_connector(con.id)
                changed = True
            continue
        pn = cable_connector_pn(p) or PLACEHOLDER_PN
        ref = _end_ref(design, ln, side)
        if con is None:
            # ensamblajes de antes de la sincronización: por referencia
            con = next((c for c in h.connectors
                        if not c.origin and c.ref == ref), None)
            if con is not None:
                con.origin = tag
                con.origin_sig = f"{con.part_number}\n{con.ref}"
                changed = True
        fresh = cable_new
        if con is None:
            fresh = True
            con = _new_connector(pn, ref, n, x, 160.0, find_connector)
            con.origin, con.origin_sig = tag, f"{pn}\n{ref}"
            con.side = "right" if side == "a" else "left"
            h.add_connector(con)
            changed = True
        old_pn, _, old_ref = con.origin_sig.partition("\n")
        if con.origin_sig and old_pn != pn:
            # cambió en el sistema: conector nuevo en el mismo lugar, que
            # hereda los ids de los pines (los hilos siguen enganchados)
            new = _new_connector(pn, con.ref, n, con.x, con.y,
                                 find_connector)
            for old_pin, new_pin in zip(con.pins, new.pins):
                new_pin.id = old_pin.id
            new.id, new.side = con.id, con.side
            new.origin, new.origin_sig = tag, f"{pn}\n{old_ref}"
            h.connectors[h.connectors.index(con)] = new
            con = new
            h.prune_orphan_wires()
            changed = fresh = True
        if is_placeholder(pn) and n and len(con.pins) != n:
            con.resync_pins([str(i + 1) for i in range(n)])
            h.prune_orphan_wires()
            changed = fresh = True
        if old_ref != ref:
            # el puerto cambió de nombre en el sistema
            con.ref = ref
            con.origin_sig = f"{pn}\n{ref}"
            changed = True
        where = f"{b.ref if b else ''} {b.name if b else ''}".strip()
        if p.mate and p.part_number:
            where += f" · ↔ {p.part_number}"
        if where and con.description != where:
            con.description = where
            changed = True
        if not fresh:
            continue
        # conductor i → pin i, si ninguno de los dos está ocupado (solo al
        # crear o cambiar algo: un hilo quitado a mano no vuelve)
        busy = {(e.node, e.port) for w in h.wires for e in (w.a, w.b)}
        for i in range(min(n, len(con.pins))):
            pin_end = (con.id, con.pins[i].id)
            cab_end = (cab.id, f"{i}:{cside}")
            if pin_end in busy or cab_end in busy:
                continue
            h.add_wire(Wire(Endpoint("conn", *pin_end),
                            Endpoint("cable", *cab_end)))
            changed = True
    return changed


def sync_project(project, find_connector: Callable | None = None,
                 find_cable: Callable | None = None) -> list[str]:
    """Genera desde el sistema lo que falta y actualiza lo que cambió: una
    plancha por caja y un ensamblaje por cable. Devuelve los nombres de lo
    que se creó o cambió."""
    from .install import Panel, panel_preset
    design = project.system
    touched: list[str] = []
    for b in design.blocks:
        if b.kind != BLOCK_ENCLOSURE:
            continue
        panel = next((pl for pl in project.panels
                      if b.panel_id and pl.id == b.panel_id), None)
        pre = panel_preset(b.part_number or "")
        if panel is None:
            panel = Panel(f"{b.ref} {b.name}".strip())
            project.panels.append(panel)
            b.panel_id = panel.id
            touched.append(panel.name)
        elif not pre or panel.enclosure == pre[0]:
            continue
        if pre:
            panel.enclosure = pre[0]
            panel.width, panel.height = pre[2], pre[3]
            if panel.name not in touched:
                touched.append(panel.name)
    # el proyecto nuevo trae un ensamblaje vacío: se reemplaza
    if design.links and len(project.assemblies) == 1:
        a0 = project.assemblies[0]
        if (not a0.connectors and not a0.cables and not a0.wires
                and not design.link_for_assembly(a0.name)):
            project.assemblies = []
    for ln in design.links:
        h = next((a for a in project.assemblies
                  if ln.assembly and a.name == ln.assembly), None)
        if h is None:
            name = project.unique_name(f"{ln.ref} {design.describe(ln)}")
            h = build_assembly(design, ln, name, find_connector, find_cable)
            project.add_assembly(h)
            ln.assembly = h.name
            touched.append(h.name)
        elif sync_assembly(design, ln, h, find_connector, find_cable):
            touched.append(h.name)
    if not project.assemblies:
        project.add_assembly(Harness("Ensamblaje 1"))
    return touched


def cable_connector_pn(port: SystemPort) -> str:
    """Número de parte del conector que lleva el cable en ese puerto."""
    return (port.mate or port.part_number or "").strip()


def suggest_mate(part_number: str, find_mates: Callable | None) -> str:
    """Pareja sugerida por la librería para el conector del bloque
    (``find_mates(pn) -> [pn…]``)."""
    m = find_mates(part_number) if (find_mates and part_number) else []
    return m[0] if m else ""


def nearest_side(block: SystemBlock, x: float, y: float) -> str:
    """Lado del bloque más cercano al punto (para un puerto nuevo)."""
    d = {"left": abs(x - block.x), "right": abs(block.x + block.w - x),
         "top": abs(y - block.y), "bottom": abs(block.y + block.h - y)}
    return min(d, key=d.get)


def free_end_block(design: SystemDesign, x: float, y: float,
                   toward: tuple[float, float], name: str = "") -> SystemBlock:
    """Extremo de cable al aire en (x, y): un bloque chico con un puerto de
    conector (el auxiliar) mirando hacia el otro extremo del cable."""
    w, h = 120.0, 60.0
    dx, dy = toward[0] - x, toward[1] - y
    if abs(dx) >= abs(dy):
        side = "left" if dx < 0 else "right"
    else:
        side = "top" if dy < 0 else "bottom"
    bx = {"left": x, "right": x - w}.get(side, x - w / 2)
    by = {"top": y, "bottom": y - h}.get(side, y - h / 2)
    snap = lambda v: round(v / GRID) * GRID          # noqa: E731
    b = SystemBlock(design.next_ref(BLOCK_FREE), BLOCK_FREE, name=name,
                    x=snap(bx), y=snap(by), w=w, h=h)
    b.add_port(PORT_CONNECTOR, "", side, name="P1")
    return design.add_block(b)


_OPPOSITE = {"left": "right", "right": "left", "top": "bottom",
             "bottom": "top"}


def apply_enclosure(design: SystemDesign, b: SystemBlock, enc) -> None:
    """Aplica al bloque un gabinete de la librería: su número de parte y
    sus salidas de cable en el lado y la posición que trae. Los puertos con
    el mismo nombre se actualizan (conservan sus cables); los que no están
    en el gabinete se quitan si no tienen cable."""
    b.part_number = enc.part_number
    if not enc.ports:
        for p in b.ports:
            p.pos = -1.0
        return
    names = set()
    for tp in enc.ports:
        name = tp.get("name") or b.next_port_name(tp.get("kind", PORT_GLAND))
        names.add(name)
        port = next((p for p in b.ports if p.name == name), None)
        kind = tp.get("kind") or PORT_GLAND
        if port is None:
            port = b.add_port(kind, tp.get("part_number", ""),
                              tp.get("side", "bottom"), name=name)
        else:
            port.side = tp.get("side", "bottom")
            if tp.get("part_number"):
                port.part_number = tp["part_number"]
        port.kind = kind
        if kind != PORT_GLAND and not port.part_number:
            port.part_number = PLACEHOLDER_PN
        length = enc.side_length(port.side) or 1.0
        port.pos = max(0.0, min(1.0, float(tp.get("pos", 0)) / length))
    b.ports = [p for p in b.ports
               if p.name in names or design.links_at(b.id, p.id)]
    for p in b.ports:
        if p.name not in names:
            p.pos = -1.0


def free_to_joint(design: SystemDesign, b: SystemBlock,
                  find_mates: Callable | None = None) -> SystemPort | None:
    """Un extremo de cable al que llega otro cable ya no es un extremo: se
    vuelve una unión en línea (los dos conectores de los cables enchufados
    de frente). Devuelve el puerto libre para el cable nuevo, o None si el
    bloque no es un extremo o ya tiene más de dos cables."""
    if b.kind != BLOCK_FREE:
        return None
    used = [p for p in b.ports if design.links_at(b.id, p.id)]
    if len(used) > 2:
        return None
    if not used:
        used = b.ports[:1]
    if not used:
        return None
    first = used[0]
    second = used[1] if len(used) > 1 else None
    cx, cy = b.x + b.w / 2, b.y + b.h / 2
    b.kind = BLOCK_INLINE
    b.ref = design.next_ref(BLOCK_INLINE)
    b.name = ""
    b.w, b.h = 120.0, 60.0
    b.x = round((cx - b.w / 2) / GRID) * GRID
    b.y = round((cy - b.h / 2) / GRID) * GRID

    def mate_of(pn: str) -> str:
        if not pn or is_placeholder(pn):
            return PLACEHOLDER_PN
        return suggest_mate(pn, find_mates) or PLACEHOLDER_PN

    # en la unión cada puerto guarda el conector del bloque (part_number)
    # y el del cable que llega (mate)
    x = first.mate or first.part_number or PLACEHOLDER_PN
    first.name, first.mate, first.part_number = "A", x, mate_of(x)
    if second is None:
        second = SystemPort("B", PORT_CONNECTOR, part_number=x,
                            side=_OPPOSITE[first.side])
        second.mate = mate_of(x)
    else:
        y = second.mate or second.part_number or PLACEHOLDER_PN
        second.name, second.mate, second.part_number = "B", y, mate_of(y)
        if second.side == first.side:
            second.side = _OPPOSITE[first.side]
    b.ports = [first, second]
    return second


def normalize_free_ends(design: SystemDesign,
                        find_mates: Callable | None = None) -> int:
    """Extremos de cable con dos cables (de proyectos anteriores): se
    vuelven uniones en línea. Devuelve cuántos cambió."""
    n = 0
    for b in design.blocks:
        if b.kind == BLOCK_FREE and len(
                {p.id for p in b.ports if design.links_at(b.id, p.id)}) == 2:
            free_to_joint(design, b, find_mates)
            n += 1
    return n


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
