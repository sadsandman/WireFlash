"""Modo Sistema: vista de arriba hacia abajo del proyecto.

El diseño empieza aquí: **bloques** (cajas NEMA / tableros y equipos de
campo) unidos por **cables** que salen por **puertos** (prensaestopas,
pasamuros o el conector del equipo). De cada caja se baja a su plancha
(modo Instalación) y de cada cable a su ensamblaje (modo Diagrama), que se
genera con los conectores de cada extremo.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from .harness import (
    Cable,
    Connector,
    Endpoint,
    Harness,
    known_fields,
    new_id,
    Pin,
    Wire,
)
from .configs import all_items, project_base_state
from . import install as _install
from .library import find_device
from .cablesize import cable_od
from .install import (
    apply_part_to_device,
    device_from_part,
    enclosure_frame,
    ENTRY_JACKET_MM,
    Footprint,
    Panel,
    panel_preset,
    PanelDevice,
    place_on_wall,
    wall_footprint,
    wall_point,
)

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
    # p. ej. DT06-4S para un DT04-4P); vacío = el mismo número de parte.
    # En un prensaestopas es el conector que se le crimpa al cable adentro
    # de la caja; vacío = conductores sueltos que se aterrizan en bornes
    mate: str = ""
    # prensaestopas: puerto (``port_tag``) del equipo de adentro de la caja
    # donde se enchufa ese conector de adentro
    inner: str = ""
    # backshell del conector del cable en este puerto y el codo a 90° que
    # va sobre él; pasan al ensamblaje y vuelven si se cambian allá
    backshell: str = ""
    backshell_adapter: str = ""
    side: str = "bottom"
    # posición fija a lo largo de su lado (0…1, desde la izquierda o desde
    # arriba), tomada del gabinete de la librería; < 0 = repartida
    pos: float = -1.0
    id: str = field(default_factory=new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SystemPort":
        d = known_fields(cls, d)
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
    id: str = field(default_factory=new_id)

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
        d = known_fields(cls, d)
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
    core_od_mm: float = 0.0      # cada conductor aislado (0 = por calibre)
    assembly: str = ""           # nombre del ensamblaje generado
    # punto de paso fijado a mano al arrastrar el cable ([x, y]); vacío =
    # recorrido automático
    bend: list = field(default_factory=list)
    id: str = field(default_factory=new_id)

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
        return cls(**known_fields(cls, d))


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
        self._drop_inner(lambda tag: tag.startswith(f"port:{bid}:"))

    def remove_port(self, block: SystemBlock, pid: str) -> None:
        block.ports = [p for p in block.ports if p.id != pid]
        self.links = [ln for ln in self.links
                      if (ln.a_block, ln.a_port) != (block.id, pid)
                      and (ln.b_block, ln.b_port) != (block.id, pid)]
        self._drop_inner(lambda tag: tag == f"port:{block.id}:{pid}")

    def _drop_inner(self, gone) -> None:
        for b in self.blocks:
            for p in b.ports:
                if p.inner and gone(p.inner):
                    p.inner = ""

    def port_by_tag(self, tag: str):
        """(bloque, puerto) de un ``port_tag``; (None, None) si no está."""
        _, _, rest = (tag or "").partition(":")
        bid, _, pid = rest.partition(":")
        b = self.block(bid)
        return (b, b.port(pid)) if b is not None and b.port(pid) \
            else (None, None)

    def glands_into(self, block_id: str, port_id: str = "") -> list:
        """Prensaestopas cuyo conector de adentro se enchufa en ese equipo
        (o en ese puerto suyo): [(caja, prensaestopas)]."""
        pre = f"port:{block_id}:" + (port_id or "")
        return [(b, p) for b in self.blocks for p in b.ports
                if p.inner and (p.inner == pre if port_id
                                else p.inner.startswith(pre))]

    def port_used(self, block_id: str, port_id: str) -> bool:
        """El puerto tiene un cable o recibe el conector de adentro de un
        prensaestopas."""
        return bool(self.links_at(block_id, port_id)
                    or self.glands_into(block_id, port_id))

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
def port_tag(block_id: str, port_id: str) -> str:
    """Origen de un conector del ensamblaje: el puerto del sistema. Los
    cables que llegan al mismo puerto comparten ese conector."""
    return f"port:{block_id}:{port_id}"


def harness_groups(design: SystemDesign) -> list[list[SystemLink]]:
    """Cables que forman un mismo arnés: los que llegan al mismo conector
    (mismo puerto, que no sea prensaestopas). Cada grupo es un ensamblaje;
    una unión en línea separa arneses (A y B son conectores distintos)."""
    parent = {ln.id: ln.id for ln in design.links}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner: dict = {}
    for ln in design.links:
        for side in ("a", "b"):
            b, p = design.endpoint(ln, side)
            if b is None or p is None or p.kind == PORT_GLAND:
                continue
            key = (b.id, p.id)
            if key in owner:
                parent[root(ln.id)] = root(owner[key])
            else:
                owner[key] = ln.id
    groups: dict = {}
    for ln in design.links:
        groups.setdefault(root(ln.id), []).append(ln)
    return list(groups.values())


def group_label(design: SystemDesign, grp: list[SystemLink]) -> str:
    """«W1 CAJA-1:PG1 → UL-1:A» o, si son varios, «W1+W4 UL-1:A» (el
    conector que los junta)."""
    if len(grp) == 1:
        return f"{grp[0].ref} {design.describe(grp[0])}"
    seen: dict = {}
    shared = ""
    for ln in grp:
        for side in ("a", "b"):
            b, p = design.endpoint(ln, side)
            if b is None or p is None or p.kind == PORT_GLAND:
                continue
            k = (b.id, p.id)
            if k in seen and seen[k] != ln.id and not shared:
                shared = f"{b.ref}:{p.name}"
            seen.setdefault(k, ln.id)
    return "+".join(ln.ref for ln in grp) + (f" {shared}" if shared else "")


def _link_tags(design: SystemDesign, ln: SystemLink) -> set[str]:
    tags = {f"{ln.id}:a", f"{ln.id}:b"}
    for side in ("a", "b"):
        bid, pid = ln.end(side)
        tags.add(port_tag(bid, pid))
    return tags


def move_link_items(design: SystemDesign, src: Harness, dst: Harness,
                    ln: SystemLink, everything: bool = False) -> None:
    """Pasa el cable ``ln`` (y sus conectores e hilos) del ensamblaje
    ``src`` al ``dst``, debajo de lo que ya hay. Con ``everything`` se pasa
    todo ``src`` (al juntar dos ensamblajes en un arnés): notas, textos,
    empalmes y lo agregado a mano incluidos. Lo hecho a mano no se pierde;
    si ``dst`` ya tiene el conector de ese puerto, el de ``src`` sobra y
    los conductores se vuelven a enganchar al que queda."""
    tags = _link_tags(design, ln)
    if everything:
        cables = list(src.cables)
        cons = list(src.connectors)
        extra = list(src.splices) + list(src.notes) + list(src.texts)
    else:
        cables = [c for c in src.cables if c.origin == ln.id]
        # el conector de un puerto al que también llega otro cable que se
        # queda en src no se mueve
        staying = [c.origin for c in src.cables
                   if c.origin and c.origin != ln.id]
        cons = [c for c in src.connectors if c.origin in tags
                and not any(_shares(design, lid, c.origin)
                            for lid in staying)]
        extra = []
    if not cables and not cons and not extra:
        return
    dst_tags = {c.origin: c for c in dst.connectors if c.origin}
    ys = [o.y for o in dst.cables + dst.connectors] or [0.0]
    ys_src = [o.y for o in cables + cons] or [0.0]
    dy = max(ys) + 220.0 - min(ys_src)
    moved = set()
    dropped = set()
    for c in cons:
        tag = _norm_tag(design, c.origin)
        if tag and tag in {_norm_tag(design, t) for t in dst_tags}:
            dropped.add(c.id)
            continue
        c.y += dy
        dst.add_connector(c)
        moved.add(c.id)
    for c in cables:
        c.y += dy
        dst.add_cable(c)
        moved.add(c.id)
        if any(w.touches(d) for w in src.wires for d in dropped
               if w.touches(c.id)):
            # se vuelve a enganchar al conector compartido al sincronizar
            c.origin_sig = ""
    for o in extra:
        o.y += dy
    dst.splices += [o for o in extra if o in src.splices]
    dst.notes += [o for o in extra if o in src.notes]
    dst.texts += [o for o in extra if o in src.texts]
    moved |= {o.id for o in src.splices if o in extra}
    keep = []
    for w in src.wires:
        if w.a.node in moved and w.b.node in moved:
            dst.wires.append(w)
        elif not (w.a.node in moved or w.b.node in moved):
            keep.append(w)
    src.wires = keep
    src.cables = [c for c in src.cables if c.id not in moved]
    src.connectors = [c for c in src.connectors
                      if c.id not in moved and c.id not in dropped]
    if everything:
        src.splices, src.notes, src.texts = [], [], []
    src.prune_orphan_wires()


def _norm_tag(design: SystemDesign, tag: str) -> str:
    """Etiqueta de conector antigua «<cable>:<lado>» → la del puerto."""
    if not tag or tag.startswith("port:"):
        return tag
    lid, _, side = tag.rpartition(":")
    ln = design.link(lid)
    if ln is None or side not in ("a", "b"):
        return tag
    return port_tag(*ln.end(side))


def _shares(design: SystemDesign, link_id: str, con_tag: str) -> bool:
    ln = design.link(link_id)
    return ln is not None and _norm_tag(design, con_tag) in {
        _norm_tag(design, t) for t in _link_tags(design, ln)}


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
        cab = Cable(ln.ref, part_number=ln.part_number,
                    cable_type=ln.cable_type, gauge=ln.gauge,
                    conductor_colors=list(ln.conductor_colors) or ["BK"],
                    length_mm=ln.length_mm, x=400.0, y=200.0)
    if ln.conductor_colors:
        cab.conductor_colors = list(ln.conductor_colors)
    return cab


def _new_connector(pn: str, ref: str, n: int, x: float, y: float,
                   find_connector: Callable | None):
    part = find_connector("", pn) if (find_connector and pn) else None
    if is_placeholder(pn):
        # el auxiliar toma tantos pines como conductores tenga el cable
        con = Connector(ref, part_number=PLACEHOLDER_PN, x=x, y=y,
                        color=PLACEHOLDER_COLOR,
                        pins=[Pin(str(i + 1)) for i in range(max(n, 1))])
        if part is not None:
            con.library = part.library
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


def _sync_backshell(port: SystemPort, con, new_pn: str,
                    find_connector: Callable | None) -> bool:
    """Backshell y codo: los dos lados se pueden cambiar. Gana el que
    cambió desde la última vez (``con.origin_shell``); si el conector del
    cable cambió por uno en que no calza, se quita. True si cambió algo."""
    if new_pn and port.backshell and find_connector:
        part = find_connector("", new_pn)
        own = list(getattr(part, "compatible_backshells", []) or [])
        if own and port.backshell not in own:
            port.backshell = port.backshell_adapter = ""
    sys_v = f"{port.backshell}|{port.backshell_adapter}"
    con_v = f"{con.backshell}|{con.backshell_adapter}"
    changed = False
    if sys_v != con_v:
        last = con.origin_shell
        if last == sys_v or (not last and sys_v == "|"):
            # cambió en el ensamblaje (o se puso ahí antes de existir esto)
            port.backshell = con.backshell
            port.backshell_adapter = con.backshell_adapter
        else:
            con.backshell = port.backshell
            con.backshell_adapter = port.backshell_adapter
        changed = True
    now = f"{con.backshell}|{con.backshell_adapter}"
    if con.origin_shell != now:
        con.origin_shell = now
        changed = True
    return changed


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
    # posición: un cable que llega a un conector que ya está en la hoja
    # (otro cable del mismo arnés) sale de ese conector; si no, debajo de
    # lo que ya hay
    pos = {"a": 100.0, "b": 620.0}
    row_y = 160.0
    if cab is None:
        anchor = None
        for side in ("a", "b"):
            tag = port_tag(*ln.end(side))
            con = next((c for c in h.connectors
                        if _norm_tag(design, c.origin) == tag), None)
            if con is not None:
                anchor = (side, con)
                break
        if h.cables or h.connectors:
            row_y = max(o.y for o in h.cables + h.connectors) + 200.0
        cx = 400.0
        if anchor is not None:
            side, con = anchor
            step = 260.0 if side == "a" else -260.0
            cx = con.x + step
            pos = {side: con.x, ("b" if side == "a" else "a"):
                   con.x + 2 * step}
            # llega por la derecha del conector: lo nuevo va a su izquierda
            # y puede quedar fuera de la hoja; se corre todo lo que hay
            short = 100.0 - min(pos.values())
            if short > 0:
                for o in (h.connectors + h.cables + h.splices + h.notes
                          + h.texts):
                    o.x += short
                cx += short
                pos = {k: v + short for k, v in pos.items()}
        cab = _new_cable(ln, find_cable)
        cab.x, cab.y = cx, row_y + 40.0
        cab.origin, cab.origin_sig = ln.id, sig
        h.add_cable(cab)
        changed = True
    elif cab.origin_sig != sig:
        new = _new_cable(ln, find_cable)
        for attr in ("ref", "part_number", "cable_type", "gauge",
                     "conductor_colors", "length_mm", "library",
                     "manufacturer", "description", "image", "shield",
                     "twist"):
            setattr(cab, attr, getattr(new, attr))
        cab.origin_sig = sig
        h.prune_orphan_wires()
        changed = cable_new = True
    n = len(cab.conductor_colors)

    # --- conectores de cada extremo -------------------------------------
    for side, cside in (("a", "L"), ("b", "R")):
        x = pos[side]
        b, p = design.endpoint(ln, side)
        bid, pid = ln.end(side)
        tag = port_tag(bid, pid)
        legacy = f"{ln.id}:{side}"
        con = next((c for c in h.connectors if c.origin == tag), None)
        old = next((c for c in h.connectors if c.origin == legacy), None)
        if p is None or not cable_connector_pn(p) and p.kind == PORT_GLAND:
            for c in (con, old):
                if c is not None and not any(
                        o is not ln and tag in _link_tags(design, o)
                        for o in design.links):
                    h.remove_connector(c.id)
                    changed = True
            continue
        fresh = cable_new
        if old is not None:
            if con is None:
                # etiqueta de antes de los arneses: pasa a ser la del puerto
                old.origin = tag
                con = old
            else:
                # dos ensamblajes juntados: queda un solo conector
                h.remove_connector(old.id)
                fresh = True
            changed = True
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
        if con is None:
            fresh = True
            con = _new_connector(pn, ref, n, x, row_y, find_connector)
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
        # el auxiliar toma tantos pines como conductores lleguen a él
        want = sum(len(o.conductor_colors) or 1 for o in design.links
                   if tag in _link_tags(design, o)) or n
        if is_placeholder(pn) and want and len(con.pins) != want:
            con.resync_pins([str(i + 1) for i in range(want)])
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
        if where and con.location != where:
            con.location = where
            changed = True
        if _sync_backshell(p, con, pn if old_pn != pn and con.origin_sig
                           else "", find_connector):
            changed = True
        if not fresh:
            continue
        # conductor i → pin i o, si está ocupado (otro cable del arnés en el
        # mismo conector), al siguiente libre. Solo al crear o cambiar algo:
        # un hilo quitado a mano no vuelve
        busy = {(e.node, e.port) for w in h.wires for e in (w.a, w.b)}
        free = [pp.id for pp in con.pins if (con.id, pp.id) not in busy]
        for i in range(n):
            cab_end = (cab.id, f"{i}:{cside}")
            if cab_end in busy or not free:
                continue
            pin = con.pins[i].id if i < len(con.pins) else ""
            pin = pin if pin in free else free[0]
            free.remove(pin)
            h.add_wire(Wire(Endpoint("conn", con.id, pin),
                            Endpoint("cable", *cab_end)))
            changed = True
    return changed


def sync_project(project, find_connector: Callable | None = None,
                 find_cable: Callable | None = None) -> list[str]:
    """Genera desde el sistema lo que falta y actualiza lo que cambió: una
    plancha por caja y un ensamblaje por cable. Devuelve los nombres de lo
    que se creó o cambió."""
    with project_base_state(project):
        return _sync_project(project, find_connector, find_cable)


def _sync_project(project, find_connector, find_cable) -> list[str]:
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
        else:
            # la caja se renombró en el Sistema: su plancha también
            label = f"{b.ref} {b.name}".strip()
            if panel.name not in (label, b.name.strip()):
                panel.name = label
                touched.append(panel.name)
            if not pre or panel.enclosure == pre[0]:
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
    # un ensamblaje por arnés: los cables que llegan al mismo conector van
    # juntos en la misma hoja
    by_name = {a.name: a for a in project.assemblies}
    claimed: set = set()
    for grp in harness_groups(design):
        main = None
        for ln in grp:
            a = by_name.get(ln.assembly) if ln.assembly else None
            if a is not None and a.name not in claimed:
                main = a
                break
        if main is None:
            main = Harness(project.unique_name(group_label(design, grp)))
            project.add_assembly(main)
            by_name[main.name] = main
            touched.append(main.name)
        def repoint(old: str, new: str) -> None:
            # los cables ya jalados a una plancha siguen a su hoja
            for pl in project.panels:
                for pc in all_items(pl, "cables"):
                    if pc.assembly == old:
                        pc.assembly = new
            for o in design.links:
                if o.assembly == old:
                    o.assembly = new

        # la hoja con el nombre automático de un solo cable pasa a llamarse
        # como el arnés («W1+W4 UL-1:A»)
        if len(grp) > 1 and any(main.name == f"{o.ref} {design.describe(o)}"
                                for o in grp):
            old = main.name
            by_name.pop(old, None)
            main.name = project.unique_name(group_label(design, grp))
            by_name[main.name] = main
            repoint(old, main.name)
            touched.append(main.name)
        claimed.add(main.name)
        for ln in grp:
            a = by_name.get(ln.assembly) if ln.assembly else None
            if a is not None and a is not main:
                # la hoja de otro cable del arnés se junta en esta; si sigue
                # siendo de otro arnés, solo se pasa este cable
                rest = [o for o in design.links if o.assembly == a.name
                        and o not in grp]
                move_link_items(design, a, main, ln, everything=not rest)
                if not rest and a in project.assemblies:
                    project.remove_assembly(a)
                    by_name.pop(a.name, None)
                    repoint(a.name, main.name)
                if a.name not in touched:
                    touched.append(a.name)
            ln.assembly = main.name
            if (sync_assembly(design, ln, main, find_connector, find_cable)
                    and main.name not in touched):
                touched.append(main.name)
    touched += sync_panel_connectors(project, find_connector)
    touched += sync_panel_cables(project)
    if not project.assemblies:
        project.add_assembly(Harness("Ensamblaje 1"))
    return list(dict.fromkeys(touched))


def sync_panel_cables(project) -> list[str]:
    """Los cables ya jalados a una plancha siguen a su cable del
    ensamblaje: conductores, tipo, calibre, pantalla y largo. Los extremos
    de conductores que ya no existen se sueltan; los demás se conservan.
    Devuelve los nombres de las planchas que cambiaron."""
    by_name = {a.name: a for a in project.assemblies}
    touched: list[str] = []
    for pl in project.panels:
        for pc in all_items(pl, "cables"):
            h = by_name.get(pc.assembly) if pc.assembly else None
            cab = h.cable_by_id(pc.source_id) if h is not None else None
            if cab is None:
                continue
            new = {"part_number": cab.part_number,
                   "cable_type": cab.type_label(), "gauge": cab.gauge,
                   "conductor_colors": list(cab.conductor_colors),
                   "shield": getattr(cab, "shield", ""),
                   "twist": getattr(cab, "twist", 0),
                   "length_mm": cab.length_mm}
            if all(getattr(pc, k) == v for k, v in new.items()):
                continue
            for k, v in new.items():
                setattr(pc, k, v)
            n = len(pc.conductor_colors)

            def alive(key: str) -> bool:
                head = str(key).split(":")[0]
                return not head.isdigit() or int(head) < n
            pc.ends = {k: v for k, v in pc.ends.items() if alive(k)}
            pc.auto_ends = [k for k in pc.auto_ends if alive(k)]
            pc.end_terminals = {k: v for k, v in pc.end_terminals.items()
                                if alive(k)}
            pc.end_points = {k: v for k, v in pc.end_points.items()
                             if alive(k)}
            if pl.name not in touched:
                touched.append(pl.name)
    return touched


def sync_panel_connectors(project, find_connector: Callable | None = None
                          ) -> list[str]:
    """Conectores de panel del gabinete (puertos que no son prensaestopas):
    su parte trasera se pone en la plancha, en el borde frente a la salida,
    con sus pines listos para cablear. Si el puerto cambia de conector se
    actualiza; si se borra del sistema, sale de la plancha."""
    design = project.system
    touched: list[str] = []
    for b in design.blocks:
        if b.kind != BLOCK_ENCLOSURE or not b.panel_id:
            continue
        panel = next((pl for pl in project.panels if pl.id == b.panel_id),
                     None)
        if panel is None:
            continue
        ports = {p.id: p for p in b.ports if p.kind != PORT_GLAND}
        for d in [d for d in panel.devices if d.port and d.port not in ports]:
            panel.remove_device(d.id)
            touched.append(panel.name)
        for p in ports.values():
            pn = p.part_number or PLACEHOLDER_PN
            part = find_connector("", pn) if find_connector else None
            dev = next((d for d in panel.devices if d.port == p.id), None)
            before = dev.to_dict() if dev is not None else None
            if dev is None:
                if part is not None:
                    dev = device_from_part(part, p.name)
                else:
                    dev = PanelDevice(ref=p.name, part_number=pn,
                                      pins=[str(i + 1) for i in range(4)])
                dev.port = p.id
                dev.description = dev.description or "Conector de panel"
                panel.devices.append(dev)
            elif dev.part_number != pn:
                dev.part_number = pn
                if part is not None:
                    apply_part_to_device(part, dev)
                    dev.library = getattr(part, "library", "")
            dev.ref = p.name
            # va en la pared, a escala, donde el sistema lo puso: se mueve
            # desde el modo Sistema (la plancha queda libre)
            dev.footprint = wall_footprint(dev.footprint, dev.pins)
            place_on_wall(panel, dev, p.side, port_fraction(b, p))
            if dev.to_dict() != before:
                touched.append(panel.name)
    return list(dict.fromkeys(touched))


def cable_connector_pn(port: SystemPort) -> str:
    """Número de parte del conector que lleva el cable en ese puerto ("" en
    un prensaestopas sin conector: conductores sueltos)."""
    if port.kind == PORT_GLAND:
        return (port.mate or "").strip()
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
               if p.name in names or design.port_used(b.id, p.id)]
    for p in b.ports:
        if p.name not in names:
            p.pos = -1.0


def apply_device(design: SystemDesign, b: SystemBlock, part,
                 find_mates: Callable | None = None) -> None:
    """Aplica al bloque un equipo de campo de la librería: medidas reales y
    sus conectores donde los trae. Los que ya tienen cable lo conservan."""
    old = {p.id: p.part_number for p in b.ports}
    apply_enclosure(design, b, part)
    b.w = float(part.width) or b.w
    b.h = float(part.height) or b.h
    for p in b.ports:
        if p.kind == PORT_CONNECTOR and not design.port_used(b.id, p.id) \
                and (not p.mate or old.get(p.id) != p.part_number):
            p.mate = "" if is_placeholder(p.part_number) \
                else suggest_mate(p.part_number, find_mates)


def update_devices(design: SystemDesign,
                   find_mates: Callable | None = None) -> int:
    """Pone al día los equipos del esquema que vienen de la librería.
    Devuelve cuántos cambiaron."""
    n = 0
    for b in design.blocks:
        part = find_device(b.part_number) if b.kind == BLOCK_DEVICE else None
        if part is None:
            continue
        before = b.to_dict()
        apply_device(design, b, part, find_mates)
        n += b.to_dict() != before
    return n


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
        second.side = _OPPOSITE[first.side]
    b.ports = [first, second]
    return second


def _cable_end_port(design: SystemDesign, b: SystemBlock):
    """Puerto con cable de un extremo libre (o el único que tenga)."""
    used = [p for p in b.ports if design.links_at(b.id, p.id)]
    if len(used) > 1:
        return None
    return used[0] if used else (b.ports[0] if b.ports else None)


def _side_towards(cx: float, cy: float, x: float, y: float) -> str:
    dx, dy = x - cx, y - cy
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "bottom" if dy > 0 else "top"


def rename_from_panel(design: SystemDesign, panel) -> Optional[SystemBlock]:
    """La plancha se renombró en Instalación: su caja del Sistema toma el
    nombre (sin repetir la referencia, que ya se muestra aparte)."""
    b = design.block_for_panel(panel.id) if panel is not None else None
    if b is None:
        return None
    name = panel.name.strip()
    if name.startswith(b.ref + " "):
        name = name[len(b.ref) + 1:].strip()
    elif name == b.ref:
        name = ""
    b.name = name
    return b


def connector_place(b: SystemBlock, port: SystemPort, field: str) -> str:
    """Qué conector va en ese lugar: ``part_number`` de una caja = de
    panel; el del cable (``mate``), el de un extremo o los de una unión =
    de cable; el propio de un equipo de campo = cualquiera."""
    from .compat import PLACE_ANY, PLACE_CABLE, PLACE_PANEL
    if field == "mate" or b.kind in (BLOCK_FREE, BLOCK_INLINE):
        return PLACE_CABLE
    if b.kind == BLOCK_ENCLOSURE:
        return PLACE_PANEL
    return PLACE_ANY


def attach_free_end(design: SystemDesign, free: SystemBlock,
                    block: SystemBlock, port: SystemPort):
    """El extremo al aire de un cable se lleva a un puerto (típico: al
    prensaestopas de una caja): el cable termina ahí y el extremo
    desaparece. Si el extremo tenía conector, en un prensaestopas queda
    como el conector del cable adentro de la caja. Devuelve el cable o
    None si no se puede."""
    if free.kind != BLOCK_FREE or block is free or block.kind == BLOCK_FREE:
        return None
    end = _cable_end_port(design, free)
    if end is None:
        return None
    links = design.links_at(free.id, end.id)
    if len(links) != 1:
        return None
    ln = links[0]
    other = ln.b_block if ln.a_block == free.id else ln.a_block
    if other == block.id and port.kind != PORT_GLAND:
        return None                    # el cable volvería a su propio equipo
    conn = (end.mate or end.part_number or "").strip()
    if ln.a_block == free.id:
        ln.a_block, ln.a_port = block.id, port.id
    else:
        ln.b_block, ln.b_port = block.id, port.id
    if port.kind == PORT_GLAND and conn and not is_placeholder(conn) \
            and not port.mate:
        port.mate = conn
    design.blocks = [o for o in design.blocks if o is not free]
    return ln


def join_free_ends(design: SystemDesign, a: SystemBlock, b: SystemBlock,
                   find_mates: Callable | None = None):
    """Dos extremos de cable cuyos conectores se enchufan entre sí (M12
    macho con M12 hembra…): quedan como una sola unión en línea, cada
    cable con su conector, sin cable nuevo entre ellos. Devuelve
    ``(unión, son_pareja)`` o ``(None, False)`` si no se puede."""
    if a is b or a.kind != BLOCK_FREE or b.kind != BLOCK_FREE:
        return None, False
    pa, pb = _cable_end_port(design, a), _cable_end_port(design, b)
    if pa is None or pb is None:
        return None, False
    ca = pa.mate or pa.part_number or PLACEHOLDER_PN
    cb = pb.mate or pb.part_number or PLACEHOLDER_PN
    mates = find_mates(ca) if (find_mates and not is_placeholder(ca)) \
        else []
    ok = (is_placeholder(ca) or is_placeholder(cb) or not mates
          or cb in mates)
    cx = (a.x + a.w / 2 + b.x + b.w / 2) / 2
    cy = (a.y + a.h / 2 + b.y + b.h / 2) / 2

    def far_end(blk, port):
        for ln in design.links_at(blk.id, port.id):
            side = "b" if (ln.a_block, ln.a_port) == (blk.id, port.id) \
                else "a"
            ob, op = design.endpoint(ln, side)
            if ob is not None and op is not None:
                return ob.port_pos(op)
        return blk.x + blk.w / 2, blk.y + blk.h / 2

    sa = _side_towards(cx, cy, *far_end(a, pa))
    # enchufados de frente: el otro siempre en el lado opuesto
    sb = _OPPOSITE[sa]
    # cada puerto: el conector de su cable (mate) y el que tiene enfrente
    pa.name, pa.mate, pa.part_number, pa.side = "A", ca, cb, sa
    pb.name, pb.mate, pb.part_number, pb.side = "B", cb, ca, sb
    for ln in design.links:
        if (ln.a_block, ln.a_port) == (b.id, pb.id):
            ln.a_block = a.id
        if (ln.b_block, ln.b_port) == (b.id, pb.id):
            ln.b_block = a.id
    design.blocks = [o for o in design.blocks if o is not b]
    a.kind = BLOCK_INLINE
    a.ref = design.next_ref(BLOCK_INLINE)
    a.name = ""
    a.w, a.h = 120.0, 60.0
    a.x = round((cx - a.w / 2) / GRID) * GRID
    a.y = round((cy - a.h / 2) / GRID) * GRID
    a.ports = [pa, pb]
    return a, ok


def split_joint(design: SystemDesign, b: SystemBlock,
                name: str = "") -> list:
    """Lo inverso de ``join_free_ends``: la unión en línea se desenchufa y
    cada lado vuelve a ser un extremo de cable al aire, con el conector de
    su cable y sus cables. Devuelve los extremos nuevos (vacío si ``b`` no
    es una unión)."""
    if b.kind != BLOCK_INLINE or not b.ports:
        return []
    cx, cy = b.x + b.w / 2, b.y + b.h / 2
    gap = 90.0                      # cada extremo se aparta hacia su cable
    away = {"left": (-gap, 0.0), "right": (gap, 0.0),
            "top": (0.0, -gap), "bottom": (0.0, gap)}
    snap = lambda v: round(v / GRID) * GRID          # noqa: E731
    ends = []
    for p in list(b.ports):
        w, h = 120.0, 60.0
        dx, dy = away.get(p.side, (0.0, 0.0))
        end = SystemBlock(design.next_ref(BLOCK_FREE), BLOCK_FREE, name=name,
                          x=snap(cx + dx - w / 2), y=snap(cy + dy - h / 2),
                          w=w, h=h)
        # en la unión, ``mate`` es el conector del cable de ese lado y
        # ``part_number`` el que tenía enfrente; en un extremo al aire el
        # conector del cable va en ``part_number``
        p.part_number = p.mate or p.part_number
        p.mate = ""
        p.name = "P1"
        end.ports = [p]             # el mismo puerto: sus cables lo siguen
        design.add_block(end)
        for ln in design.links:
            if (ln.a_block, ln.a_port) == (b.id, p.id):
                ln.a_block = end.id
            if (ln.b_block, ln.b_port) == (b.id, p.id):
                ln.b_block = end.id
        ends.append(end)
    design.blocks = [o for o in design.blocks if o is not b]
    return ends


# giro horario de 90°: lado nuevo y si la posición a lo largo del lado se
# invierte
_CW = {"top": ("right", False), "right": ("bottom", True),
       "bottom": ("left", False), "left": ("top", True)}


def rotate_block(design: SystemDesign, b: SystemBlock) -> None:
    """Gira el bloque 90° en sentido horario sobre su centro: sus puertos
    cambian de lado y, en una caja, los equipos de adentro giran con ella."""
    cx, cy = b.x + b.w / 2, b.y + b.h / 2
    inside = [o for o in design.blocks
              if o is not b and enclosure_of(design, o) is b] \
        if b.kind == BLOCK_ENCLOSURE else []
    new_side = {}
    for p in b.ports:
        side, flip = _CW.get(p.side, ("bottom", False))
        new_side[p.id] = (side, flip)
        if p.pos is not None and p.pos >= 0:
            p.pos = 1.0 - p.pos if flip else p.pos
    # los automáticos de un mismo lado se reparten en su orden: donde la
    # posición se invierte, se invierte el orden (en los mismos lugares)
    groups: dict = {}
    for i, p in enumerate(b.ports):
        if p.pos is None or p.pos < 0:
            groups.setdefault(p.side, []).append(i)
    ports = list(b.ports)
    for side, idx in groups.items():
        if _CW.get(side, ("", False))[1] and len(idx) > 1:
            chosen = [ports[i] for i in idx][::-1]
            for i, p in zip(idx, chosen):
                ports[i] = p
    for p in ports:
        p.side = new_side[p.id][0]
    b.ports = ports
    b.w, b.h = b.h, b.w
    b.x = round((cx - b.w / 2) / GRID) * GRID
    b.y = round((cy - b.h / 2) / GRID) * GRID
    for o in inside:
        ox, oy = o.x + o.w / 2 - cx, o.y + o.h / 2 - cy
        nx, ny = cx - oy, cy + ox
        o.x = round((nx - o.w / 2) / GRID) * GRID
        o.y = round((ny - o.h / 2) / GRID) * GRID


def straighten_inline(b: SystemBlock, keep: SystemPort | None = None) -> bool:
    """Los dos conectores de una unión en línea van enfrentados, en lados
    opuestos. ``keep`` es el que no se mueve (el que se acaba de cambiar).
    Devuelve si corrigió algo."""
    if b.kind != BLOCK_INLINE or len(b.ports) != 2:
        return False
    first = keep if keep in b.ports else b.ports[0]
    other = b.ports[1] if first is b.ports[0] else b.ports[0]
    want = _OPPOSITE.get(first.side)
    if want is None or other.side == want:
        return False
    other.side = want
    other.pos = first.pos = -1.0
    return True


def normalize_free_ends(design: SystemDesign,
                        find_mates: Callable | None = None) -> int:
    """Extremos de cable con dos cables (de proyectos anteriores): se
    vuelven uniones en línea; y las uniones con sus conectores en lados
    que no se enfrentan se enderezan. Devuelve cuántos cambió."""
    n = 0
    for b in design.blocks:
        if b.kind == BLOCK_FREE and len(
                {p.id for p in b.ports if design.links_at(b.id, p.id)}) == 2:
            free_to_joint(design, b, find_mates)
            n += 1
        elif straighten_inline(b):
            n += 1
    return n


def enclosure_of(design: SystemDesign, b: SystemBlock):
    """Caja del esquema dentro de la cual quedó dibujado el equipo ``b``
    (su centro dentro del contorno), o None."""
    if b is None or b.kind != BLOCK_DEVICE:
        return None
    cx, cy = b.x + b.w / 2, b.y + b.h / 2
    for e in reversed(design.blocks):
        if e.kind == BLOCK_ENCLOSURE and e.x <= cx <= e.x + e.w \
                and e.y <= cy <= e.y + e.h:
            return e
    return None


def plug_inside(design: SystemDesign, gland: SystemPort, dev: SystemBlock,
                port: SystemPort, find_mates: Callable | None = None) -> None:
    """El conector de adentro del prensaestopas se enchufa en ``port`` del
    equipo de adentro de la caja. Las piezas se completan entre sí: si el
    cable todavía no tiene conector adentro lleva la pareja del del equipo,
    y si el equipo no tiene el suyo, la pareja del del cable."""
    gland.inner = port_tag(dev.id, port.id)
    if not design.links_at(dev.id, port.id):
        # el conector del equipo mira hacia el prensaestopas
        port.side = gland.side
        port.pos = -1.0
    dev_pn = "" if is_placeholder(port.part_number) else port.part_number
    if not (gland.mate or "").strip():
        gland.mate = (port.mate if port.mate and not is_placeholder(port.mate)
                      else suggest_mate(dev_pn, find_mates)) or dev_pn
    if not dev_pn and gland.mate:
        port.part_number = suggest_mate(gland.mate, find_mates) \
            or PLACEHOLDER_PN
    port.mate = gland.mate


def new_inside_block(design: SystemDesign, enclosure: SystemBlock,
                     ref: str = "", name: str = "",
                     part_number: str = "") -> SystemBlock:
    """Equipo nuevo dibujado dentro de la caja, debajo de los que ya hay."""
    w, h = min(140.0, enclosure.w * 0.6), min(90.0, enclosure.h * 0.4)
    k = len([b for b in design.blocks if enclosure_of(design, b) is enclosure])
    x = enclosure.x + (enclosure.w - w) / 2
    y = enclosure.y + enclosure.h * 0.15 + k * (h + 10)
    y = min(y, enclosure.y + enclosure.h - h - 10)
    if not ref or ref in {b.ref for b in design.blocks}:
        ref = design.next_ref(BLOCK_DEVICE)
    return design.add_block(SystemBlock(
        ref, BLOCK_DEVICE, name=name or ref, part_number=part_number,
        x=round(x / GRID) * GRID, y=round(y / GRID) * GRID, w=w, h=h))


def drop_inside_device(design: SystemDesign | None, tag: str) -> bool:
    """Se borró de la plancha el equipo de adentro de ese puerto: sale
    también del esquema."""
    b, _ = design.port_by_tag(tag) if design is not None else (None, None)
    if b is None:
        return False
    design.remove_block(b.id)
    return True


def adopt_inside_device(design: SystemDesign, enclosure: SystemBlock,
                        gland: SystemPort, ref: str, part_number: str,
                        socket: str) -> tuple:
    """Equipo puesto en la plancha (modo Instalación) donde se enchufó el
    conector de adentro de un prensaestopas: pasa al esquema como equipo
    dentro de la caja, con ese conector, enchufado al prensaestopas.
    Devuelve (bloque, puerto)."""
    blk = next((b for b in design.blocks if b.kind == BLOCK_DEVICE
                and b.ref == ref
                and enclosure_of(design, b) is enclosure), None)
    if blk is None:
        blk = new_inside_block(design, enclosure, ref, ref, part_number)
    port = next((p for p in blk.ports if p.name == socket), None)
    if port is None:
        port = blk.add_port(PORT_CONNECTOR, part_number or PLACEHOLDER_PN,
                            gland.side, name=socket or "")
    gland.inner = port_tag(blk.id, port.id)
    port.mate = gland.mate
    return blk, port


def link_side_in_panel(design: SystemDesign, ln: SystemLink,
                       panel_id: str) -> str:
    """'a' / 'b' si ese extremo del cable entra a la caja de la plancha."""
    for side in ("a", "b"):
        b, _ = design.endpoint(ln, side)
        if b is not None and b.kind == BLOCK_ENCLOSURE \
                and b.panel_id == panel_id:
            return side
    return ""


def _anchor_entry(panel, pc, block, port, side: str) -> bool:
    """El cable sigue entrando por su prensaestopas aunque el gabinete o la
    plancha cambien de tamaño: el tramo de la pared se mueve con él y la
    punta de adentro se queda donde estaba (dentro del gabinete)."""
    if len(pc.points) < 2:
        return False
    inside, outside = entry_points(panel, port,
                                   frac=port_fraction(block, port))
    o_i, e_i = (-1, 0) if side == "a" else (0, -1)
    if math.dist(pc.points[o_i], outside) <= 0.05:
        return False
    inner_end = "A" if side == "a" else "B"
    if len(pc.points) == 2 or inner_end in pc.plugs:
        pts = [inside, outside]
        pc.points = [[round(x, 2), round(y, 2)]
                     for x, y in (pts if side == "a" else pts[::-1])]
        if inner_end in pc.plugs:
            # enchufado adentro: de la pared a la toma, en escuadra
            panel.route_patch(pc)
        return True
    return panel.reroute_inner(pc, tuple(pc.points[e_i]),
                               wall=(tuple(outside), tuple(inside)),
                               out_side="B" if side == "a" else "A")


def gland_of_cable(design: SystemDesign | None, assemblies, panel, pc):
    """Si el cable de la plancha entra por un prensaestopas de esa caja:
    (extremo "A"/"B" de adentro, caja, prensaestopas, lado del sistema,
    ensamblaje). None si no."""
    if design is None or panel is None:
        return None
    h = next((a for a in assemblies if a.name == pc.assembly), None)
    cab = h.cable_by_id(pc.source_id) if h is not None else None
    ln = design.link(cab.origin) if cab is not None and cab.origin else None
    if ln is None:
        return None
    side = link_side_in_panel(design, ln, panel.id)
    if not side:
        return None
    b, port = design.endpoint(ln, side)
    if port is None or port.kind != PORT_GLAND:
        return None
    return ("A" if side == "a" else "B"), b, port, side, h


def _old_face(dev) -> bool:
    """Equipo de adentro de proyectos anteriores: sólo la cara de su
    conector, sin cuerpo."""
    fp = dev.footprint
    return (not dev.face and fp.height == 24.0 and len(fp.sockets) == 1
            and next(iter(fp.sockets.values())) == dev.pins
            and bool(fp.pads) and all(v[1] == 21.0
                                      for v in fp.pads.values()))


def _inside_device(panel, blk: SystemBlock, find_part: Callable | None,
                   enclosure=None, conductors: dict | None = None):
    """Equipo de la plancha que corresponde al bloque ``blk`` dibujado
    dentro de la caja: su cuerpo con un conector por puerto, como en el
    esquema. Si no está, se pone donde está ahí. Un componente de la
    librería enchufado en la plancha conserva su propia huella.
    ``conductors``: los del cable que llega a cada puerto. Devuelve
    (equipo, si cambió); (None, False) si no tiene conectores."""
    ports = [p for p in blk.ports if p.kind == PORT_CONNECTOR]
    if not ports:
        return None, False
    mine = [d for d in panel.devices
            if d.sys_port.startswith(f"port:{blk.id}:")]
    dev = mine[0] if mine else None
    if dev is not None and not dev.face and not _old_face(dev):
        return dev, False
    changed = False
    for d in mine[1:]:
        if _old_face(d):               # antes iba uno por puerto
            panel.remove_device(d.id)
            changed = True
    w, h = float(blk.w), float(blk.h)   # en el Sistema también son mm
    fp = Footprint(width=w, height=h, mount="plate")
    pins: list = []
    face: dict = {}
    for p in ports:
        pn = "" if is_placeholder(p.part_number) else p.part_number
        part = None
        if find_part is not None and pn:
            try:
                part = find_part(p.library, pn)
            except Exception:
                part = None
        n = len(getattr(part, "pins", None) or []) \
            or max(2, (conductors or {}).get(p.id, 0))
        names = [str(q) for q in part.pins] if part is not None \
            and part.pins else [str(i + 1) for i in range(n)]
        if len(ports) > 1:
            names = [f"{p.name}.{q}" for q in names]
        # los contactos, juntos en el frente del conector
        reach = _install.connector_metrics(pn)[0]
        dx, dy = _install.SIDE_VEC.get(p.side, (0.0, 1.0))
        t = port_fraction(blk, p)
        x = w * t if dy else (w + reach if dx > 0 else -reach)
        y = h * t if dx else (h + reach if dy > 0 else -reach)
        for i, q in enumerate(names):
            off = i - (n - 1) / 2
            fp.pads[q] = [round(x + off * abs(dy), 2),
                          round(y + off * abs(dx), 2)]
        fp.sockets[p.name] = names
        pins += names
        face[p.name] = {"pn": pn, "side": p.side}
    tag = port_tag(blk.id, ports[0].id)
    if dev is None:
        ref, k = blk.ref, 2
        used = {d.ref for d in panel.devices}
        while ref in used:
            ref, k = f"{blk.ref}.{k}", k + 1
        dev = PanelDevice(ref=ref)
        if enclosure is not None and enclosure.w and enclosure.h:
            x0, y0, x1, y1 = enclosure_frame(panel)
            cx = x0 + (blk.x + blk.w / 2 - enclosure.x) / enclosure.w \
                * (x1 - x0)
            cy = y0 + (blk.y + blk.h / 2 - enclosure.y) / enclosure.h \
                * (y1 - y0)
        else:
            cx, cy = panel.width / 2, panel.height / 2
        panel.add_device(dev)
    elif not dev.face:
        a, c = dev.size()              # crece alrededor de su centro
        cx, cy = dev.x + a / 2, dev.y + c / 2
        dev.rotation = 0
    else:
        cx = None
    if cx is not None:
        dev.x = round(min(max(cx - w / 2, 5.0),
                          max(5.0, panel.width - w - 5)), 2)
        dev.y = round(min(max(cy - h / 2, 5.0),
                          max(5.0, panel.height - h - 5)), 2)
    new = (tag, blk.name, blk.part_number, pins, face, fp.to_dict())
    if new != (dev.sys_port, dev.description, dev.part_number, dev.pins,
               dev.face, dev.footprint.to_dict()):
        dev.sys_port, dev.description, dev.part_number = new[:3]
        dev.pins, dev.face, dev.footprint = pins, face, fp
        dev.library = ""
        changed = True
    return dev, changed


def sync_crimped(design: SystemDesign | None, assemblies, panel,
                 find_part: Callable | None = None) -> bool:
    """Ancla a su prensaestopas los cables de la plancha que entran por uno
    (aunque cambie el tamaño del gabinete) y pone en su punta de adentro el
    conector que se le crimpa ahí (el ``mate`` del prensaestopas en el
    Sistema), o lo quita si ya no lleva. Si en el Sistema ese conector se
    enchufa en un equipo de adentro de la caja, el equipo está en la plancha
    y el cable enchufado en su toma. Una punta con conector no aterriza
    conductores sueltos: si antes se había puesto ese conector como equipo
    en la plancha, sale. Devuelve si cambió algo."""
    if design is None or panel is None:
        return False
    changed = False
    # los equipos dibujados dentro de la caja están en la plancha aunque
    # todavía no tengan nada enchufado
    arriving: dict = {}                # conductores que llegan a cada puerto
    for pc in panel.cables:
        g = gland_of_cable(design, assemblies, panel, pc)
        if g is not None and g[2].inner:
            arriving[g[2].inner.rpartition(":")[2]] = len(pc.conductor_colors)
    redone = set()
    for b in list(design.blocks):
        e = enclosure_of(design, b)
        if e is not None and e.panel_id == panel.id:
            d, made = _inside_device(panel, b, find_part, e, arriving)
            if made:
                redone.add(d.id)
                changed = True
    for pc in panel.cables:
        h = next((a for a in assemblies if a.name == pc.assembly), None)
        cab = h.cable_by_id(pc.source_id) if h is not None else None
        ln = design.link(cab.origin) if cab is not None and cab.origin \
            else None
        if ln is not None and ln.od_mm != pc.od_mm:
            pc.od_mm = ln.od_mm
            changed = True
        want: dict = {}
        g = gland_of_cable(design, assemblies, panel, pc)
        if g is not None:
            end, b, port, side, h = g
            changed |= _anchor_entry(panel, pc, b, port, side)
            if (port.mate or "").strip():
                want[end] = port.mate.strip()
                tag = port_tag(b.id, port.id)
                refs = {c.ref for c in h.connectors if c.origin == tag}
                gone = [d for d in panel.devices
                        if d.link_ref and d.link_ref in refs]
                for d in gone:
                    panel.remove_device(d.id)
                    changed = True
                tb, tp = design.port_by_tag(port.inner)
                pl = pc.plugs.get(end)
                if tp is not None:
                    dev = next((d for d in panel.devices if
                                d.sys_port.startswith(f"port:{tb.id}:")),
                               None)
                    if dev is None:
                        dev, changed = _inside_device(
                            panel, tb, find_part, b, arriving)[0], True
                    crimp = pc.crimped.get(end) != want[end]
                    if dev is not None and tp.name in dev.sockets() and (
                            dev.id in redone or crimp or pl != {
                                "device": dev.id, "socket": tp.name}):
                        pc.crimped[end] = want[end]
                        panel.plug_cable(pc, end, dev, tp.name)
                        changed = True
                elif pl is not None:
                    d = panel.device(pl.get("device", ""))
                    if d is not None and d.sys_port:
                        panel.unplug_cable(pc, end)
                        changed = True
                if end not in pc.plugs:
                    for k in [k for k in pc.ends if k.endswith(":" + end)]:
                        del pc.ends[k]
                        changed = True
                    pc.auto_ends = [k for k in pc.auto_ends
                                    if not k.endswith(":" + end)]
        if want != pc.crimped:
            pc.crimped = want
            changed = True
    # equipos de adentro que el Sistema ya no tiene, o que salieron de la
    # caja sin nada conectado
    for d in list(panel.devices):
        if not d.sys_port:
            continue
        tb, tp = design.port_by_tag(d.sys_port)
        e = enclosure_of(design, tb)
        busy = any(pl.get("device") == d.id for pc in panel.cables
                   for pl in pc.plugs.values()) or any(
            d.id in (w.a.device, w.b.device) for w in panel.wires)
        if tp is None or (not busy and (e is None
                                        or e.panel_id != panel.id)):
            for pc in panel.cables:
                for e, pl in list(pc.plugs.items()):
                    if pl.get("device") == d.id:
                        panel.unplug_cable(pc, e)
            panel.remove_device(d.id)
            changed = True
    return changed


def inner_from_panel(design: SystemDesign | None, assemblies, panel,
                     pc, find_mates: Callable | None = None) -> bool:
    """En la plancha se enchufó (o desenchufó) la punta de adentro de un
    cable con conector crimpado: el Sistema lo refleja (el prensaestopas
    se enchufa en el equipo de adentro, que se crea si hace falta).
    Devuelve si cambió el Sistema."""
    g = gland_of_cable(design, assemblies, panel, pc)
    if g is None:
        return False
    end, b, port, _, _ = g
    if not (port.mate or "").strip():
        return False
    pl = pc.plugs.get(end)
    if pl is None:
        if port.inner:
            port.inner = ""
            return True
        return False
    dev = panel.device(pl.get("device", ""))
    if dev is None:
        return False
    tb, _ = design.port_by_tag(dev.sys_port)
    tp = next((p for p in tb.ports if p.name == pl.get("socket")), None) \
        if tb is not None else None
    if tp is not None:
        tag = port_tag(tb.id, tp.id)
        if port.inner == tag:
            return False
        port.inner = tag
        tp.mate = port.mate
        if is_placeholder(tp.part_number) or not tp.part_number:
            tp.part_number = suggest_mate(port.mate, find_mates) \
                or PLACEHOLDER_PN
        return True
    blk, tp = adopt_inside_device(design, b, port, dev.ref, dev.part_number,
                                  pl.get("socket", ""))
    if tb is None:
        dev.sys_port = port_tag(blk.id, tp.id)
    return True


def port_fraction(block: SystemBlock, port: SystemPort) -> float:
    """Posición del puerto a lo largo de su lado, de 0 a 1 (desde la
    izquierda arriba y abajo, desde arriba en los costados)."""
    x, y = block.port_pos(port)
    if port.side in ("top", "bottom"):
        return (x - block.x) / block.w if block.w else 0.5
    return (y - block.y) / block.h if block.h else 0.5


def resize_block(design: SystemDesign, b: SystemBlock, w: float,
                 h: float) -> bool:
    """Cambia el tamaño de un bloque corriendo a los demás, para que nada
    quede encima y lo que estaba en línea con una salida lo siga estando."""
    if (b.w, b.h) == (w, h):
        return False
    old = [(b.x, b.x + b.w), (b.y, b.y + b.h)]
    before = [b.port_pos(p) for p in b.ports]
    b.w, b.h = w, h
    after = [b.port_pos(p) for p in b.ports]
    marks = []                         # por eje: (antes, después)
    for axis, sides in ((0, ("top", "bottom")), (1, ("left", "right"))):
        lo, hi = old[axis]
        m = {lo: lo, hi: lo + (w, h)[axis]}
        for p, a, c in zip(b.ports, before, after):
            if p.side in sides:
                m[a[axis]] = c[axis]
        marks.append(sorted(m.items()))

    def shift(axis: int, v: float) -> float:
        m = marks[axis]
        if v <= m[0][0]:
            return 0.0
        for (a0, c0), (a1, c1) in zip(m, m[1:]):
            if v <= a1:
                return c0 + (c1 - c0) * (v - a0) / (a1 - a0) - v
        return m[-1][1] - m[-1][0]

    for o in design.blocks:
        if o is b:
            continue
        o.x += round(shift(0, o.x + o.w / 2), 1)
        o.y += round(shift(1, o.y + o.h / 2), 1)
    return True


def real_size(project, b: SystemBlock):
    """(ancho, alto) en mm de la caja: de su plancha o de su tipo."""
    if b.kind != BLOCK_ENCLOSURE:
        return None
    pl = next((p for p in getattr(project, "panels", [])
               if b.panel_id and p.id == b.panel_id), None)
    key = b.part_number or ""
    if pl is not None and (pl.enclosure or "") != key \
            and _install.enclosure_outer(key):
        pl = None                      # se le acaba de elegir otro tipo
    return _install.enclosure_outer(key, pl)


def fit_enclosures(project) -> bool:
    """Las cajas del esquema, a su tamaño real. Devuelve si cambió algo."""
    changed = False
    for b in project.system.blocks:
        size = real_size(project, b)
        if size:
            changed |= resize_block(project.system, b, *size)
    return changed


def adopt_panels(project, size_fn=None) -> list:
    """Da un bloque de gabinete en el sistema a cada plancha que no lo
    tenga (gabinetes creados desde Instalación o proyectos viejos), a la
    derecha de lo que ya hay. Devuelve los bloques creados."""
    design = project.system
    linked = {b.panel_id for b in design.blocks
              if b.kind == BLOCK_ENCLOSURE and b.panel_id}
    made = []
    for pl in project.panels:
        if pl.id in linked:
            continue
        size = size_fn(pl.enclosure) if size_fn and pl.enclosure else None
        w, h = size or (180.0, 120.0)
        if design.blocks:
            x = max(b.x + b.w for b in design.blocks) + 220
            y = min(b.y for b in design.blocks)
        else:
            x = y = 0.0
        b = SystemBlock(design.next_ref(BLOCK_ENCLOSURE), BLOCK_ENCLOSURE,
                        name=pl.name, part_number=pl.enclosure or "",
                        x=round(x / 10) * 10, y=round(y / 10) * 10,
                        w=w, h=h, panel_id=pl.id)
        design.add_block(b)
        made.append(b)
    return made


def panel_exits(design: SystemDesign | None, panel_id: str) -> list[dict]:
    """Salidas de cable (prensaestopas y conectores de panel) del gabinete
    del esquema que tiene esa plancha, con su lado y posición (0…1)."""
    if design is None or not panel_id:
        return []
    out = []
    for b in design.blocks:
        if b.kind != BLOCK_ENCLOSURE or b.panel_id != panel_id:
            continue
        for p in b.ports:
            out.append({"name": p.name, "kind": p.kind, "port": p.id,
                        "part_number": p.part_number, "mate": p.mate,
                        "side": p.side, "frac": port_fraction(b, p),
                        "used": bool(design.links_at(b.id, p.id)),
                        "od": max([cable_od(ln) for ln in
                                   design.links_at(b.id, p.id)] or [0.0])})
    return out




def entry_points(panel, port: SystemPort, index: int = 0,
                 count: int = 1, frac: float | None = None
                 ) -> list[list[float]]:
    """Chaqueta de un cable que entra al gabinete por su prensaestopas:
    [punto interior, punto afuera de la pared]. Con ``frac`` entra justo
    por su salida (posición a lo largo de la pared)."""
    t = frac if frac is not None else (index + 1) / (count + 1)
    (bx, by), (vx, vy) = wall_point(panel, port.side, t)
    # adentro solo lo que asoma la chaqueta pasada la tuerca del
    # prensaestopas; desde ahí los conductores van sueltos a sus bornes
    return [[bx - vx * ENTRY_JACKET_MM, by - vy * ENTRY_JACKET_MM],
            [bx + vx * 40.0, by + vy * 40.0]]
