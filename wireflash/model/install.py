"""Modo Instalación: tablero / caja NEMA con equipos, rieles y cableado.

Es el equivalente "físico" del diagrama (como el PCB frente al esquema en
KiCad). Todas las medidas van en **milímetros** reales sobre la plancha:

- ``Panel``: una plancha de montaje (caja NEMA, gabinete, tablero) con su
  tamaño, color, imagen de fondo opcional, rieles, equipos, hilos, cables y
  la lista ordenada de **pasos** de cableado.
- ``Footprint``: huella física de un componente de librería (ancho, alto,
  imagen frontal opcional y posición de cada borne). Sin datos propios se
  genera una huella genérica (bornes repartidos arriba y abajo).
- ``PanelDevice``: equipo colocado (instancia de un ``Part`` de librería),
  con su huella copiada para que el archivo sea autocontenido.
- ``PanelWire``: hilo de borne a borne con ruta (puntos intermedios), color,
  calibre, terminal y paso al que pertenece. La longitud se calcula sobre la
  ruta (+ holgura) salvo que se fije a mano.
- ``PanelCable``: cable multiconductor **jalado** desde un ensamblaje del
  proyecto. Su chaqueta tiene ruta propia y cada conductor puede aterrizar
  en un borne de cada extremo (abanico).

Los pasos se pueden proponer automáticamente agrupando por conexiones
(``auto_steps``): los hilos que comparten bornes forman un mismo paso y cada
cable jalado es un paso propio, como en un manual de fabricación.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Optional

from .harness import color_hex, known_fields, new_id, twist_groups
from .terminals import PadSpec
from . import configs as _configs
from . import revisions as _revisions
from .library import all_enclosures, find_enclosure, strip_length

# holgura por defecto (mm) que se suma a la longitud medida de cada hilo
DEFAULT_SLACK_MM = 30.0
# redondeo de longitudes de corte (mm): 10 = al centímetro
LENGTH_ROUND_MM = 10.0

RAIL_KINDS = ("din", "duct")          # riel DIN 35 mm / canaleta

# Tamaños de gabinete (genéricos, aproximados): nombre de la caja y medidas
# de su plancha de montaje en mm (ancho x alto, vertical). Son valores de
# referencia típicos del mercado; se pueden ajustar después a mano.
PANEL_PRESETS = [
    # (clave, etiqueta, ancho_mm, alto_mm)
    ("nema-8x6", "NEMA 8×6 in", 121.0, 171.0),
    ("nema-10x8", "NEMA 10×8 in", 171.0, 222.0),
    ("nema-12x10", "NEMA 12×10 in", 222.0, 273.0),
    ("nema-14x12", "NEMA 14×12 in", 273.0, 324.0),
    ("nema-16x14", "NEMA 16×14 in", 279.0, 330.0),
    ("nema-20x16", "NEMA 20×16 in", 330.0, 432.0),
    ("nema-24x20", "NEMA 24×20 in", 432.0, 533.0),
    ("nema-30x24", "NEMA 30×24 in", 533.0, 686.0),
    ("nema-36x30", "NEMA 36×30 in", 686.0, 838.0),
    ("nema-48x36", "NEMA 48×36 in", 838.0, 1143.0),
    ("nema-60x36", "NEMA 60×36 in", 838.0, 1448.0),
    ("nema-72x36", "NEMA 72×36 in", 838.0, 1753.0),
    # cajas de paso / derivación (plástico o metal, IP65-67)
    ("jb-160x160", "Junction box 160×160 mm", 130.0, 130.0),
    ("jb-250x200", "Junction box 250×200 mm", 160.0, 210.0),
    ("jb-300x250", "Junction box 300×250 mm", 210.0, 260.0),
    # gabinetes métricos (IEC / IP66)
    ("iec-300x200", "300×200 mm", 160.0, 250.0),
    ("iec-400x300", "400×300 mm", 250.0, 350.0),
    ("iec-500x400", "500×400 mm", 350.0, 450.0),
    ("iec-600x400", "600×400 mm", 350.0, 550.0),
    ("iec-600x600", "600×600 mm", 550.0, 550.0),
    ("iec-800x600", "800×600 mm", 550.0, 750.0),
    ("iec-1000x800", "1000×800 mm", 750.0, 950.0),
    ("iec-1200x800", "1200×800 mm", 750.0, 1150.0),
]


def _enclosure_tuple(e) -> tuple:
    return (e.part_number, e.label(), e.plate_w or e.width,
            e.plate_h or e.height)


def panel_preset(key: str):
    """(clave, etiqueta, ancho, alto de la plancha) del gabinete: primero
    el de las librerías cargadas, si no el de la lista de fábrica."""
    if not key:
        return None
    e = find_enclosure(key)
    if e is not None:
        return _enclosure_tuple(e)
    return next((p for p in PANEL_PRESETS if p[0] == key), None)


# hueco entre la plancha y la pared cuando el gabinete no da su medida
WALL_GAP_MM = 40.0


def enclosure_frame(panel) -> tuple[float, float, float, float]:
    """Interior del gabinete en coordenadas de la plancha (mm): la plancha
    va centrada y la pared queda a la distancia real según la medida
    exterior del gabinete de la librería. (x0, y0, x1, y1)."""
    W = H = 0.0
    key = getattr(panel, "enclosure", "") or ""
    if key:
        e = find_enclosure(key)
        if e is not None:
            W, H = float(e.width or 0), float(e.height or 0)
    mx = (W - panel.width) / 2 if W > panel.width + 1 else WALL_GAP_MM
    my = (H - panel.height) / 2 if H > panel.height + 1 else WALL_GAP_MM
    return (-mx, -my, panel.width + mx, panel.height + my)


def enclosure_outer(key: str, panel=None):
    """(ancho, alto) en mm de un gabinete: el de su plancha, si la tiene, o
    el de su tipo. None si no se conocen."""
    if panel is None:
        e = find_enclosure(key) if key else None
        if e is not None and e.width and e.height:
            return float(e.width), float(e.height)
        pre = panel_preset(key) if key else None
        if not pre:
            return None
        panel = Panel(key)
        panel.enclosure, panel.width, panel.height = key, pre[2], pre[3]
    x0, y0, x1, y1 = enclosure_frame(panel)
    return round(x1 - x0, 1), round(y1 - y0, 1)


def wall_point(panel, side: str, frac: float):
    """Punto de la pared del gabinete en ese lado, a ``frac`` (0…1) de su
    largo, y la dirección hacia afuera."""
    x0, y0, x1, y1 = enclosure_frame(panel)
    t = max(0.0, min(1.0, frac))
    if side == "top":
        return (x0 + (x1 - x0) * t, y0), (0.0, -1.0)
    if side == "left":
        return (x0, y0 + (y1 - y0) * t), (-1.0, 0.0)
    if side == "right":
        return (x1, y0 + (y1 - y0) * t), (1.0, 0.0)
    return (x0 + (x1 - x0) * t, y1), (0.0, 1.0)


WALL_ROTATION = {"bottom": 0, "left": 90, "top": 180, "right": 270}

ENTRY_JACKET_MM = 30.0     # chaqueta que asoma adentro del gabinete


BRAID_MM = 5.2          # malla que asoma del corte de la chaqueta
FOIL_MM = 1.4           # lámina que asoma después de la malla (o 3 mm sola)


def shield_cut_mm(kind: str) -> float:
    """Largo de pantalla que asoma en el corte de la chaqueta."""
    braid = "braid" in (kind or "")
    foil = "foil" in (kind or "")
    return (BRAID_MM if braid else 0.0) + (
        (FOIL_MM if braid else 3.0) if foil else 0.0)


def _sockets(v) -> dict:
    out: dict = {}
    if isinstance(v, dict):
        for k, pins in v.items():
            if isinstance(pins, (list, tuple)) and pins:
                out[str(k)] = [str(p) for p in pins]
    return out


def wall_footprint(fp: "Footprint", pins: list) -> "Footprint":
    """Huella de un conector de pared: la de la librería si la tiene (dibujada
    montado en la pared de abajo: brida abajo, bornes de atrás arriba); si
    no, una genérica a escala según los pines."""
    if not fp.is_empty() and fp.pads:
        fp.mount = "wall"
        return fp
    n = max(1, len(pins))
    w = max(24.0, 6.0 * n + 10.0)
    h = 30.0
    pads = {str(p): [round(5.0 + (w - 10.0) * (i + 0.5) / n, 1), 6.0]
            for i, p in enumerate(pins)}
    return Footprint(width=w, height=h, pads=pads, mount="wall",
                     sockets={k: list(v) for k, v in fp.sockets.items()})


def place_on_wall(panel, dev: "PanelDevice", side: str,
                  frac: float) -> None:
    """Pone el conector de panel en la pared: brida contra la pared y su
    parte de atrás hacia adentro (fuera de la plancha si el hueco alcanza)."""
    (bx, by), _ = wall_point(panel, side, frac)
    dev.rotation = WALL_ROTATION.get(side, 0)
    w, h = dev.size()
    if side == "top":
        dev.x, dev.y = bx - w / 2, by
    elif side == "left":
        dev.x, dev.y = bx, by - h / 2
    elif side == "right":
        dev.x, dev.y = bx - w, by - h / 2
    else:
        dev.x, dev.y = bx - w / 2, by - h
    dev.x, dev.y = round(dev.x, 1), round(dev.y, 1)


def _num(v) -> float:
    try:
        return max(0.0, float(v or 0))
    except (TypeError, ValueError):
        return 0.0


def panel_presets() -> list:
    """Todos los gabinetes para elegir: los de las librerías (por
    categoría) y los de fábrica que no estén ya en ellas."""
    libs = sorted(all_enclosures(), key=lambda e: (e.library != "Gabinetes",
                                                   e.library, e.category))
    out = [_enclosure_tuple(e) for e in libs]
    seen = {t[0] for t in out}
    out += [p for p in PANEL_PRESETS if p[0] not in seen]
    return out
RAIL_WIDTH = {"din": 35.0, "duct": 40.0}


def _round_up(v: float, step: float = LENGTH_ROUND_MM) -> float:
    if v <= 0:
        return 0.0
    return math.ceil(v / step - 1e-9) * step


# ===================================================================
#  Huella física (vive en la librería, se copia a cada instancia)
# ===================================================================
@dataclass
class Footprint:
    """Geometría física de un componente: caja de ``width`` x ``height`` mm,
    imagen frontal opcional (ruta relativa a la librería) y posición de cada
    borne relativa a la esquina superior izquierda (mm)."""

    width: float = 0.0
    height: float = 0.0
    image: str = ""
    pads: dict = field(default_factory=dict)     # número de pin -> [x, y] mm
    # grupos de bornes unidos internamente (p.ej. entrada/salida de una
    # bornera): los hilos que llegan a ellos cuentan como conectados
    bridges: list = field(default_factory=list)  # [["1", "2"], …]
    # qué admite cada borne (tipo, AWG, perno, entradas): uno por defecto y
    # excepciones por pin (ver model/terminals.PadSpec)
    spec: dict = field(default_factory=dict)
    pad_specs: dict = field(default_factory=dict)  # pin -> dict
    # montaje: "din" (riel DIN), "plate" (atornillado a la plancha),
    # "wall" (pared del gabinete: prensaestopas, pasamuros) o "" (sin dato)
    mount: str = ""
    # eje del riel DIN medido desde el borde de arriba de la huella (mm): no
    # todos van centrados (p. ej. fuentes de 24 V). 0 = al medio
    rail_offset: float = 0.0
    # tomas donde se enchufa un latiguillo (RJ45…): nombre -> pines en
    # orden, p. ej. {"P1": ["P1.1", …, "P1.8"]}; el conductor i va al pin i
    sockets: dict = field(default_factory=dict)

    def socket_of(self, pin) -> str:
        for name, pins in self.sockets.items():
            if str(pin) in pins:
                return name
        return ""

    def rail_y(self, height: float | None = None) -> float:
        h = self.height if height is None else height
        if 0 < self.rail_offset < h:
            return self.rail_offset
        return h / 2

    def is_empty(self) -> bool:
        return self.width <= 0 or self.height <= 0

    def din_mountable(self) -> bool:
        """¿Se encaja en un riel DIN? Sin dato, solo los componentes con
        huella física propia (los conectores de arnés no)."""
        if self.mount:
            return self.mount == "din"
        return bool(self.spec or self.pad_specs or self.pads)

    def pad_spec(self, pin) -> PadSpec:
        base = PadSpec.from_dict(self.spec)
        ov = self.pad_specs.get(str(pin))
        return base.merged(PadSpec.from_dict(ov) if ov else None)

    def to_dict(self) -> dict:
        d: dict = {"width": self.width, "height": self.height}
        if self.image:
            d["image"] = self.image
        if self.mount:
            d["mount"] = self.mount
        if self.rail_offset > 0:
            d["rail_offset"] = float(self.rail_offset)
        if self.sockets:
            d["sockets"] = {str(k): [str(p) for p in v]
                            for k, v in self.sockets.items()}
        if self.pads:
            d["pads"] = {str(k): [float(v[0]), float(v[1])]
                         for k, v in self.pads.items()}
        if self.bridges:
            d["bridges"] = [[str(p) for p in g] for g in self.bridges]
        sp = PadSpec.from_dict(self.spec).to_dict()
        if sp:
            d["spec"] = sp
        ps = {str(k): PadSpec.from_dict(v).to_dict()
              for k, v in self.pad_specs.items()}
        ps = {k: v for k, v in ps.items() if v}
        if ps:
            d["pad_specs"] = ps
        return d

    @classmethod
    def from_dict(cls, d: dict | None) -> "Footprint":
        d = d or {}
        pads = {}
        for k, v in (d.get("pads") or {}).items():
            try:
                pads[str(k)] = [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                continue
        bridges = [[str(p) for p in g] for g in (d.get("bridges") or [])
                   if isinstance(g, (list, tuple)) and len(g) >= 2]
        spec = d.get("spec") if isinstance(d.get("spec"), dict) else {}
        pss = d.get("pad_specs") if isinstance(d.get("pad_specs"), dict) else {}
        return cls(width=float(d.get("width", 0) or 0),
                   height=float(d.get("height", 0) or 0),
                   image=str(d.get("image", "") or ""), pads=pads,
                   bridges=bridges, spec=dict(spec),
                   pad_specs={str(k): dict(v) for k, v in pss.items()
                              if isinstance(v, dict)},
                   mount=str(d.get("mount", "") or ""),
                   rail_offset=_num(d.get("rail_offset")),
                   sockets=_sockets(d.get("sockets")))

    # ----- huella genérica ------------------------------------------
    @staticmethod
    def generic_size(pin_count: int) -> tuple[float, float]:
        """Tamaño genérico tipo equipo de riel DIN: 18 mm por cada 2 bornes
        (uno arriba y otro abajo), 90 mm de alto."""
        per_row = max(1, math.ceil(max(pin_count, 1) / 2))
        return max(18.0, per_row * 9.0 + 9.0), 90.0

    def resolved(self, pins: list[str]) -> "Footprint":
        """Huella completa para los pines dados: rellena tamaño y bornes que
        falten con la distribución genérica (mitad arriba, mitad abajo)."""
        w, h = self.width, self.height
        if w <= 0 or h <= 0:
            w, h = self.generic_size(len(pins))
        pads = {str(k): list(v) for k, v in self.pads.items()}
        missing = [p for p in pins if str(p) not in pads]
        if missing:
            top = missing[: math.ceil(len(missing) / 2)]
            bottom = missing[len(top):]
            for row, y in ((top, 6.0), (bottom, h - 6.0)):
                n = len(row)
                for i, pin in enumerate(row):
                    pads[str(pin)] = [w * (i + 1) / (n + 1), y]
        return Footprint(width=w, height=h, image=self.image, pads=pads,
                         bridges=[list(g) for g in self.bridges],
                         spec=dict(self.spec),
                         pad_specs={k: dict(v) for k, v in self.pad_specs.items()},
                         mount=self.mount, rail_offset=self.rail_offset,
                         sockets={k: list(v) for k, v in
                                  self.sockets.items()})


# ===================================================================
#  Elementos de la plancha
# ===================================================================
@dataclass
class Rail:
    """Riel DIN o canaleta: barra horizontal o vertical sobre la plancha."""

    kind: str = "din"
    x: float = 0.0
    y: float = 0.0
    length: float = 300.0
    vertical: bool = False
    # cota de montaje: distancia del borde de referencia de la plancha al
    # EJE del riel ("top"/"bottom"; en rieles verticales = izquierda/derecha)
    dim_ref: str = "top"
    show_dim: bool = True
    id: str = field(default_factory=new_id)

    @property
    def thickness(self) -> float:
        return RAIL_WIDTH.get(self.kind, 35.0)

    def axis(self) -> float:
        """Coordenada del eje: Y del centro (horizontal) o X (vertical)."""
        t = self.thickness / 2
        return self.x + t if self.vertical else self.y + t

    def height(self, panel: "Panel") -> float:
        """Altura de montaje: del borde de referencia al eje del riel."""
        edge = panel.width if self.vertical else panel.height
        return edge - self.axis() if self.dim_ref == "bottom" else self.axis()

    def set_height(self, value: float, panel: "Panel") -> tuple[float, float]:
        """Ubica el eje a ``value`` mm del borde de referencia. Devuelve el
        desplazamiento (dx, dy) aplicado."""
        edge = panel.width if self.vertical else panel.height
        axis = edge - value if self.dim_ref == "bottom" else value
        delta = axis - self.axis()
        if self.vertical:
            self.x += delta
            return delta, 0.0
        self.y += delta
        return 0.0, delta

    def mounted(self, devices) -> list:
        """Equipos montados en el riel: centrados en su eje (±1,5 mm) y
        dentro de su largo."""
        out = []
        a = self.axis()
        for d in devices:
            w, h = d.size()
            # el eje del clip, que no siempre es el medio del equipo
            lx, ly = d.rail_local()
            if self.vertical:
                c, along = d.x + lx, d.y + h / 2
                inside = self.y <= along <= self.y + self.length
            else:
                c, along = d.y + ly, d.x + w / 2
                inside = self.x <= along <= self.x + self.length
            if abs(c - a) <= 1.5 and inside:
                out.append(d)
        return out

    def rect(self) -> tuple[float, float, float, float]:
        t = self.thickness
        if self.vertical:
            return self.x, self.y, t, self.length
        return self.x, self.y, self.length, t

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Rail":
        return cls(**known_fields(cls, d))


def connector_metrics(dev_pn: str, cab_pn: str = "") -> tuple[float, float]:
    """(cuánto sobresale de un equipo su conector, cuánto más se extiende el
    del cable una vez enchufado), en mm. Lo sabe el dibujo de los
    conectores, que pone aquí su función; ésta es la aproximación."""
    return 20.0, 25.0


SIDE_VEC = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "top": (0.0, -1.0),
            "bottom": (0.0, 1.0)}


@dataclass
class PanelDevice:
    """Equipo colocado en la plancha (instancia de un componente de librería).

    ``x``/``y`` es la esquina superior izquierda en mm; ``rotation`` en
    múltiplos de 90°. ``link_ref`` opcional enlaza el equipo con un conector
    del diagrama (mismo ref) para aterrizar solos los cables jalados."""

    ref: str
    part_number: str = ""
    library: str = ""
    description: str = ""
    color: str = "#cfd8dc"
    x: float = 0.0
    y: float = 0.0
    rotation: int = 0
    pins: list[str] = field(default_factory=list)
    footprint: Footprint = field(default_factory=Footprint)
    link_ref: str = ""
    # puerto del gabinete en el modo Sistema (conector de panel): su parte
    # trasera vive en la plancha y se cablea aquí
    port: str = ""
    # equipo de adentro de la caja en el modo Sistema (``port_tag`` del
    # puerto donde se enchufa el conector de adentro de un prensaestopas)
    sys_port: str = ""
    # equipo de campo dibujado con su cuerpo: conectores que salen de él,
    # nombre de la toma -> {"pn": número de parte, "side": lado}
    face: dict = field(default_factory=dict)
    id: str = field(default_factory=new_id)

    def face_out(self, name: str) -> tuple[float, float]:
        """Hacia dónde mira ese conector del equipo de campo, ya rotado."""
        dx, dy = SIDE_VEC.get((self.face.get(name) or {}).get("side", ""),
                              (0.0, 1.0))
        for _ in range(self.rotation % 360 // 90):
            dx, dy = -dy, dx
        return dx + 0.0, dy + 0.0

    def size(self) -> tuple[float, float]:
        fp = self.footprint.resolved(self.pins)
        if self.rotation % 180:
            return fp.height, fp.width
        return fp.width, fp.height

    def pad_local(self, pin: str) -> Optional[tuple[float, float]]:
        """Posición del borne relativa a la esquina del equipo YA rotado."""
        fp = self.footprint.resolved(self.pins)
        pos = fp.pads.get(str(pin))
        if pos is None:
            return None
        x, y = pos
        w, h = fp.width, fp.height
        r = self.rotation % 360
        if r == 90:
            return h - y, x
        if r == 180:
            return w - x, h - y
        if r == 270:
            return y, w - x
        return x, y

    def rail_local(self) -> tuple[float, float]:
        """Punto del clip del riel (centro a lo ancho, a la altura del eje
        del riel) relativo a la esquina del equipo ya rotado."""
        fp = self.footprint.resolved(self.pins)
        x, y = fp.width / 2, fp.rail_y()
        w, h = fp.width, fp.height
        r = self.rotation % 360
        if r == 90:
            return h - y, x
        if r == 180:
            return w - x, h - y
        if r == 270:
            return y, w - x
        return x, y

    def pad_pos(self, pin: str) -> Optional[tuple[float, float]]:
        loc = self.pad_local(pin)
        if loc is None:
            return None
        return self.x + loc[0], self.y + loc[1]

    def sockets(self) -> dict:
        return self.footprint.sockets

    def socket_local(self, name: str) -> Optional[tuple[float, float]]:
        """Centro de la toma (promedio de sus pines), ya rotado."""
        pts = [self.pad_local(p) for p in self.footprint.sockets.get(name, [])]
        pts = [q for q in pts if q is not None]
        if not pts:
            return None
        return (sum(q[0] for q in pts) / len(pts),
                sum(q[1] for q in pts) / len(pts))

    def socket_pos(self, name: str) -> Optional[tuple[float, float]]:
        loc = self.socket_local(name)
        if loc is None:
            return None
        return self.x + loc[0], self.y + loc[1]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["footprint"] = self.footprint.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "PanelDevice":
        d = known_fields(cls, d)
        d["footprint"] = Footprint.from_dict(d.get("footprint"))
        d["pins"] = [str(p) for p in d.get("pins", [])]
        return cls(**d)


@dataclass
class PadRef:
    """Extremo de un hilo: borne ``pin`` del equipo ``device``."""

    device: str
    pin: str

    def key(self) -> tuple[str, str]:
        return (self.device, str(self.pin))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> Optional["PadRef"]:
        if not d or not d.get("device"):
            return None
        return cls(device=str(d["device"]), pin=str(d.get("pin", "")))


@dataclass
class PanelWire:
    """Hilo de borne a borne. ``points`` son los quiebres intermedios (mm);
    ``length_mm`` > 0 fija la longitud a mano, si no se calcula de la ruta."""

    a: PadRef
    b: PadRef
    color: str = "BK"
    gauge: str = "14"
    # terminal crimpado en cada extremo (PN de librería o texto libre)
    terminal_a: str = ""
    terminal_b: str = ""
    signal: str = ""
    points: list = field(default_factory=list)   # [[x, y], …]
    length_mm: float = 0.0
    step: str = ""              # id del paso
    id: str = field(default_factory=new_id)

    def terminal_at(self, side: str) -> str:
        return (self.terminal_a if side == "A" else self.terminal_b).strip()

    @property
    def terminal(self) -> str:
        """Texto para tablas: un solo PN si ambos extremos coinciden."""
        a, b = self.terminal_a.strip(), self.terminal_b.strip()
        if a == b:
            return a
        return f"{a or '—'} / {b or '—'}"

    def set_terminals(self, pn: str) -> None:
        self.terminal_a = self.terminal_b = pn

    def to_dict(self) -> dict:
        return {
            "a": self.a.to_dict(), "b": self.b.to_dict(),
            "color": self.color, "gauge": self.gauge,
            "terminal_a": self.terminal_a, "terminal_b": self.terminal_b,
            "signal": self.signal,
            "points": [[float(x), float(y)] for x, y in self.points],
            "length_mm": self.length_mm, "step": self.step, "id": self.id,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Optional["PanelWire"]:
        a, b = PadRef.from_dict(d.get("a")), PadRef.from_dict(d.get("b"))
        if a is None or b is None:
            return None
        old = d.get("terminal", "")        # formato anterior: uno para ambos
        return cls(a=a, b=b, color=d.get("color", "BK"),
                   gauge=str(d.get("gauge", "14")),
                   terminal_a=d.get("terminal_a", old) or "",
                   terminal_b=d.get("terminal_b", old) or "",
                   signal=d.get("signal", ""),
                   points=[[float(p[0]), float(p[1])]
                           for p in d.get("points", []) if len(p) >= 2],
                   length_mm=float(d.get("length_mm", 0) or 0),
                   step=d.get("step", ""), id=d.get("id") or new_id())


@dataclass
class PanelCable:
    """Cable multiconductor jalado desde un ensamblaje del proyecto.

    ``points`` es la ruta de la chaqueta (al menos dos puntos: extremo A y
    extremo B). ``ends`` asigna cada extremo de conductor a un borne:
    clave ``"<idx>:A"`` / ``"<idx>:B"`` -> PadRef. Los conductores sin borne
    quedan libres en el extremo de la chaqueta."""

    ref: str
    assembly: str = ""          # nombre del ensamblaje de origen
    source_id: str = ""         # Cable.id en ese ensamblaje
    part_number: str = ""
    cable_type: str = ""
    gauge: str = "22"
    conductor_colors: list[str] = field(default_factory=list)
    shield: str = ""            # pantalla: "", "foil", "braid", "foil+braid"
    twist: int = 0              # conductores por grupo trenzado
    length_mm: float = 0.0      # longitud del diagrama (0 = medir la ruta)
    od_mm: float = 0.0          # diámetro exterior (0 = se calcula)
    points: list = field(default_factory=list)
    ends: dict = field(default_factory=dict)
    # extremos aterrizados por el diagrama (los demás son manuales)
    auto_ends: list = field(default_factory=list)
    # terminal de los conductores aterrizados en la plancha: uno por defecto
    # y excepciones por extremo ("<idx>:A|B" -> PN)
    terminal: str = ""
    end_terminals: dict = field(default_factory=dict)
    # quiebres de cada conductor entre la chaqueta y su borne
    # ("<idx>:A|B" -> [[x, y], …]); sin clave = enrutado automático
    end_points: dict = field(default_factory=dict)
    # latiguillo: extremo enchufado en una toma ("A"|"B" ->
    # {"device": id, "socket": nombre}); sus conductores van pin a pin
    plugs: dict = field(default_factory=dict)
    # conector crimpado en un extremo ("A"|"B" -> número de parte): el que
    # se le pone al cable adentro del prensaestopas; sus conductores van
    # dentro del conector y no se abren en la plancha
    crimped: dict = field(default_factory=dict)
    step: str = ""
    id: str = field(default_factory=new_id)

    def plugged(self, side: str) -> bool:
        return side in self.plugs or side in self.crimped

    def end(self, idx: int, side: str) -> Optional[PadRef]:
        return self.ends.get(f"{idx}:{side}")

    def terminal_at(self, idx: int, side: str) -> str:
        return (self.end_terminals.get(f"{idx}:{side}")
                or self.terminal or "").strip()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["points"] = [[float(x), float(y)] for x, y in self.points]
        d["ends"] = {k: v.to_dict() for k, v in self.ends.items()}
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "PanelCable":
        d = known_fields(cls, d)
        ends = {}
        for k, v in (d.get("ends") or {}).items():
            pr = PadRef.from_dict(v)
            if pr is not None:
                ends[str(k)] = pr
        d["ends"] = ends
        d["points"] = [[float(p[0]), float(p[1])]
                       for p in d.get("points", []) if len(p) >= 2]
        d["end_points"] = {
            str(k): [[float(p[0]), float(p[1])] for p in (v or [])
                     if len(p) >= 2]
            for k, v in (d.get("end_points") or {}).items()}
        return cls(**d)


@dataclass
class PanelJumper:
    """Puente enchufable (peine) entre bornes vecinos de la misma fila: une
    eléctricamente todos los ``pads`` sin hilo ni longitud de corte."""

    pads: list = field(default_factory=list)      # [PadRef, …] (2 o más)
    part_number: str = ""
    step: str = ""
    id: str = field(default_factory=new_id)

    @property
    def poles(self) -> int:
        return len(self.pads)

    def label(self) -> str:
        return self.part_number or f"JMP-{self.poles}P"

    def to_dict(self) -> dict:
        return {"pads": [p.to_dict() for p in self.pads],
                "part_number": self.part_number, "step": self.step,
                "id": self.id}

    @classmethod
    def from_dict(cls, d: dict) -> Optional["PanelJumper"]:
        pads = [p for p in (PadRef.from_dict(x) for x in d.get("pads", []))
                if p is not None]
        if len(pads) < 2:
            return None
        return cls(pads=pads, part_number=d.get("part_number", ""),
                   step=d.get("step", ""), id=d.get("id") or new_id())


@dataclass
class Step:
    """Paso de cableado del manual: título + nota libre."""

    title: str = ""
    note: str = ""
    id: str = field(default_factory=new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Step":
        return cls(**known_fields(cls, d))


# ===================================================================
#  Plancha
# ===================================================================
class Panel:
    def __init__(self, name: str = "Panel") -> None:
        self.id = new_id()          # enlace desde el modo Sistema
        self.name = name
        self.width = 400.0           # mm
        self.height = 500.0          # mm
        self.color = "#b5651d"       # plancha naranja/galvanizada
        self.enclosure = ""          # clave de PANEL_PRESETS ("" = a medida)
        self.image = ""              # imagen de fondo opcional (ruta)
        self.slack_mm = DEFAULT_SLACK_MM
        self.rails: list[Rail] = []
        self.devices: list[PanelDevice] = []
        self.wires: list[PanelWire] = []
        self.cables: list[PanelCable] = []
        self.jumpers: list[PanelJumper] = []
        self.steps: list[Step] = []
        _configs.init_state(self)
        _revisions.init_state(self)

    # ----- lo que las configuraciones piden a una plancha ------------
    # (configs no importa este módulo: llama a estos métodos)
    def wall_places(self) -> list:
        """(equipo, lado, fracción) de los conectores de pared, medidos en
        el gabinete actual."""
        x0, y0, x1, y1 = enclosure_frame(self)
        side_of = {v: k for k, v in WALL_ROTATION.items()}
        out = []
        for d in self.devices:
            if not d.port:
                continue
            side = side_of.get(d.rotation % 360, "bottom")
            w, h = d.size()
            cx, cy = d.x + w / 2, d.y + h / 2
            if side in ("top", "bottom"):
                frac = (cx - x0) / max(1e-6, x1 - x0)
            else:
                frac = (cy - y0) / max(1e-6, y1 - y0)
            out.append((d, side, frac))
        return out

    def put_on_wall(self, dev: "PanelDevice", side: str, frac: float) -> None:
        place_on_wall(self, dev, side, frac)

    @staticmethod
    def enclosure_values(key: str) -> dict | None:
        """Campos de la plancha para el gabinete ``key`` (None si no
        existe en las librerías)."""
        pre = panel_preset(key)
        if not pre:
            return None
        return {"enclosure": pre[0], "width": float(pre[2]),
                "height": float(pre[3])}

    # ----- búsqueda ---------------------------------------------------
    def device(self, did: str) -> Optional[PanelDevice]:
        return next((d for d in self.devices if d.id == did), None)

    def device_by_ref(self, ref: str) -> Optional[PanelDevice]:
        return next((d for d in self.devices if d.ref == ref), None)

    def wire(self, wid: str) -> Optional[PanelWire]:
        return next((w for w in self.wires if w.id == wid), None)

    def cable(self, cid: str) -> Optional[PanelCable]:
        return next((c for c in self.cables if c.id == cid), None)

    def step(self, sid: str) -> Optional[Step]:
        return next((s for s in self.steps if s.id == sid), None)

    def step_index(self, sid: str) -> int:
        """Índice 0-based del paso (-1 si no tiene)."""
        for i, s in enumerate(self.steps):
            if s.id == sid:
                return i
        return -1

    # ----- refs -------------------------------------------------------
    def next_device_ref(self, prefix: str = "K") -> str:
        existing = {d.ref for d in self.devices}
        n = 1
        while f"{prefix}{n}" in existing:
            n += 1
        return f"{prefix}{n}"

    # ----- altas / bajas ----------------------------------------------
    def add_device(self, d: PanelDevice) -> PanelDevice:
        self.devices.append(d)
        return d

    def remove_device(self, did: str) -> None:
        self.devices = [d for d in self.devices if d.id != did]
        self.wires = [w for w in self.wires
                      if w.a.device != did and w.b.device != did]
        for c in self.cables:
            c.ends = {k: v for k, v in c.ends.items() if v.device != did}
            c.plugs = {k: v for k, v in c.plugs.items()
                       if v.get("device") != did}

    def add_wire(self, w: PanelWire) -> PanelWire:
        self.wires.append(w)
        return w

    def remove_wire(self, wid: str) -> None:
        self.wires = [w for w in self.wires if w.id != wid]

    def add_rail(self, r: Rail) -> Rail:
        self.rails.append(r)
        return r

    def remove_rail(self, rid: str) -> None:
        self.rails = [r for r in self.rails if r.id != rid]

    def add_cable(self, c: PanelCable) -> PanelCable:
        self.cables.append(c)
        return c

    def remove_cable(self, cid: str) -> None:
        self.cables = [c for c in self.cables if c.id != cid]

    def jumper(self, jid: str) -> Optional[PanelJumper]:
        return next((j for j in self.jumpers if j.id == jid), None)

    def add_jumper(self, j: PanelJumper) -> PanelJumper:
        self.jumpers.append(j)
        return j

    def remove_jumper(self, jid: str) -> None:
        self.jumpers = [j for j in self.jumpers if j.id != jid]

    def wires_at(self, pr: PadRef) -> list[tuple[PanelWire, str]]:
        """Hilos que llegan al borne, con el lado ("A"/"B") que llega."""
        out = []
        for w in self.wires:
            if w.a.key() == pr.key():
                out.append((w, "A"))
            if w.b.key() == pr.key():
                out.append((w, "B"))
        return out

    def conductors_at(self, pr: PadRef) -> list[tuple[PanelCable, int, str]]:
        out = []
        for c in self.cables:
            for k, e in c.ends.items():
                if e.key() == pr.key():
                    i, _, side = k.partition(":")
                    try:
                        out.append((c, int(i), side))
                    except ValueError:
                        pass
        return out

    def add_step(self, title: str = "") -> Step:
        s = Step(title=title)
        self.steps.append(s)
        return s

    def remove_step(self, sid: str) -> None:
        self.steps = [s for s in self.steps if s.id != sid]
        for x in (*self.wires, *self.cables):
            if x.step == sid:
                x.step = ""

    def move_step(self, sid: str, delta: int) -> None:
        i = self.step_index(sid)
        j = i + delta
        if i < 0 or not 0 <= j < len(self.steps):
            return
        self.steps[i], self.steps[j] = self.steps[j], self.steps[i]

    # ----- geometría --------------------------------------------------
    def pad_pos(self, pr: PadRef) -> Optional[tuple[float, float]]:
        d = self.device(pr.device)
        return d.pad_pos(pr.pin) if d else None

    def wire_path(self, w: PanelWire) -> list[tuple[float, float]]:
        pa, pb = self.pad_pos(w.a), self.pad_pos(w.b)
        pts = [tuple(p) for p in w.points]
        if pa is not None:
            pts.insert(0, pa)
        if pb is not None:
            pts.append(pb)
        return pts

    def cable_path(self, c: PanelCable) -> list[tuple[float, float]]:
        pts = [tuple(p) for p in c.points]
        if len(pts) >= 2 and c.plugs:
            for side, i in (("A", 0), ("B", -1)):
                pos = self.plug_pos(c, side)
                if pos is not None:
                    pts[i] = pos
        return pts

    # ----- latiguillos ---------------------------------------------------
    def plug_pos(self, c: PanelCable, side: str):
        pl = c.plugs.get(side)
        if not pl:
            return None
        d = self.device(pl.get("device", ""))
        return d.socket_pos(pl.get("socket", "")) if d else None

    def free_sockets(self, exclude: PanelCable | None = None) -> list:
        """Tomas sin latiguillo: [(equipo, nombre)]."""
        busy = {(v.get("device"), v.get("socket"))
                for c in self.cables if c is not exclude
                for v in c.plugs.values()}
        return [(d, name) for d in self.devices for name in d.sockets()
                if (d.id, name) not in busy]

    def plug_cable(self, c: PanelCable, side: str, dev: "PanelDevice",
                   socket: str) -> int:
        """Enchufa el extremo ``side`` del cable en la toma: el conductor i
        queda en el pin i de la toma. Devuelve cuántos quedaron."""
        pins = dev.footprint.sockets.get(socket, [])
        c.plugs[side] = {"device": dev.id, "socket": socket}
        n = 0
        for i in range(len(c.conductor_colors)):
            key = f"{i}:{side}"
            c.end_points.pop(key, None)
            c.auto_ends = [k for k in c.auto_ends if k != key]
            if i < len(pins):
                c.ends[key] = PadRef(dev.id, str(pins[i]))
                n += 1
            else:
                c.ends.pop(key, None)
        self.route_patch(c)
        return n

    def socket_exit(self, dev: "PanelDevice", socket: str, toward=None):
        """Hacia dónde sale el plug de la toma. En un conector de pared mira
        al interior de la caja; en un equipo de riel sale de lado, hacia el
        otro extremo, para no tapar las tomas vecinas. En un equipo de
        campo, hacia donde mira su conector."""
        pins = dev.footprint.sockets.get(socket, [])
        if not pins:
            return None
        if socket in dev.face:
            return dev.face_out(socket)
        if dev.footprint.mount != "wall" and toward is not None:
            pos = dev.socket_pos(socket)
            if pos is not None:
                return (1.0 if toward[0] >= pos[0] else -1.0, 0.0)
        return self.pad_exit(PadRef(dev.id, str(pins[0])))

    def route_patch(self, c: PanelCable) -> bool:
        """Ruta en escuadra de la chaqueta del latiguillo: sale recta de cada
        toma (o del extremo suelto) y dobla como los demás cables."""
        if not c.plugs or len(c.points) < 2:
            return False
        ends, dirs, boxes = [], [], []
        outside = [None, None]       # extremo de afuera del prensaestopas
        straight = [None, None]      # frente del conector ya enchufado
        for side, i in (("A", 0), ("B", -1)):
            pl = c.plugs.get(side)
            d = self.device(pl.get("device", "")) if pl else None
            pos = d.socket_pos(pl.get("socket", "")) if d else None
            if pos is None:
                entry = self._wall_entry(c, side)
                if entry is not None:
                    # entra por la pared: ese tramo queda recto y la ruta
                    # empieza adentro, saliendo del prensaestopas
                    outside[len(ends)], inside, inward = entry
                    ends.append(inside)
                    dirs.append(inward)
                else:
                    ends.append(tuple(c.points[i]))
                    dirs.append(None)
                boxes.append(None)
                continue
            if pl["socket"] in d.face:
                # el cable sale recto de atrás de su conector
                vx, vy = d.face_out(pl["socket"])
                back = connector_metrics(d.face[pl["socket"]].get("pn", ""),
                                         c.crimped.get(side, ""))[1] + 8.0
                straight[len(ends)] = pos
                pos = (pos[0] + vx * back, pos[1] + vy * back)
            ends.append(pos)
            dirs.append((d, pl["socket"]))
            pins = d.footprint.sockets.get(pl["socket"], [])
            boxes.append(self._device_box(PadRef(d.id, str(pins[0]))))
        for k in (0, 1):
            if dirs[k] is not None and boxes[k] is not None:
                dirs[k] = self.socket_exit(*dirs[k], toward=ends[1 - k])
        lane = next((k for k, x in enumerate(self.cables) if x is c), 0)
        bends = self.auto_route(ends[0], ends[1], dirs[0], dirs[1],
                                lane=lane, box_a=boxes[0], box_b=boxes[1])
        pts = [list(ends[0])] + [list(b) for b in bends] + [list(ends[1])]
        for first in (outside[0], straight[0]):
            if first is not None:
                pts.insert(0, list(first))
        for last in (outside[1], straight[1]):
            if last is not None:
                pts.append(list(last))
        c.points = [[round(x, 2), round(y, 2)] for x, y in pts]
        return True

    def _wall_entry(self, c: PanelCable, side: str):
        """Si el extremo ``side`` del cable queda afuera del gabinete (entra
        por un prensaestopas): (punto de afuera, punto adentro donde termina
        la chaqueta, dirección hacia adentro). None si no."""
        if len(c.points) < 2 or not self.end_outside(c, side):
            return None
        ox, oy = c.points[0] if side == "A" else c.points[-1]
        nx, ny = c.points[1] if side == "A" else c.points[-2]
        n = math.dist((ox, oy), (nx, ny))
        if n < 1e-6:
            return None
        vx, vy = (nx - ox) / n, (ny - oy) / n
        x0, y0, x1, y1 = enclosure_frame(self)
        t = 0.0                       # cuánto falta para cruzar la pared
        for o, v, lo, hi in ((ox, vx, x0, x1), (oy, vy, y0, y1)):
            if o < lo:
                if v <= 0:
                    return None
                t = max(t, (lo - o) / v)
            elif o > hi:
                if v >= 0:
                    return None
                t = max(t, (hi - o) / v)
        t += ENTRY_JACKET_MM
        return (ox, oy), (ox + vx * t, oy + vy * t), (vx, vy)

    def outer_side(self, c: PanelCable) -> str:
        """Extremo ("A"/"B") del cable que queda afuera del gabinete (entra
        por un prensaestopas), o "" si los dos están adentro."""
        for side in ("A", "B"):
            if self.end_outside(c, side):
                return side
        return ""

    def reroute_inner(self, c: PanelCable, end, wall=None,
                      out_side: str = "") -> bool:
        """Lleva la punta de adentro de un cable que entra por la pared a
        ``end``: el tramo de la pared queda recto (o en ``wall`` = (afuera,
        adentro) si el prensaestopas se movió) y de ahí va en escuadra
        hasta la punta. Devuelve si pudo."""
        out_side = out_side or self.outer_side(c)
        if not out_side or len(c.points) < 2:
            return False
        if wall is None:
            entry = self._wall_entry(c, out_side)
            if entry is None:
                return False
            outside, inside, inward = entry
        else:
            outside, inside = wall
            n = math.dist(outside, inside) or 1.0
            inward = ((inside[0] - outside[0]) / n,
                      (inside[1] - outside[1]) / n)
        x0, y0, x1, y1 = enclosure_frame(self)
        end = (min(max(end[0], x0 + 2), x1 - 2),
               min(max(end[1], y0 + 2), y1 - 2))
        if math.dist(end, inside) < 0.5:
            pts = [outside, inside]
        else:
            ax = (round(1.0 if inward[0] > 0 else -1.0), 0.0) \
                if abs(inward[0]) > abs(inward[1]) \
                else (0.0, 1.0 if inward[1] > 0 else -1.0)
            bends = self.auto_route(inside, end, ax, None, use_ducts=False)
            mid = clean_bends(outside, [inside] + [tuple(b) for b in bends],
                              end)
            pts = [outside] + [tuple(q) for q in mid] + [end]
        if out_side == "B":
            pts = list(reversed(pts))
        c.points = [[round(x, 2), round(y, 2)] for x, y in pts]
        return True

    def patch_stale(self, c: PanelCable) -> bool:
        """El equipo de una toma se movió: la chaqueta quedó desalineada."""
        for side, i in (("A", 0), ("B", -1)):
            pos = self.plug_pos(c, side)
            if (pos is not None and len(c.points) >= 2
                    and math.dist(pos, c.points[i]) > 0.05):
                return True
        return False

    def unplug_cable(self, c: PanelCable, side: str) -> None:
        c.plugs.pop(side, None)
        for k in [k for k in c.ends if k.endswith(":" + side)]:
            c.ends.pop(k, None)

    @staticmethod
    def polyline_length(pts) -> float:
        return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))

    def measured_length(self, w: PanelWire) -> float:
        return self.polyline_length(self.wire_path(w))

    def wire_length(self, w: PanelWire) -> float:
        """Longitud de corte: la fijada a mano o la medida + holgura,
        redondeada al centímetro hacia arriba."""
        if w.length_mm > 0:
            return w.length_mm
        return _round_up(self.measured_length(w) + self.slack_mm)

    # ----- enrutado ----------------------------------------------------
    def pad_exit(self, pr: PadRef) -> Optional[tuple[float, float]]:
        """Dirección por la que sale un hilo del borne: hacia el borde del
        equipo más cercano al borne (arriba/abajo o izquierda/derecha)."""
        d = self.device(pr.device)
        pos = self.pad_pos(pr)
        if d is None or pos is None:
            return None
        w, h = d.size()
        dx = (pos[0] - (d.x + w / 2)) / max(w, 1e-6)
        dy = (pos[1] - (d.y + h / 2)) / max(h, 1e-6)
        if abs(dy) >= abs(dx):
            return (0.0, -1.0) if dy < 0 else (0.0, 1.0)
        return (-1.0, 0.0) if dx < 0 else (1.0, 0.0)

    def _ducts(self) -> list:
        return [r for r in self.rails if r.kind == "duct"]

    def auto_route(self, a: tuple[float, float], b: tuple[float, float],
                   dir_a=None, dir_b=None, *, lane: int = 0,
                   use_ducts: bool = True, box_a=None,
                   box_b=None, shift: float = 0.0) -> list[list[float]]:
        """Quiebres en ángulo recto para ir de ``a`` a ``b``. Si hay una
        canaleta conveniente el recorrido sale del borne, corre por la
        canaleta y entra al otro borne, como se cablea un tablero; si no,
        sale perpendicular de cada borne y se une con un tramo recto.
        ``dir_*`` es la salida del borne y ``box_*`` el contorno de su
        equipo (x0, y0, x1, y1): si hay que ir al lado contrario de la
        salida, el hilo sale, rodea el equipo y sigue. ``lane`` separa los
        hilos que comparten canaleta."""
        # los rodeos de varios hilos se separan según su carril
        spread = (lane % 5) * 1.6
        STUB = 8.0 + spread
        CLEAR = 5.0 + spread

        def manhattan(pts):
            return sum(abs(pts[i][0] - pts[i + 1][0])
                       + abs(pts[i][1] - pts[i + 1][1])
                       for i in range(len(pts) - 1))

        def leg_h(p, d, box, ty, toward_x):
            """De un borne a la línea horizontal y = ty (en vertical)."""
            px, py = p
            if d is None or d[0] != 0 or (ty - py) * d[1] >= 0:
                return [(px, ty)]
            sy = py + d[1] * STUB
            if box is not None:
                left, right = box[0] - CLEAR, box[2] + CLEAR
                sx = left if abs(toward_x - left) <= abs(toward_x - right) \
                    else right
            else:
                sx = px + CLEAR * 2
            return [(px, sy), (sx, sy), (sx, ty)]

        def leg_v(p, d, box, tx, toward_y):
            """De un borne a la línea vertical x = tx (en horizontal)."""
            px, py = p
            if d is None or d[1] != 0 or (tx - px) * d[0] >= 0:
                if d is not None and d[1] != 0:
                    sy = py + d[1] * STUB
                    return [(px, sy), (tx, sy)]
                return [(tx, py)]
            sx = px + d[0] * STUB
            if box is not None:
                top, bot = box[1] - CLEAR, box[3] + CLEAR
                sy = top if abs(toward_y - top) <= abs(toward_y - bot) else bot
            else:
                sy = py + CLEAR * 2
            return [(sx, py), (sx, sy), (tx, sy)]

        ax, ay = a
        bx, by = b
        cands = []
        # directo: cada borne sale por su lado y se unen por un tramo
        vert = ((dir_a is None or dir_a[0] == 0)
                and (dir_b is None or dir_b[0] == 0))
        if vert:
            if dir_a and dir_b and dir_a == dir_b:
                ym = (min(ay, by) - STUB if dir_a[1] < 0
                      else max(ay, by) + STUB)
            elif dir_a and not dir_b:
                ym = by
            elif dir_b and not dir_a:
                ym = ay
            else:
                ym = (ay + by) / 2 + shift
            bends = (leg_h(a, dir_a, box_a, ym, bx)
                     + leg_h(b, dir_b, box_b, ym, ax)[::-1])
        else:
            xm = (ax + bx) / 2 + shift
            bends = (leg_v(a, dir_a, box_a, xm, by)
                     + leg_v(b, dir_b, box_b, xm, ay)[::-1])
        cands.append((manhattan([a, *bends, b]), bends))
        if use_ducts:
            for r in self._ducts():
                off = ((lane % 7) - 3) * min(2.5, r.thickness / 8)
                if r.vertical:
                    xd = r.axis() + off
                    if not (r.y - 5 <= ay <= r.y + r.length + 5
                            and r.y - 5 <= by <= r.y + r.length + 5):
                        continue
                    bends = (leg_v(a, dir_a, box_a, xd, by)
                             + leg_v(b, dir_b, box_b, xd, ay)[::-1])
                else:
                    yd = r.axis() + off
                    if not (r.x - 5 <= ax <= r.x + r.length + 5
                            and r.x - 5 <= bx <= r.x + r.length + 5):
                        continue
                    bends = (leg_h(a, dir_a, box_a, yd, bx)
                             + leg_h(b, dir_b, box_b, yd, ax)[::-1])
                # por la canaleta se prefiere aunque sea algo más largo
                cands.append((manhattan([a, *bends, b]) * 0.55, bends))
        best = min(cands, key=lambda c: c[0])[1]
        return clean_bends(a, best, b)

    def _device_box(self, pr: PadRef):
        """Contorno del equipo del borne, extendido a los vecinos pegados de
        la misma fila (una tira de borneras se rodea entera)."""
        d = self.device(pr.device)
        if d is None:
            return None
        w, h = d.size()
        x0, y0, x1, y1 = d.x, d.y, d.x + w, d.y + h
        grown = True
        while grown:
            grown = False
            for o in self.devices:
                ow, oh = o.size()
                ox0, oy0, ox1, oy1 = o.x, o.y, o.x + ow, o.y + oh
                if min(y1, oy1) - max(y0, oy0) <= 0.5:
                    continue
                touching = ox0 <= x1 + 1.5 and ox1 >= x0 - 1.5
                if touching and (ox0 < x0 or ox1 > x1):
                    x0, x1 = min(x0, ox0), max(x1, ox1)
                    y0, y1 = min(y0, oy0), max(y1, oy1)
                    grown = True
        return (x0, y0, x1, y1)

    def auto_route_wire(self, w: PanelWire) -> list[list[float]]:
        pa, pb = self.pad_pos(w.a), self.pad_pos(w.b)
        if pa is None or pb is None:
            return []
        lane = next((i for i, x in enumerate(self.wires) if x is w),
                    len(self.wires))
        return self.auto_route(pa, pb, self.pad_exit(w.a),
                               self.pad_exit(w.b), lane=lane,
                               box_a=self._device_box(w.a),
                               box_b=self._device_box(w.b))

    def jacket_end(self, c: PanelCable, side: str):
        """Extremo de la chaqueta y su dirección unitaria (hacia afuera)."""
        pts = self.cable_path(c)
        if len(pts) < 2:
            return None
        end, prev = (pts[0], pts[1]) if side == "A" else (pts[-1], pts[-2])
        vx, vy = end[0] - prev[0], end[1] - prev[1]
        n = math.hypot(vx, vy) or 1.0
        return end, (vx / n, vy / n)

    def _fan_rank(self, c: PanelCable, idx: int, side: str):
        """Puesto del conductor en el abanico: se ordenan por la posición
        de su borne a lo ancho de la chaqueta, para que no se crucen."""
        je = self.jacket_end(c, side)
        k = len(c.conductor_colors)
        if je is None:
            return idx, k
        _, (vx, vy) = je
        keys = []
        for i in range(k):
            pr = c.end(i, side)
            pos = self.pad_pos(pr) if pr is not None else None
            # libres: en su orden, después de los aterrizados
            keys.append((0, pos[0] * -vy + pos[1] * vx, i) if pos
                        else (1, 0.0, i))
        order = sorted(range(k), key=lambda i: keys[i])
        return order.index(idx), k

    def fan_start(self, c: PanelCable, idx: int,
                   side: str) -> Optional[tuple[float, float]]:
        """Punto donde el conductor sale de la chaqueta: los conductores se
        abren en abanico, separados en perpendicular al último tramo."""
        je = self.jacket_end(c, side)
        if je is None:
            return None
        end, (vx, vy) = je
        o = self._fan_offset(c, idx, side)
        # un poco más allá del corte de la chaqueta (y del tramo trenzado)
        # y separado en abanico
        r = self.fan_reach(c)
        return (end[0] + vx * r - vy * o, end[1] + vy * r + vx * o)

    TWIST_MM = 12.0     # tramo que los pares salen trenzados de la chaqueta
    TWIST_LAY = 7.5     # paso de una vuelta completa del trenzado (mm)
    TWIST_HELIX = 0.8   # fracción del tramo en hélice (el resto se abre)

    def fan_reach(self, c: PanelCable) -> float:
        """Distancia del corte de la chaqueta a donde se abre el abanico."""
        base = max(4.0, shield_cut_mm(c.shield) + 0.8)
        return base + (self.TWIST_MM if c.twist >= 2 else 0.0)

    def _fan_offset(self, c: PanelCable, idx: int, side: str) -> float:
        rank, k = self._fan_rank(c, idx, side)
        return (rank - (max(1, k) - 1) / 2) * 2.2

    def twist_strands(self, c: PanelCable, side: str, samples: int = 64,
                      amp: float | None = None):
        """Recorrido de cada conductor de los grupos trenzados desde el corte
        de la chaqueta hasta el abanico: [[(idx, [(x, y, prof), …]), …]].
        Gira en hélice alrededor del centro del grupo (``prof`` dice cuál
        pasa por encima) y al final se separa hacia su lugar del abanico."""
        if c.twist < 2 or c.plugged(side) or self.end_outside(c, side):
            return []
        je = self.jacket_end(c, side)
        if je is None:
            return []
        (ex, ey), (vx, vy) = je
        t0 = shield_cut_mm(c.shield) + 0.2 if c.shield else 0.6
        t1 = self.fan_reach(c)
        span = t1 - t0
        turns = self.TWIST_MM / self.TWIST_LAY
        h = self.TWIST_HELIX
        out = []
        for g in twist_groups(c.conductor_colors, c.twist):
            offs = {i: self._fan_offset(c, i, side) for i in g}
            cen = sum(offs.values()) / len(g)
            ra = amp if amp is not None else (0.9 if len(g) == 2 else 1.1)
            strands = []
            # fase tal que al terminar la hélice cada hilo quede del lado
            # de su lugar en el abanico: se abren sin volver a cruzarse
            end_th = 2 * math.pi * turns * h
            base = -end_th + (0.0 if offs[g[0]] >= cen else math.pi)
            for j, i in enumerate(g):
                ph = base + 2 * math.pi * j / len(g)
                pts = []
                for s in range(samples + 1):
                    t = s / samples
                    th = 2 * math.pi * turns * t + ph
                    lat, dep = cen + ra * math.cos(th), math.sin(th)
                    if t > h:              # se destuerce hacia su lugar
                        u = (t - h) / (1 - h)
                        u = u * u * (3 - 2 * u)          # suave, sin quiebre
                        th8 = 2 * math.pi * turns * h + ph
                        lat = (1 - u) * (cen + ra * math.cos(th8)) + u * offs[i]
                        # termina por delante: sigue igual en el abanico
                        dep = (1 - u) * math.sin(th8) + u
                    a = t0 + span * t
                    pts.append((ex + vx * a - vy * lat, ey + vy * a + vx * lat,
                                dep))
                strands.append((i, pts))
            out.append(strands)
        return out

    def auto_breakout(self, c: PanelCable, idx: int,
                      side: str) -> list[list[float]]:
        pr = c.end(idx, side)
        start = self.fan_start(c, idx, side)
        dest = self.pad_pos(pr) if pr is not None else None
        if start is None or dest is None:
            return []
        _, (vx, vy) = self.jacket_end(c, side)
        d0 = ((0.0, 1.0 if vy > 0 else -1.0) if abs(vy) >= abs(vx)
              else (1.0 if vx > 0 else -1.0, 0.0))
        # tramos de cruce escalonados para que no se encimen: el que va más
        # lejos hacia un lado dobla primero
        rank, k = self._fan_rank(c, idx, side)
        rel = rank - (k - 1) / 2
        dx, dy = dest[0] - start[0], dest[1] - start[1]
        if d0[0] == 0:
            sgn = -(1 if dx >= 0 else -1) * (1 if dy >= 0 else -1)
        else:
            sgn = -(1 if dy >= 0 else -1) * (1 if dx >= 0 else -1)
        return self.auto_route(start, dest, d0, self.pad_exit(pr),
                               lane=idx, use_ducts=False,
                               box_b=self._device_box(pr),
                               shift=sgn * rel * 2.5)

    FREE_TAIL = 16.0     # largo (mm) de un conductor suelto fuera de la chaqueta

    def end_outside(self, c: PanelCable, side: str) -> bool:
        """El extremo de la chaqueta quedó afuera del gabinete (el cable que
        entra por un prensaestopas sigue hacia el equipo de campo): ahí los
        conductores no se abren ni se aterrizan."""
        je = self.jacket_end(c, side)
        if je is None:
            return False
        (x, y), _ = je
        x0, y0, x1, y1 = enclosure_frame(self)
        return not (x0 <= x <= x1 and y0 <= y <= y1)

    def free_tail(self, c: PanelCable, idx: int,
                  side: str) -> list[tuple[float, float]]:
        """Conductor sin borne: cola corta que sale de la chaqueta en
        abanico; su punta se arrastra hasta el borne para aterrizarlo."""
        if (c.end(idx, side) is not None or c.plugged(side)
                or self.end_outside(c, side)):
            return []
        je = self.jacket_end(c, side)
        start = self.fan_start(c, idx, side)
        if je is None or start is None:
            return []
        end, (vx, vy) = je
        rank, k = self._fan_rank(c, idx, side)
        o = (rank - (max(1, k) - 1) / 2) * 6.0     # puntas bien separadas
        tip = (start[0] + vx * self.FREE_TAIL - vy * o,
               start[1] + vy * self.FREE_TAIL + vx * o)
        return [end, start, tip]

    def move_cable(self, c: PanelCable, dx: float, dy: float) -> None:
        """Desplaza la chaqueta y los quiebres propios de sus conductores
        (los bornes no se mueven)."""
        c.points = [[round(x + dx, 2), round(y + dy, 2)] for x, y in c.points]
        for k, pts in c.end_points.items():
            c.end_points[k] = [[round(x + dx, 2), round(y + dy, 2)]
                               for x, y in pts]

    def breakout_path(self, c: PanelCable, idx: int,
                      side: str) -> list[tuple[float, float]]:
        """Tramo de un conductor desde el extremo de la chaqueta a su borne
        (con sus quiebres propios o los automáticos)."""
        pts = self.cable_path(c)
        pr = c.end(idx, side)
        if len(pts) < 2 or pr is None or c.plugged(side):
            return []
        dest = self.pad_pos(pr)
        start = self.fan_start(c, idx, side)
        if dest is None or start is None:
            return []
        key = f"{idx}:{side}"
        bends = (c.end_points[key] if key in c.end_points
                 else self.auto_breakout(c, idx, side))
        jacket = pts[0] if side == "A" else pts[-1]
        return [jacket, start] + [tuple(p) for p in bends] + [dest]

    def cable_length(self, c: PanelCable) -> float:
        """Longitud del cable: la del diagrama si existe; si no, la chaqueta
        medida + el tramo de abanico más largo de cada extremo + holgura."""
        if c.length_mm > 0:
            return c.length_mm
        body = self.polyline_length(self.cable_path(c))
        fan = 0.0
        for side in ("A", "B"):
            fan += max((self.polyline_length(self.breakout_path(c, i, side))
                        for i in range(len(c.conductor_colors))), default=0.0)
        return _round_up(body + fan + self.slack_mm)

    # ----- pasos automáticos ------------------------------------------
    def connection_groups(self) -> list[list[str]]:
        """Agrupa los HILOS por conexiones: dos hilos van juntos si comparten
        un borne (union-find sobre bornes). Devuelve listas de ids de hilo en
        orden de aparición."""
        parent: dict = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for w in self.wires:
            parent[find(("w", w.id))] = find(("p",) + w.a.key())
            parent[find(("w", w.id))] = find(("p",) + w.b.key())
        # puentes enchufables: unen todos sus bornes
        for j in self.jumpers:
            first = ("p",) + j.pads[0].key()
            for pr in j.pads[1:]:
                parent[find(("p",) + pr.key())] = find(first)
            parent[find(("j", j.id))] = find(first)
        # puentes internos de cada equipo (bornera: entrada = salida)
        for d in self.devices:
            for grp in d.footprint.bridges:
                first = ("p", d.id, str(grp[0]))
                for pin in grp[1:]:
                    parent[find(("p", d.id, str(pin)))] = find(first)
        groups: dict = {}
        for w in self.wires:
            groups.setdefault(find(("w", w.id)), []).append(w.id)
        for j in self.jumpers:
            groups.setdefault(find(("j", j.id)), []).append(j.id)
        return list(groups.values())

    def auto_steps(self, keep_titles: bool = True) -> list[Step]:
        """Propone los pasos: un paso por grupo de hilos unidos por bornes y
        un paso por cable jalado. Orden: grupos de hilos de arriba abajo
        (según el borne más alto de cada grupo) y luego los cables.

        Con ``keep_titles`` cada paso nuevo hereda el título y la nota del
        paso anterior con el que comparte MÁS elementos (por contenido, no
        por posición); cada paso viejo se reutiliza una sola vez."""
        old_members: dict[str, set] = {}
        for x in (*self.wires, *self.cables, *self.jumpers):
            if x.step:
                old_members.setdefault(x.step, set()).add(x.id)
        old_steps = {s.id: s for s in self.steps} if keep_titles else {}
        used_old: set[str] = set()

        def inherit(new: Step, members: set) -> None:
            best, overlap = None, 0
            for sid, ids in old_members.items():
                if sid in used_old or sid not in old_steps:
                    continue
                n = len(ids & members)
                if n > overlap:
                    best, overlap = sid, n
            if best is not None:
                used_old.add(best)
                old = old_steps[best]
                if old.title.strip():
                    new.title = old.title
                new.note = old.note

        by_id: dict = {w.id: w for w in self.wires}
        by_id.update({j.id: j for j in self.jumpers})

        def pads_of(x):
            return x.pads if isinstance(x, PanelJumper) else (x.a, x.b)

        def top_of(ids):
            ys = []
            for wid in ids:
                for pr in pads_of(by_id[wid]):
                    p = self.pad_pos(pr)
                    if p:
                        ys.append((p[1], p[0]))
            return min(ys) if ys else (0.0, 0.0)

        groups = sorted(self.connection_groups(), key=top_of)
        new_steps: list[tuple[Step, set]] = []
        for ids in groups:
            s = Step(title=_group_title(self, ids))
            new_steps.append((s, set(ids)))
            for wid in ids:
                by_id[wid].step = s.id
        for c in self.cables:
            s = Step(title=f"{c.ref} {c.cable_type}".strip())
            new_steps.append((s, {c.id}))
            c.step = s.id
        # primero los grupos más grandes eligen su paso de origen
        for s, members in sorted(new_steps, key=lambda t: -len(t[1])):
            inherit(s, members)
        self.steps = [s for s, _ in new_steps]
        return self.steps

    def items_in_step(self, sid: str):
        return ([w for w in self.wires if w.step == sid],
                [c for c in self.cables if c.step == sid])

    def jumpers_in_step(self, sid: str) -> list[PanelJumper]:
        return [j for j in self.jumpers if j.step == sid]

    def unassigned(self):
        known = {s.id for s in self.steps}
        return ([w for w in self.wires if w.step not in known],
                [c for c in self.cables if c.step not in known])

    def unassigned_jumpers(self) -> list[PanelJumper]:
        known = {s.id for s in self.steps}
        return [j for j in self.jumpers if j.step not in known]

    # ----- etiquetas --------------------------------------------------
    def pad_label(self, pr: Optional[PadRef]) -> str:
        if pr is None:
            return ""
        d = self.device(pr.device)
        return f"{d.ref}:{pr.pin}" if d else "?"

    # ----- serialización ----------------------------------------------
    def to_dict(self) -> dict:
        with _configs.base_state(self):
            return _revisions.dump(
                self, _configs.dump(self, self._to_dict()))

    def _to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name, "width": self.width, "height": self.height,
            "color": self.color, "image": self.image,
            "enclosure": self.enclosure, "slack_mm": self.slack_mm,
            "rails": [r.to_dict() for r in self.rails],
            "devices": [d.to_dict() for d in self.devices],
            "wires": [w.to_dict() for w in self.wires],
            "cables": [c.to_dict() for c in self.cables],
            "jumpers": [j.to_dict() for j in self.jumpers],
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Panel":
        p = cls(d.get("name", "Panel"))
        if d.get("id"):
            p.id = str(d["id"])
        p.width = float(d.get("width", p.width))
        p.height = float(d.get("height", p.height))
        p.color = d.get("color", p.color)
        p.image = d.get("image", "")
        p.enclosure = d.get("enclosure", "")
        p.slack_mm = float(d.get("slack_mm", DEFAULT_SLACK_MM))
        p.rails = [Rail.from_dict(r) for r in d.get("rails", [])]
        p.devices = [PanelDevice.from_dict(x) for x in d.get("devices", [])]
        p.wires = [w for w in (PanelWire.from_dict(x)
                               for x in d.get("wires", [])) if w is not None]
        p.cables = [PanelCable.from_dict(x) for x in d.get("cables", [])]
        p.jumpers = [j for j in (PanelJumper.from_dict(x)
                                 for x in d.get("jumpers", [])) if j is not None]
        p.steps = [Step.from_dict(s) for s in d.get("steps", [])]
        _configs.load(p, d)
        _revisions.load(p, d)
        return p


def _group_title(panel: Panel, wire_ids: list[str]) -> str:
    """Título sugerido de un grupo: señal común o equipos que une."""
    by_id = {w.id: w for w in panel.wires}
    wires = [by_id[i] for i in wire_ids if i in by_id]
    jumpers = [j for j in panel.jumpers if j.id in set(wire_ids)]
    signals = sorted({w.signal.strip() for w in wires if w.signal.strip()})
    if signals:
        return " / ".join(signals[:3])
    refs: list[str] = []
    pads = [pr for w in wires for pr in (w.a, w.b)]
    pads += [pr for j in jumpers for pr in j.pads]
    for pr in pads:
        dev = panel.device(pr.device)
        if dev and dev.ref not in refs:
            refs.append(dev.ref)
    return " – ".join(refs[:4])


def device_from_part(part, ref: str, x: float = 0.0,
                     y: float = 0.0) -> PanelDevice:
    """Instancia un componente de librería (``Part``) como equipo de la
    plancha, copiando su huella física (o la genérica si no tiene)."""
    return PanelDevice(ref=ref, part_number=part.part_number,
                       library=getattr(part, "library", ""),
                       description=part.description,
                       color=getattr(part, "color", "#cfd8dc") or "#cfd8dc",
                       x=x, y=y, pins=[str(p) for p in part.pins],
                       footprint=Footprint.from_dict(
                           getattr(part, "footprint", None)))


def apply_part_to_device(part, dev: PanelDevice) -> None:
    """Re-aplica el catálogo (descripción, pines, huella) de la librería a
    un equipo ya colocado (sincronizar, como F5 en el diagrama)."""
    dev.description = part.description
    dev.color = getattr(part, "color", dev.color) or dev.color
    dev.pins = [str(p) for p in part.pins]
    dev.footprint = Footprint.from_dict(getattr(part, "footprint", None))


# ===================================================================
#  Jalar cables del diagrama
# ===================================================================
def clean_bends(a, bends, b) -> list[list[float]]:
    """Quita quiebres repetidos o alineados con sus vecinos."""
    pts = [tuple(a)] + [tuple(p) for p in bends] + [tuple(b)]
    out = [pts[0]]
    for p in pts[1:]:
        if math.dist(p, out[-1]) > 0.05:
            out.append(p)
    changed = True
    while changed and len(out) > 2:
        changed = False
        for i in range(1, len(out) - 1):
            (x0, y0), (x1, y1), (x2, y2) = out[i - 1], out[i], out[i + 1]
            if abs((x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)) < 1e-6:
                del out[i]
                changed = True
                break
    return [[round(x, 2), round(y, 2)] for x, y in out[1:-1]]


def cable_from_part(panel: Panel, part, at: tuple[float, float]) -> PanelCable:
    """Cable de librería colocado directo en la plancha (sin diagrama): la
    chaqueta empieza en ``at`` y baja 80 mm; los conductores se aterrizan
    luego borne por borne."""
    n = 1
    refs = {c.ref for c in panel.cables}
    while f"W{n}" in refs:
        n += 1
    x, y = at
    return PanelCable(ref=f"W{n}", part_number=part.part_number,
                      cable_type=part.type_label(), gauge=part.gauge,
                      conductor_colors=list(part.conductor_colors),
                      shield=part.shield, twist=part.twist,
                      od_mm=float(getattr(part, "od_mm", 0) or 0),
                      points=[[round(x, 1), round(y, 1)],
                              [round(x, 1), round(y + 80.0, 1)]])


def pull_cable(panel: Panel, assembly, cable,
               at: tuple[float, float] = (0.0, 0.0)) -> PanelCable:
    """Crea en ``panel`` un ``PanelCable`` a partir del ``Cable`` del
    ensamblaje ``assembly`` (un ``Harness``). Cada extremo de conductor que
    en el diagrama llega a un conector con equipo enlazado en la plancha
    (``PanelDevice.link_ref`` o mismo ref) queda aterrizado en el borne del
    mismo número de pin. La chaqueta se traza entre los centros de los
    equipos de cada lado (o en horizontal desde ``at`` si no hay)."""
    pc = PanelCable(ref=cable.ref, assembly=assembly.name,
                    source_id=cable.id, part_number=cable.part_number,
                    cable_type=cable.type_label(), gauge=cable.gauge,
                    conductor_colors=list(cable.conductor_colors),
                    shield=getattr(cable, "shield", ""),
                    twist=getattr(cable, "twist", 0),
                    length_mm=cable.length_mm)
    sync_cable_ends(panel, assembly, cable, pc)
    side_pts = {}
    for side in ("A", "B"):
        pads = [panel.pad_pos(pr) for k, pr in pc.ends.items()
                if k.endswith(":" + side)]
        pads = [p for p in pads if p is not None]
        if pads:
            side_pts[side] = (sum(p[0] for p in pads) / len(pads),
                              sum(p[1] for p in pads) / len(pads) + 40.0)
    a = side_pts.get("A", at)
    b = side_pts.get("B", (a[0] + 150.0, a[1]))
    pc.points = [list(a), list(b)]
    panel.add_cable(pc)
    return pc


def _device_for_connector(panel: Panel, conn) -> Optional[PanelDevice]:
    for d in panel.devices:
        if d.link_ref and d.link_ref == conn.ref:
            return d
    return panel.device_by_ref(conn.ref)


def sync_cable_ends(panel: Panel, assembly, cable, pc: PanelCable) -> int:
    """(Re)asigna los extremos de ``pc`` según el diagrama: el lado L del
    conductor es el extremo A y el R el B. Los extremos que el diagrama ya
    no resuelve y que habían sido aterrizados automáticamente se sueltan;
    las asignaciones manuales se conservan. Se descartan los extremos de
    conductores que ya no existen. Devuelve cuántos extremos se aterrizaron."""
    n = cable.conductor_count
    pc.ends = {k: v for k, v in pc.ends.items()
               if k.split(":")[0].isdigit() and int(k.split(":")[0]) < n}
    resolved: set[str] = set()
    landed = 0
    for i in range(cable.conductor_count):
        for port_side, side in (("L", "A"), ("R", "B")):
            ep = assembly.counterpart(cable.id, f"{i}:{port_side}")
            if ep is None or ep.kind != "conn":
                continue
            conn = assembly.connector_by_id(ep.node)
            pin = conn.pin_by_id(ep.port) if conn else None
            if conn is None or pin is None:
                continue
            dev = _device_for_connector(panel, conn)
            if dev is None or str(pin.number) not in dev.pins:
                continue
            pc.ends[f"{i}:{side}"] = PadRef(dev.id, str(pin.number))
            resolved.add(f"{i}:{side}")
            landed += 1
    for key in set(pc.auto_ends) - resolved:
        pc.ends.pop(key, None)
    pc.auto_ends = sorted(resolved)
    return landed


def wire_color_hex(code: str) -> str:
    """Color de pantalla de un código de hilo (BK, RD…) o '#rrggbb'."""
    return color_hex(code)


# ===================================================================
#  Reportes del modo Instalación
# ===================================================================
@dataclass
class InstallRow:
    index: int
    kind: str          # "wire" | "conductor"
    item: str          # ref del cable o "" para hilos sueltos
    color: str
    gauge: str
    from_label: str
    to_label: str
    terminal: str
    signal: str
    length_mm: float


def _with_strip(pn: str) -> str:
    """'TE-123 (7 mm)' si la librería da el largo de pelado del terminal."""
    mm = strip_length(pn) if pn else 0.0
    return f"{pn} ({mm:g} mm)" if mm else pn


def step_rows(panel: Panel, sid: str) -> list[InstallRow]:
    """Tabla de un paso: los hilos y los conductores aterrizados."""
    return rows_for(panel, *panel.items_in_step(sid))


def rows_for(panel: Panel, wires, cables) -> list[InstallRow]:
    """Filas de tabla para los hilos y cables dados."""
    rows: list[InstallRow] = []
    n = 0
    for w in wires:
        n += 1
        rows.append(InstallRow(n, "wire", "", w.color, w.gauge,
                               panel.pad_label(w.a), panel.pad_label(w.b),
                               _with_strip(w.terminal), w.signal,
                               panel.wire_length(w)))
    for c in cables:
        total = panel.cable_length(c)
        for i, col in enumerate(c.conductor_colors):
            a, b = c.end(i, "A"), c.end(i, "B")
            n += 1
            ta = c.terminal_at(i, "A") if a else ""
            tb = c.terminal_at(i, "B") if b else ""
            ta, tb = _with_strip(ta), _with_strip(tb)
            term = ta if ta == tb else f"{ta or '—'} / {tb or '—'}"
            rows.append(InstallRow(n, "conductor", c.ref, col, c.gauge,
                                   panel.pad_label(a), panel.pad_label(b),
                                   term, "", total))
    return rows


@dataclass
class InstallBomRow:
    category: str
    part_number: str
    description: str
    qty: float
    unit: str


PATCH_PLUG_PN = "RJ45-8P8C"       # plug de los latiguillos (genérico)


def install_bom(panel: Panel, term_wires=None) -> list[InstallBomRow]:
    """Lista de materiales de la plancha: equipos por PN, rieles por metro,
    hilo por color/calibre (metros), terminales y puentes (piezas) y cables
    jalados por PN (metros). ``term_wires(pn) -> int`` da cuántos hilos
    admite un terminal (2 = doble, 3 = triple) para no contarlo de más."""
    out: list[InstallBomRow] = []
    devs: dict = {}
    for d in panel.devices:
        key = d.part_number or d.ref
        row = devs.setdefault(key, [d.description, 0])
        row[1] += 1
    for pn, (desc, qty) in sorted(devs.items()):
        out.append(InstallBomRow("device", pn, desc, qty, "pcs"))
    rails: dict = {}
    for r in panel.rails:
        rails[r.kind] = rails.get(r.kind, 0.0) + r.length
    for kind, mm in sorted(rails.items()):
        out.append(InstallBomRow("rail", kind.upper(), "", round(mm / 1000, 3),
                                 "m"))
    wires: dict = {}
    for w in panel.wires:
        k = (w.gauge, w.color)
        wires[k] = wires.get(k, 0.0) + panel.wire_length(w)
    for (g, col), mm in sorted(wires.items()):
        out.append(InstallBomRow("wire", f"{g}AWG {col}", "",
                                 round(mm / 1000, 3), "m"))
    terms: dict = {}
    # terminales: uno por extremo; los dobles/triples cuentan una pieza por
    # cada 2/3 hilos que comparten borne y PN
    shared: dict = {}
    for w in panel.wires:
        for side, pr in (("A", w.a), ("B", w.b)):
            pn = w.terminal_at(side)
            if not pn:
                continue
            cap = term_wires(pn) if term_wires else 1
            if cap > 1:
                k = (pn, pr.key())
                shared[k] = shared.get(k, 0) + 1
            else:
                terms[pn] = terms.get(pn, 0) + 1
    for c in panel.cables:
        for k in c.ends:
            i, _, side = k.partition(":")
            if c.plugged(side):
                continue                  # enchufado: lleva su plug, no puntera
            pn = c.terminal_at(int(i), side) if i.isdigit() else ""
            if pn:
                terms[pn] = terms.get(pn, 0) + 1
    for (pn, _), n in shared.items():
        cap = term_wires(pn)
        terms[pn] = terms.get(pn, 0) + -(-n // cap)
    for t, q in sorted(terms.items()):
        out.append(InstallBomRow("terminal", t, "", q, "pcs"))
    jmp: dict = {}
    for j in panel.jumpers:
        jmp[j.label()] = jmp.get(j.label(), 0) + 1
    for t, q in sorted(jmp.items()):
        out.append(InstallBomRow("jumper", t, "", q, "pcs"))
    cabs: dict = {}
    for c in panel.cables:
        key = c.part_number or c.cable_type or c.ref
        row = cabs.setdefault(key, [c.cable_type, 0.0])
        row[1] += panel.cable_length(c)
    for pn, (desc, mm) in sorted(cabs.items()):
        out.append(InstallBomRow("cable", pn, desc, round(mm / 1000, 3), "m"))
    plugs = sum(len(c.plugs) for c in panel.cables)
    if plugs:
        out.append(InstallBomRow("terminal", PATCH_PLUG_PN,
                                 "Plug de latiguillo (genérico)", plugs,
                                 "pcs"))
    return out
