"""Modelo de datos del arnes (estilo WireViz).

El cable es un COMPONENTE de paso dibujado en el lienzo entre conectores.
Las conexiones (Wire) enlazan extremos genericos (Endpoint), que pueden ser:
  - un pin de un conector            kind="conn"  port=pin.id
  - un extremo de un conductor       kind="cable" port="<idx>:L" | "<idx>:R"

Un conductor del cable une electricamente su extremo L y su extremo R, asi que
X1:1 — W1:1L  y  W1:1R — X2:1  forman un solo net.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import uuid
from dataclasses import dataclass, field, asdict
from typing import Optional
from . import configs as _configs
from . import revisions as _revisions

# Extensiones propias (estilo KiCad): el proyecto es una carpeta con un archivo
# de proyecto que referencia los ensamblajes (cada uno en su propio archivo).
PROJECT_EXT = ".wfproj"
ASSEMBLY_EXT = ".wfasm"


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


def _safe_filename(name: str, used: set[str]) -> str:
    """Nombre de archivo seguro y único (sin extensión) para un ensamblaje."""
    base = re.sub(r"[^\w.-]+", "_", name.strip()) or "ensamblaje"
    cand = base
    n = 2
    while cand.lower() in used:
        cand = f"{base}_{n}"
        n += 1
    used.add(cand.lower())
    return cand


def _filter(cls, d: dict) -> dict:
    return {k: v for k, v in d.items() if k in cls.__dataclass_fields__}


# ===================================================================
#  Conector
# ===================================================================
@dataclass
class Pin:
    number: str
    name: str = ""
    terminal: str = ""               # PN del terminal/contacto de este pin (override)
    id: str = field(default_factory=_new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Pin":
        return cls(**_filter(cls, d))


@dataclass
class Connector:
    """Instancia de un conector colocada en el arnes."""

    ref: str
    sku: str = ""
    part_number: str = ""
    manufacturer: str = ""
    description: str = ""
    color: str = "#37474f"
    x: float = 0.0
    y: float = 0.0
    side: str = "right"                  # salida de cables: left|right|top|bottom
    image: str = ""                      # ruta RELATIVA a la librería de origen (o absoluta: legado)
    library: str = ""                    # nickname de la librería de origen (resolución portable)
    terminal: str = ""                   # PN del terminal/contacto por defecto
    terminal_desc: str = ""              # descripcion (p.ej. "tubular size 16", "herradura")
    pins: list[Pin] = field(default_factory=list)
    params: dict = field(default_factory=dict)   # parámetros personalizados
    # dónde va, según el modo Sistema (caja o equipo y su pareja); es dato
    # de la instancia, la descripción sigue siendo la del catálogo
    location: str = ""
    # generado desde el modo Sistema: «id_cable:a|b» y el número de parte
    # que puso la última sincronización (para no pisar cambios locales)
    origin: str = ""
    origin_sig: str = ""
    id: str = field(default_factory=_new_id)

    def pin_by_id(self, pin_id: str) -> Optional[Pin]:
        return next((p for p in self.pins if p.id == pin_id), None)

    def resync_pins(self, numbers: list[str]) -> bool:
        """Ajusta los pines a la lista de números dada, PRESERVANDO los Pin
        existentes por posición (conserva id/name/terminal, así no se rompen las
        conexiones cuyo índice siga existiendo). Si crece, agrega pines nuevos;
        si encoge, los pines sobrantes desaparecen (sus conexiones quedan
        huérfanas y deben limpiarse con ``Harness.prune_orphan_wires``).
        Devuelve True si cambió la cantidad de pines."""
        old = self.pins
        new: list[Pin] = []
        for i, num in enumerate(numbers):
            p = old[i] if i < len(old) else Pin(number=str(num))
            p.number = str(num)
            new.append(p)
        changed = len(new) != len(old)
        self.pins = new
        return changed

    def pin_terminal(self, pin: Pin) -> str:
        """Terminal efectivo: '-' = sin terminal; vacío = hereda del conector."""
        stripped = pin.terminal.strip()
        if stripped == "-":
            return ""
        return stripped or self.terminal.strip()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["pins"] = [p.to_dict() for p in self.pins]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Connector":
        d = _filter(cls, d)
        d["pins"] = [Pin.from_dict(p) for p in d.get("pins", [])]
        return cls(**d)


# ===================================================================
#  Cable (componente de paso)
# ===================================================================
AWG_SIZES = ["10", "12", "14", "16", "18", "20", "22", "24", "26"]

WIRE_COLORS = {
    "BK": "#222222", "RD": "#e53935", "BU": "#1e88e5", "GN": "#43a047",
    "YE": "#fdd835", "WH": "#fafafa", "OR": "#fb8c00", "VT": "#8e24aa",
    "GY": "#9e9e9e", "BN": "#6d4c41", "PK": "#ec407a",
    "SH": "#b8bcc0",        # pantalla / hilo de drenaje (cobre estañado)
}

# hilos de dos colores: base/raya (pares Ethernet T568A/B, tierra GN/YE)
STRIPED_COLORS = ["WH/OR", "WH/GN", "WH/BU", "WH/BN", "GN/YE",
                  "BU/WH", "OR/WH", "GN/WH", "BN/WH"]

# pantalla del cable: lámina (foil), malla (braid) o ambas
SHIELD_FOIL, SHIELD_BRAID, SHIELD_BOTH = "foil", "braid", "foil+braid"
SHIELD_KINDS = ("", SHIELD_FOIL, SHIELD_BRAID, SHIELD_BOTH)
DRAIN_CODE = "SH"            # conductor de drenaje / coleta de la malla


def twist_groups(colors: list, twist: int) -> list[list[int]]:
    """Índices de conductores trenzados juntos (pares si ``twist`` = 2),
    en orden y sin contar el drenaje."""
    if twist < 2:
        return []
    idx = [i for i, c in enumerate(colors) if c != DRAIN_CODE]
    return [idx[k:k + twist] for k in range(0, len(idx) - twist + 1, twist)]
WIRE_COLOR_CODES = list(WIRE_COLORS) + STRIPED_COLORS


def color_parts(code: str) -> tuple[str, str]:
    """("WH", "OR") para "WH/OR"; ("RD", "") para "RD"."""
    c = (code or "").strip().upper()
    if "/" in c:
        a, b = c.split("/", 1)
        return a.strip(), b.strip()
    return c, ""


def color_hex(code: str, default: str = "#888888") -> str:
    """Color de pantalla de la base de un código de hilo (o '#rrggbb')."""
    if (code or "").startswith("#"):
        return code
    return WIRE_COLORS.get(color_parts(code)[0], default)


def stripe_hex(code: str) -> str | None:
    """Color de la raya de un hilo de dos colores, o None."""
    b = color_parts(code)[1]
    return WIRE_COLORS.get(b) if b else None


@dataclass
class Cable:
    """Instancia de cable multiconductor, dibujada en el lienzo."""

    ref: str
    sku: str = ""
    part_number: str = ""
    manufacturer: str = ""
    description: str = ""
    cable_type: str = ""                  # etiqueta legible: "4H 22AWG", "2+2AWG 120OHMS"
    gauge: str = "22"
    conductor_colors: list[str] = field(default_factory=list)
    shield: str = ""                      # "", "foil", "braid", "foil+braid"
    twist: int = 0                        # conductores por grupo trenzado (2 = pares)
    length_mm: float = 0.0
    x: float = 0.0
    y: float = 0.0
    image: str = ""                       # ruta RELATIVA a la librería (o absoluta: legado)
    library: str = ""                     # nickname de la librería de origen
    params: dict = field(default_factory=dict)   # parámetros personalizados
    origin: str = ""                      # id del cable del modo Sistema
    origin_sig: str = ""                  # firma de la última sincronización
    id: str = field(default_factory=_new_id)

    @property
    def conductor_count(self) -> int:
        return len(self.conductor_colors)

    def type_label(self) -> str:
        """Etiqueta de tipo legible; se autogenera si no se especifico."""
        return self.cable_type.strip() or f"{self.conductor_count}H {self.gauge}AWG"

    def conductor_color(self, idx: int) -> str:
        if 0 <= idx < len(self.conductor_colors):
            return self.conductor_colors[idx]
        return "BK"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Cable":
        return cls(**_filter(cls, d))


# ===================================================================
#  Empalme (union electrica de varios hilos)
# ===================================================================
@dataclass
class Splice:
    """Punto de empalme colocado en el arnes: une electricamente todos los
    hilos que llegan a el (soldadura/termocontraible). Es un nodo del lienzo
    con UN solo puerto ("0"): varios hilos pueden conectarse al mismo punto."""

    ref: str
    label: str = ""                  # detalle opcional: "soldado", "termo", etc.
    x: float = 0.0
    y: float = 0.0
    id: str = field(default_factory=_new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Splice":
        return cls(**_filter(cls, d))


# ===================================================================
#  Cajetin de ensamblaje (anotacion colocable en la hoja)
# ===================================================================
# Columnas opcionales "de fábrica" del cajetin: (clave, etiqueta por defecto).
# Además se pueden elegir parámetros personalizados de los componentes. La
# columna "Ítem" (conector / terminal indentado / cable) va siempre primero.
# etiquetas en el idioma fuente (inglés); la vista las traduce al mostrarlas
# con el contexto "model" (ver items.py / dialogs.py)
ASSEMBLY_FIELDS = [
    ("sku", "SKU"),
    ("pn", "PN"),
    ("desc", "Description"),
    ("cant", "Qty"),
]
DEFAULT_NOTE_FIELDS = ["pn", "cant"]


@dataclass
class Note:
    """Cajetin colocable en la hoja con el detalle terminal<->conector. Las
    columnas son seleccionables (campos de fábrica + parámetros personalizados),
    sus etiquetas son renombrables (``labels``) y admite un comentario libre."""

    title: str = "Ensamblaje"
    fields: list = field(default_factory=lambda: list(DEFAULT_NOTE_FIELDS))
    labels: dict = field(default_factory=dict)   # clave_campo -> etiqueta personalizada
    comment: str = ""
    x: float = 0.0
    y: float = 0.0
    id: str = field(default_factory=_new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Note":
        d = _filter(cls, d)
        if "fields" in d and not isinstance(d["fields"], list):
            d.pop("fields")
        return cls(**d)


@dataclass
class TextNote:
    """Texto libre colocable en la hoja (anotaciones). Vive en el lienzo, así
    que aparece en la hoja del diagrama y en el PDF/SVG exportado."""

    text: str = "Texto"
    pt: int = 10          # tamaño de letra en puntos
    bold: bool = False
    color: str = "#000000"   # #rrggbb; vacío = color de texto de la paleta
    family: str = ""      # familia de letra; vacío = la de la aplicación
    angle: int = 0        # orientación: 0 | 90 | 270 grados
    x: float = 0.0
    y: float = 0.0
    id: str = field(default_factory=_new_id)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TextNote":
        return cls(**_filter(cls, d))


# ===================================================================
#  Conexion generica
# ===================================================================
@dataclass
class Endpoint:
    kind: str        # "conn" | "cable" | "splice"
    node: str        # Connector.id, Cable.id o Splice.id
    port: str        # conn: pin.id ; cable: "<idx>:L" | "<idx>:R" ; splice: "0"

    def key(self) -> tuple[str, str, str]:
        return (self.kind, self.node, self.port)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Endpoint":
        return cls(**_filter(cls, d))


@dataclass
class Wire:
    """Segmento de conexion entre dos extremos.

    Un hilo suelto (ambos extremos en conectores) puede marcarse como
    *puenteo* y asociarse a un *cable de origen* (source_cable): el stock
    multiconductor del que se corta. El BOM acumula la longitud consumida
    de ese cable de origen; ``extra_length_mm`` es el sobrante para sacar
    el puenteo (enrutarlo y volver).
    """

    a: Endpoint
    b: Endpoint
    gauge: str = "20"
    color: str = "BK"
    signal: str = ""
    length_mm: float = 0.0
    is_jumper: bool = False
    extra_length_mm: float = 0.0
    source_cable: str = ""        # part_number del cable de stock de origen
    cut_group: str = ""           # etiqueta opcional: separa cortes del mismo cable
    id: str = field(default_factory=_new_id)

    def touches(self, node_id: str) -> bool:
        return self.a.node == node_id or self.b.node == node_id

    @property
    def is_loose(self) -> bool:
        """Hilo suelto: ningun extremo en un cable (conector o empalme). Es un
        trozo fisico de hilo propio, asi que entra al BOM y a la tabla de
        corte con su longitud."""
        return self.a.kind != "cable" and self.b.kind != "cable"

    @property
    def total_length_mm(self) -> float:
        return self.length_mm + (self.extra_length_mm if self.is_jumper else 0.0)

    def to_dict(self) -> dict:
        return {
            "a": self.a.to_dict(), "b": self.b.to_dict(),
            "gauge": self.gauge, "color": self.color,
            "signal": self.signal, "length_mm": self.length_mm,
            "is_jumper": self.is_jumper, "extra_length_mm": self.extra_length_mm,
            "source_cable": self.source_cable, "cut_group": self.cut_group,
            "id": self.id,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Wire":
        # compatibilidad con el formato antiguo (from_conn/from_pin/...)
        if "a" not in d and "from_conn" in d:
            a = Endpoint("conn", d["from_conn"], d["from_pin"])
            b = Endpoint("conn", d["to_conn"], d["to_pin"])
        else:
            a = Endpoint.from_dict(d["a"])
            b = Endpoint.from_dict(d["b"])
        return cls(a=a, b=b, gauge=d.get("gauge", "20"),
                   color=d.get("color", "BK"), signal=d.get("signal", ""),
                   length_mm=d.get("length_mm", 0.0),
                   is_jumper=d.get("is_jumper", False),
                   extra_length_mm=d.get("extra_length_mm", 0.0),
                   source_cable=d.get("source_cable", ""),
                   cut_group=d.get("cut_group", ""),
                   id=d.get("id", _new_id()))


# Campos de CATÁLOGO de las instancias: su fuente de verdad es la librería
# (se resuelven por nickname + part number). Al guardar un archivo se OMITEN
# en las instancias resolubles (no se duplica el catálogo en cada archivo) y
# al abrir se rehidratan desde las librerías cargadas. La topología (pines,
# conductores) y los datos propios (ref, posición, señales, params, longitud)
# SÍ viajan en el archivo.
CONNECTOR_CATALOG_FIELDS = ("sku", "manufacturer", "description", "color",
                            "image", "terminal", "terminal_desc")
CABLE_CATALOG_FIELDS = ("sku", "manufacturer", "description", "image",
                        "cable_type", "gauge")


# ===================================================================
#  Documento
# ===================================================================
class Harness:
    def __init__(self, name: str = "Nuevo arnes") -> None:
        self.name = name
        self.connectors: list[Connector] = []
        self.cables: list[Cable] = []
        self.splices: list[Splice] = []
        self.wires: list[Wire] = []
        self.notes: list[Note] = []        # cajetines de ensamblaje en la hoja
        self.texts: list[TextNote] = []    # anotaciones de texto libre
        self.filename: str | None = None   # nombre de archivo propio (.wfasm), no serializado
        _configs.init_state(self)
        _revisions.init_state(self)

    # ----- cajetines / notas -----------------------------------------
    def add_note(self, note: "Note") -> "Note":
        self.notes.append(note)
        return note

    def note(self, nid: str) -> "Note | None":
        return next((n for n in self.notes if n.id == nid), None)

    def remove_note(self, nid: str) -> None:
        self.notes = [n for n in self.notes if n.id != nid]

    # ----- textos libres ----------------------------------------------
    def add_text(self, t: "TextNote") -> "TextNote":
        self.texts.append(t)
        return t

    def remove_text(self, tid: str) -> None:
        self.texts = [t for t in self.texts if t.id != tid]

    # ----- conectores -------------------------------------------------
    def next_ref(self) -> str:
        existing = {c.ref for c in self.connectors}
        for n in itertools.count(1):
            if f"X{n}" not in existing:
                return f"X{n}"

    def add_connector(self, c: Connector) -> Connector:
        self.connectors.append(c)
        return c

    def connector_by_id(self, cid: str) -> Optional[Connector]:
        return next((c for c in self.connectors if c.id == cid), None)

    def remove_connector(self, cid: str) -> None:
        self.connectors = [c for c in self.connectors if c.id != cid]
        self.wires = [w for w in self.wires if not w.touches(cid)]

    # ----- cables -----------------------------------------------------
    def next_cable_ref(self) -> str:
        existing = {c.ref for c in self.cables}
        for n in itertools.count(1):
            if f"W{n}" not in existing:
                return f"W{n}"

    def add_cable(self, c: Cable) -> Cable:
        self.cables.append(c)
        return c

    def cable_by_id(self, cid: str) -> Optional[Cable]:
        return next((c for c in self.cables if c.id == cid), None)

    def remove_cable(self, cid: str) -> None:
        self.cables = [c for c in self.cables if c.id != cid]
        self.wires = [w for w in self.wires if not w.touches(cid)]

    # ----- empalmes -----------------------------------------------------
    def next_splice_ref(self) -> str:
        existing = {s.ref for s in self.splices}
        for n in itertools.count(1):
            if f"E{n}" not in existing:
                return f"E{n}"

    def add_splice(self, s: Splice) -> Splice:
        self.splices.append(s)
        return s

    def splice_by_id(self, sid: str) -> Optional[Splice]:
        return next((s for s in self.splices if s.id == sid), None)

    def remove_splice(self, sid: str) -> None:
        self.splices = [s for s in self.splices if s.id != sid]
        self.wires = [w for w in self.wires if not w.touches(sid)]

    def node_by_id(self, node_id: str):
        return (self.connector_by_id(node_id) or self.cable_by_id(node_id)
                or self.splice_by_id(node_id))

    def valid_ports_for(self, node) -> Optional[set[str]]:
        """Puertos válidos de un nodo (None si el tipo no acota sus puertos)."""
        if isinstance(node, Connector):
            return {p.id for p in node.pins}
        if isinstance(node, Cable):
            ports: set[str] = set()
            for i in range(node.conductor_count):
                ports.add(f"{i}:L")
                ports.add(f"{i}:R")
            return ports
        if isinstance(node, Splice):
            return {"0"}
        return None

    def prune_orphan_wires(self) -> int:
        """Elimina las conexiones cuyos extremos apunten a un nodo inexistente o
        a un puerto que ya no existe (p.ej. tras reducir pines/conductores).
        Devuelve cuántas se eliminaron."""
        keep: list[Wire] = []
        removed = 0
        for w in self.wires:
            ok = True
            for ep in (w.a, w.b):
                node = self.node_by_id(ep.node)
                if node is None:
                    ok = False
                    break
                valid = self.valid_ports_for(node)
                if valid is not None and ep.port not in valid:
                    ok = False
                    break
            if ok:
                keep.append(w)
            else:
                removed += 1
        self.wires = keep
        return removed

    # ----- cables (segmentos) ----------------------------------------
    def add_wire(self, w: Wire) -> Wire:
        self.wires.append(w)
        return w

    def remove_wire(self, wire_id: str) -> None:
        self.wires = [w for w in self.wires if w.id != wire_id]

    def wires_on_node(self, node_id: str) -> list[Wire]:
        return [w for w in self.wires if w.touches(node_id)]

    def wires_on_port(self, node_id: str, port: str) -> list[Wire]:
        out = []
        for w in self.wires:
            if (w.a.node == node_id and w.a.port == port) or \
               (w.b.node == node_id and w.b.port == port):
                out.append(w)
        return out

    def counterpart(self, node_id: str, port: str) -> Optional[Endpoint]:
        """El extremo conectado al puerto dado (o None)."""
        for w in self.wires:
            if w.a.node == node_id and w.a.port == port:
                return w.b
            if w.b.node == node_id and w.b.port == port:
                return w.a
        return None

    # ----- estilo efectivo (hereda del conductor del cable) ----------
    def wire_style(self, w: Wire) -> tuple[str, str]:
        for ep in (w.a, w.b):
            if ep.kind == "cable":
                cab = self.cable_by_id(ep.node)
                if cab:
                    idx = int(ep.port.split(":")[0])
                    return cab.gauge, cab.conductor_color(idx)
        return w.gauge, w.color

    # ----- etiquetas --------------------------------------------------
    def endpoint_label(self, ep: Endpoint) -> str:
        if ep.kind == "conn":
            c = self.connector_by_id(ep.node)
            if not c:
                return "?"
            p = c.pin_by_id(ep.port)
            return f"{c.ref}:{p.number}" if p else f"{c.ref}:?"
        if ep.kind == "splice":
            s = self.splice_by_id(ep.node)
            return s.ref if s else "?"
        cab = self.cable_by_id(ep.node)
        if not cab:
            return "?"
        idx, side = ep.port.split(":")
        return f"{cab.ref}:{int(idx) + 1}{side}"

    # ----- netlist ----------------------------------------------------
    def nets(self) -> list[list[tuple[str, str, str]]]:
        parent: dict[tuple, tuple] = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            parent[find(a)] = find(b)

        for w in self.wires:
            union(w.a.key(), w.b.key())
        # continuidad L-R de cada conductor de cada cable
        for cab in self.cables:
            for i in range(cab.conductor_count):
                union(("cable", cab.id, f"{i}:L"), ("cable", cab.id, f"{i}:R"))

        groups: dict[tuple, list[tuple]] = {}
        for node in list(parent):
            groups.setdefault(find(node), []).append(node)
        # descarta nets triviales (un conductor suelto sin nada conectado)
        return [g for g in groups.values()
                if any(k[0] == "conn" for k in g) or len(g) > 2]

    # ----- serializacion ----------------------------------------------
    def to_dict(self, slim: bool = False) -> dict:
        """Estado completo (undo/portapapeles/recuperación) o ``slim`` para
        ARCHIVOS: omite los campos de catálogo de las instancias que pueden
        resolverse desde una librería (nickname + part number presentes)."""
        with _configs.base_state(self):
            return _revisions.dump(
                self, _configs.dump(self, self._to_dict(slim)))

    def _to_dict(self, slim: bool = False) -> dict:
        d = {
            "name": self.name,
            "connectors": [c.to_dict() for c in self.connectors],
            "cables": [c.to_dict() for c in self.cables],
            "splices": [s.to_dict() for s in self.splices],
            "wires": [w.to_dict() for w in self.wires],
            "notes": [n.to_dict() for n in self.notes],
            "texts": [t.to_dict() for t in self.texts],
        }
        if slim:
            for cd, fields in (
                    *((c, CONNECTOR_CATALOG_FIELDS) for c in d["connectors"]),
                    *((c, CABLE_CATALOG_FIELDS) for c in d["cables"])):
                if cd.get("library") and cd.get("part_number"):
                    for k in fields:
                        cd.pop(k, None)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Harness":
        h = cls(d.get("name", "Arnes"))
        h.connectors = [Connector.from_dict(c) for c in d.get("connectors", [])]
        h.cables = [Cable.from_dict(c) for c in d.get("cables", [])]
        h.splices = [Splice.from_dict(s) for s in d.get("splices", [])]
        # los terminales como nodos del lienzo ya no existen: los archivos
        # viejos se migran ignorándolos (y sus conexiones tipo dock)
        h.wires = [Wire.from_dict(w) for w in d.get("wires", [])
                   if w.get("a", {}).get("kind") != "terminal"
                   and w.get("b", {}).get("kind") != "terminal"]
        h.notes = [Note.from_dict(n) for n in d.get("notes", [])]
        h.texts = [TextNote.from_dict(t) for t in d.get("texts", [])]
        _configs.load(h, d)
        _revisions.load(h, d)
        return h

    def save(self, path: str, slim: bool = True) -> None:
        # los ARCHIVOS van slim (el catálogo vive en la librería); ver to_dict
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(slim=slim), f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str) -> "Harness":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


# ===================================================================
#  Proyecto: agrupa varios ensamblajes (cable assemblies)
# ===================================================================
class Project:
    """Un proyecto contiene varios ensamblajes (cada uno es un ``Harness``).

    Un mismo ensamblaje puede reutilizarse en otros proyectos a través de la
    librería de ensamblajes: al añadirlo se copia (deep copy) en el proyecto,
    de modo que editarlo en un proyecto no afecta a los demás.
    """

    def __init__(self, name: str = "Proyecto sin titulo") -> None:
        self.name = name
        self.author = ""           # para el cajetín del PDF
        self.version = ""          # para el cajetín del PDF
        self.logo = ""             # ruta a imagen para el cajetín genérico
        # campos generales (estilo KiCad "field name templates"): nombres de
        # campo que existen en TODOS los componentes del proyecto, vacíos por
        # defecto; el valor por instancia vive en ``comp.params[nombre]``
        self.field_templates: list[str] = []
        self.assemblies: list[Harness] = []
        # planchas / cajas del modo Instalación (ver model/install.py)
        self.panels: list = []
        # DRC: severidades por regla y exclusiones (ver model/drc.py)
        self.drc_settings: dict = {"severities": {}, "exclusions": []}
        # vista de sistema: cajas, equipos y cables entre ellos
        from .system import SystemDesign
        self.system = SystemDesign()

    def add_assembly(self, h: Harness) -> Harness:
        self.assemblies.append(h)
        return h

    def remove_assembly(self, h: Harness) -> None:
        self.assemblies = [a for a in self.assemblies if a is not h]

    def unique_name(self, base: str = "Ensamblaje") -> str:
        existing = {a.name for a in self.assemblies}
        if base not in existing:
            return base
        for n in itertools.count(2):
            cand = f"{base} {n}"
            if cand not in existing:
                return cand

    def to_dict(self, slim: bool = False) -> dict:
        return {
            "kind": "project",
            "name": self.name,
            "author": self.author,
            "version": self.version,
            "logo": self.logo,
            "field_templates": list(self.field_templates),
            "assemblies": [h.to_dict(slim=slim) for h in self.assemblies],
            "panels": [pn.to_dict() for pn in self.panels],
            "drc": self.drc_settings,
            "system": self.system.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        # formato proyecto
        if d.get("kind") == "project" or "assemblies" in d:
            p = cls(d.get("name", "Proyecto"))
            p.author = d.get("author", "")
            p.version = d.get("version", "")
            p.logo = d.get("logo", "")
            p.field_templates = [str(x) for x in d.get("field_templates", [])
                                 if str(x).strip()]
            p.assemblies = [Harness.from_dict(a) for a in d.get("assemblies", [])]
            p.panels = _load_panels(d)
            p.drc_settings = _load_drc(d)
            p.system = _load_system(d)
            if not p.assemblies:
                p.assemblies = [Harness("Ensamblaje 1")]
            return p
        # compatibilidad: un solo arnés -> proyecto con un ensamblaje
        h = Harness.from_dict(d)
        p = cls(h.name or "Proyecto")
        p.assemblies = [h]
        return p

    def save(self, path: str, slim: bool = True) -> None:
        # los ARCHIVOS van slim; la copia de recuperación usa to_dict() pleno
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(slim=slim), f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    # ----- formato carpeta (estilo KiCad) ----------------------------
    def save_project(self, project_file: str) -> None:
        """Guarda el proyecto como una carpeta: un archivo de proyecto
        (PROJECT_EXT) que referencia un archivo por ensamblaje (ASSEMBLY_EXT)
        en la MISMA carpeta."""
        folder = os.path.dirname(os.path.abspath(project_file))
        os.makedirs(folder, exist_ok=True)
        # archivos que este proyecto tenía antes (para borrar los que sobren)
        old_refs = {h.filename for h in self.assemblies if h.filename}
        # y los que el archivo de proyecto anterior listaba (una hoja que se
        # juntó con otra ya no está entre los ensamblajes)
        try:
            with open(project_file, encoding="utf-8") as f:
                prev = json.load(f).get("assembly_files", [])
            old_refs |= {os.path.basename(r) for r in prev
                         if isinstance(r, str) and r.endswith(ASSEMBLY_EXT)}
        except (OSError, ValueError, AttributeError):
            pass
        used: set[str] = set()
        refs: list[str] = []
        for h in self.assemblies:
            # el nombre de archivo SIGUE al nombre del ensamblaje (si lo
            # renombras, el .wfasm se renombra al guardar)
            fname = _safe_filename(h.name, used) + ASSEMBLY_EXT
            h.filename = fname
            h.save(os.path.join(folder, fname))
            refs.append(fname)
        # borra los .wfasm que este proyecto ya no usa (p.ej. tras renombrar)
        for old in old_refs - set(refs):
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
        data = {
            "kind": "project",
            "name": self.name,
            "author": self.author,
            "version": self.version,
            "logo": self.logo,
            "field_templates": list(self.field_templates),
            "assembly_files": refs,
            "panels": [pn.to_dict() for pn in self.panels],
            "drc": self.drc_settings,
            "system": self.system.to_dict(),
        }
        with open(project_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @classmethod
    def load_project(cls, project_file: str) -> "Project":
        """Carga un proyecto-carpeta: lee el archivo de proyecto y cada
        ensamblaje referenciado desde la misma carpeta."""
        folder = os.path.dirname(os.path.abspath(project_file))
        with open(project_file, encoding="utf-8") as f:
            d = json.load(f)
        # archivos de ensamblaje externos -> formato carpeta
        if "assembly_files" in d:
            p = cls(d.get("name", "Proyecto"))
            p.author = d.get("author", "")
            p.version = d.get("version", "")
            p.logo = d.get("logo", "")
            p.field_templates = [str(x) for x in d.get("field_templates", [])
                                 if str(x).strip()]
            p.panels = _load_panels(d)
            p.drc_settings = _load_drc(d)
            p.system = _load_system(d)
            p.assemblies = []
            for fname in d.get("assembly_files", []):
                h = Harness.load(os.path.join(folder, fname))
                h.filename = fname
                p.assemblies.append(h)
            if not p.assemblies:
                p.assemblies = [Harness("Ensamblaje 1")]
            return p
        # si no, es el formato antiguo (todo embebido)
        return cls.from_dict(d)


def _load_system(d: dict):
    from .system import SystemDesign
    return SystemDesign.from_dict(d.get("system"))


def _load_drc(d: dict) -> dict:
    raw = d.get("drc") if isinstance(d.get("drc"), dict) else {}
    sev = raw.get("severities") if isinstance(raw.get("severities"), dict) else {}
    exc = raw.get("exclusions") if isinstance(raw.get("exclusions"), list) else []
    return {"severities": {str(k): str(v) for k, v in sev.items()},
            "exclusions": [str(x) for x in exc]}


def _load_panels(d: dict) -> list:
    from .install import Panel   # import diferido: install importa harness
    return [Panel.from_dict(x) for x in d.get("panels", [])]
