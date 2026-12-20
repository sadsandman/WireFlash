"""Libreria de componentes basada en archivos individuales.

Cada componente (conector o cable) vive en su PROPIO archivo JSON dentro de
una carpeta de libreria. Asi, editar un componente (p.ej. su imagen) es
permanente y se comparte con todas las instancias que se creen despues.

Formato de archivo (un objeto por archivo):
  { "kind": "connector", "sku": "...", "part_number": "...", "pins": [...] , ... }
  { "kind": "cable",     "sku": "...", "part_number": "...", "conductor_colors": [...] }
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import uuid
from dataclasses import dataclass, field

from .harness import Cable, Connector, Pin

_FROZEN = getattr(sys, "frozen", False)
_PKG_DIR = os.path.dirname(__file__)
# Este módulo vive en un subpaquete (model/), así que anclamos las rutas al
# paquete de nivel superior (wireflash/) subiendo tantos niveles como
# puntos tenga __package__ ("wireflash.model" -> 1).
_TOP_PKG_DIR = _PKG_DIR
for _ in range((__package__ or "").count(".")):
    _TOP_PKG_DIR = os.path.dirname(_TOP_PKG_DIR)
# nombre del paquete (wireflash / wireflash): sirve para el data dir
# empaquetado y para la carpeta de datos de usuario, sin fijar la marca.
_PKG_NAME = (__package__ or os.path.basename(_TOP_PKG_DIR)).split(".")[0]

# --- datos de fabrica (libreria estandar): empaquetados con la app ---
if _FROZEN and hasattr(sys, "_MEIPASS"):
    _DATA_DIR = os.path.join(sys._MEIPASS, _PKG_NAME, "data")
else:
    _DATA_DIR = os.path.join(_TOP_PKG_DIR, "data")
_BUILTIN_DIR = os.path.join(_DATA_DIR, "components")
# Librerías de fábrica (apodo -> carpeta dentro de data/): genéricos,
# cables, terminales/contactos y equipos de la plancha del gabinete, y una
# librería de conectores comerciales por fabricante o familia.
BUILTIN_CONNECTORS = "Genéricos"
BUILTIN_PANEL_DEVICES = "Equipos de tablero"
BUILTIN_ENCLOSURES = "Gabinetes"
_EXTRA_BUILTINS = (("Cables", "lib_cables"),
                   ("Terminales", "lib_terminales"),
                   (BUILTIN_PANEL_DEVICES, "lib_tablero"),
                   (BUILTIN_ENCLOSURES, "lib_gabinetes"),
                   ("Conectores de panel", "lib_panel"),
                   ("Amphenol", "lib_amphenol"),
                   ("Anderson Power", "lib_anderson"),
                   ("Aptiv", "lib_aptiv"),
                   ("CEE / IEC 60309", "lib_cee"),
                   ("Circulares M8 / M12 / 7/8", "lib_circulares"),
                   ("Binder", "lib_binder"),
                   ("D-Sub", "lib_dsub"),
                   ("Deutsch", "lib_deutsch"),
                   ("Harting", "lib_harting"),
                   ("JST", "lib_jst"),
                   ("Molex", "lib_molex"),
                   ("Neutrik", "lib_neutrik"),
                   ("Phoenix Contact", "lib_phoenix"),
                   ("TE Connectivity", "lib_te"))
# apodos de versiones anteriores (los proyectos viejos los guardan en cada
# instancia): se siguen resolviendo; "" = buscar por número de parte
LEGACY_LIBRARY_NAMES = {"Estándar": "", "Conectores": "",
                        "Gabinete": BUILTIN_PANEL_DEVICES}


def app_icon_path() -> str:
    """Ruta al icono de la app (empaquetado en data/), o "" si no existe."""
    p = os.path.join(_DATA_DIR, "appicon.png")
    return p if os.path.exists(p) else ""

# --- carpeta raiz estilo KiCad: editable/compartible por el usuario ---
# Debe ser ESCRIBIBLE. En un AppImage el ejecutable se monta en /tmp (solo
# lectura), asi que se usa la carpeta del propio archivo .AppImage (variable
# APPIMAGE); si no es escribible, se cae a ~/.local/share/<app>.
def _is_writable(d: str) -> bool:
    try:
        os.makedirs(d, exist_ok=True)
        t = os.path.join(d, ".write_test")
        with open(t, "w"):
            pass
        os.remove(t)
        return True
    except OSError:
        return False


def _pick_project_root() -> str:
    candidates: list[str] = []
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        candidates.append(os.path.dirname(os.path.abspath(appimage)))
    if _FROZEN:
        candidates.append(os.path.dirname(sys.executable))
    else:
        candidates.append(os.path.dirname(_TOP_PKG_DIR))
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    candidates.append(os.path.join(xdg, _PKG_NAME))
    for c in candidates:
        if _is_writable(c):
            return c
    return candidates[-1]


_PROJECT_ROOT = _pick_project_root()
LIBRARIES_ROOT = os.path.join(_PROJECT_ROOT, "librerias")

_IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".svg", ".gif")


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "componente"


def resolve_image(image: str, base_dir: str) -> str:
    """Devuelve la ruta absoluta de una imagen.

    Las imagenes de libreria se guardan como rutas *relativas* a la carpeta
    de la libreria (p.ej. ``images/foo.png``) para que la libreria sea
    autocontenida y compartible. Una ruta absoluta se respeta tal cual.
    """
    if not image:
        return ""
    if os.path.isabs(image):
        return image
    return os.path.normpath(os.path.join(base_dir, image))


# ===================================================================
#  Registro de librerías (nickname -> carpeta) estilo KiCad
# ===================================================================
# Mantiene el mapa de las librerías cargadas en la sesión para resolver las
# imágenes de las instancias por NICKNAME (no por ruta absoluta), de modo que un
# proyecto/ensamblaje sea portable entre PCs: basta tener una librería con el
# mismo nombre cargada.
class LibraryContext:
    """Librerías cargadas y carpeta del proyecto abierto.

    Hay uno activo (``current_context``); las funciones de este módulo lo
    consultan. ``use_context`` activa otro por un rato (pruebas, o trabajar
    con un proyecto sin tocar el de la ventana)."""

    def __init__(self) -> None:
        self.directories: dict[str, str] = {}   # nickname -> carpeta
        self.libraries: list = []               # en orden de prioridad
        self.enclosures: dict = {}              # PN -> gabinete
        self.devices: dict = {}                 # PN -> equipo de campo
        # caché de imágenes: <project>/cache/<nickname>/
        self.project_dir: str = ""

    def register(self, libs) -> None:
        """El primer nickname y el primer PN ganan (la estándar/embebida
        tiene prioridad)."""
        self.directories.clear()
        self.libraries.clear()
        self.enclosures.clear()
        self.devices.clear()
        for lib in libs:
            self.libraries.append(lib)
            for e in getattr(lib, "enclosures", []):
                self.enclosures.setdefault(e.part_number, e)
            for e in getattr(lib, "devices", []):
                self.devices.setdefault(e.part_number, e)
            if lib.name and lib.directory:
                self.directories.setdefault(lib.name,
                                            os.path.abspath(lib.directory))


_CONTEXT = LibraryContext()


def current_context() -> LibraryContext:
    return _CONTEXT


@contextlib.contextmanager
def use_context(ctx: LibraryContext):
    """Activa ``ctx`` dentro del bloque ``with`` y restaura el anterior."""
    global _CONTEXT
    prev, _CONTEXT = _CONTEXT, ctx
    try:
        yield ctx
    finally:
        _CONTEXT = prev


def project_dir() -> str:
    """Carpeta del proyecto abierto ("" si no se ha guardado aún)."""
    return _CONTEXT.project_dir


def set_project_dir(path: str) -> None:
    """Fija la carpeta del proyecto abierto (para el caché de imágenes)."""
    _CONTEXT.project_dir = path or ""


def register_libraries(libs) -> None:
    """Reconstruye el registro a partir de las librerías cargadas. También
    conserva los objetos de librería para consultas globales por PN (p.ej.
    la imagen de un terminal en la vista de crimpado)."""
    _CONTEXT.register(libs)


def find_enclosure(part_number: str):
    """Gabinete de las librerías cargadas por su número de parte."""
    return _CONTEXT.enclosures.get(part_number or "")


def find_device(part_number: str):
    """Equipo de campo de las librerías cargadas por su número de parte."""
    return _CONTEXT.devices.get(part_number or "")


def find_connector_part(part_number: str):
    """Conector de las librerías cargadas por su número de parte."""
    for lib in _CONTEXT.libraries:
        f = getattr(lib, "find_connector", None)
        c = f(part_number) if f and part_number else None
        if c is not None:
            return c
    return None


def all_devices() -> list:
    return list(_CONTEXT.devices.values())


def all_enclosures() -> list:
    return list(_CONTEXT.enclosures.values())


def find_terminal_part(part_number: str):
    """Busca un terminal por PN en TODAS las librerías registradas (None si
    no está). La instancia solo guarda el PN del terminal; sus datos de
    catálogo (imagen, descripción) viven en la librería."""
    if not part_number:
        return None
    for lib in _CONTEXT.libraries:
        t = lib.find_terminal(part_number)
        if t is not None:
            return t
    return None


def strip_length(part_number: str) -> float:
    """Largo de pelado (mm) del terminal con ese PN; 0 si no hay dato."""
    t = find_terminal_part(part_number)
    return float(getattr(t, "strip_mm", 0.0) or 0.0) if t is not None else 0.0


def terminal_image_path(part_number: str) -> str:
    """Ruta absoluta de la imagen del terminal con ese PN ("" si no tiene)."""
    t = find_terminal_part(part_number)
    return t.image_abs() if t is not None else ""


def library_directory(nickname: str) -> str | None:
    """Carpeta de la librería con ese nickname, o None si no está cargada."""
    return _CONTEXT.directories.get(nickname)


def resolve_instance_image(library: str, image: str, project_dir: str = "") -> str:
    """Resuelve la imagen de una INSTANCIA a una ruta absoluta usable.

    Orden de resolución:
      1. Ruta absoluta (compatibilidad con archivos antiguos): se respeta.
      2. Relativa al nickname ``library`` registrado en esta sesión.
      3. Caché del proyecto: ``<project_dir>/cache/<library>/<image>``.
      4. Cualquier librería cargada que contenga esa ruta relativa (red de
         seguridad).
    Devuelve "" si no se encuentra.
    """
    if not image:
        return ""
    if os.path.isabs(image):
        return image
    d = library_directory(library)
    if d:
        p = os.path.normpath(os.path.join(d, image))
        if os.path.exists(p):
            return p
    proj = project_dir or _CONTEXT.project_dir
    if proj:
        p = os.path.normpath(os.path.join(proj, "cache", library, image))
        if os.path.exists(p):
            return p
    for dirpath in _CONTEXT.directories.values():
        p = os.path.normpath(os.path.join(dirpath, image))
        if os.path.exists(p):
            return p
    return ""


def package_image_into_project(library: str, image: str, project_dir: str) -> bool:
    """Copia una imagen de instancia (relativa+nickname) al caché del proyecto:
    ``<project_dir>/cache/<library>/<image>``. Así el proyecto abre con sus
    imágenes en otra PC aunque NO tenga la librería instalada (empaquetado
    OPCIONAL, estilo "archivar proyecto" de KiCad). Devuelve True si la imagen
    quedó disponible en el caché."""
    if not image or os.path.isabs(image) or not project_dir:
        return False
    src = resolve_instance_image(library, image, project_dir)
    if not src or not os.path.exists(src):
        return False
    dst = os.path.normpath(os.path.join(project_dir, "cache", library, image))
    if os.path.abspath(src) == os.path.abspath(dst):
        return True
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    return True


# ===================================================================
#  Plantillas
# ===================================================================
@dataclass
class Part:
    """Plantilla de conector."""

    part_number: str
    sku: str = ""
    manufacturer: str = ""
    description: str = ""
    category: str = "General"
    color: str = "#37474f"
    image: str = ""
    terminal: str = ""                          # PN del terminal/contacto por defecto
    terminal_desc: str = ""                     # descripcion (tubular, herradura, size 16…)
    compatible_terminals: list[str] = field(default_factory=list)  # PNs válidos para este conector
    # backshells y capuchones que calzan en este conector (como los
    # terminales: la lista es del conector)
    compatible_backshells: list[str] = field(default_factory=list)
    # conectores pareja (p. ej. DT04-4P ↔ DT06-4S): el que lleva el cable
    # que se enchufa a éste
    mating: list[str] = field(default_factory=list)
    # cara del conector (para dibujarlo como es): male = pines,
    # female = alojamientos; circular / rect; codificación (A, B, D, 6h…)
    gender: str = ""
    shape: str = ""
    coding: str = ""
    # interfaz normalizada (M12-A-4, DT-4, XLR-3…): se enchufa con los de la
    # misma interfaz y género opuesto (ver model/compat.py)
    interface: str = ""
    # cómo quedan enchufados con su pareja (ver COUPLINGS); vacío = según la
    # familia (M12 roscado, DT a presión…)
    coupling: str = ""
    # contactos por grupo de pines: [{"pins": [...], "terminals": [...],
    # "default": PN}]; pins vacío = el resto de los pines. Los de un grupo
    # son intercambiables (p. ej. para distintos calibres). Vacío = un solo
    # grupo (compatible_terminals + terminal) para todos los pines
    contact_groups: list = field(default_factory=list)
    pins: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)  # parámetros personalizados (clave->valor)
    field_labels: dict = field(default_factory=dict)  # etiquetas renombradas de campos fijos
    # huella física para el modo Instalación (ancho/alto mm, imagen frontal,
    # posición de bornes); vacía = huella genérica
    footprint: dict = field(default_factory=dict)
    # medidas reales del cuerpo según el plano del fabricante, en mm:
    # length (frente a la parte de atrás), width y height (vista de frente)
    # y source (plano y revisión); vacío = se dibuja con medidas típicas
    body: dict = field(default_factory=dict)
    # cable que entra en un conector aéreo, en mm (0 o vacío = sin dato):
    # cable_od_min / cable_od_max (el cable entero, por el capuchón o el
    # prensaestopas del conector), wire_od_min / wire_od_max (cada conductor con su
    # aislamiento, lo que sella el sello de cada vía) y source
    cable_fit: dict = field(default_factory=dict)
    url: str = ""        # página del fabricante (plano, hoja de datos, 3D)
    # carpeta de datos/ con el plano de toda la serie, si uno solo las cubre
    family: str = ""
    source_path: str = ""                       # archivo del que proviene (para reescribir)
    library: str = ""                           # nickname de la librería (se asigna al cargar)

    kind = "connector"

    def cable_od_min(self) -> float:
        """Ø mínimo del cable entero que aprieta el prensaestopas."""
        return max(0.0, _float((self.cable_fit or {}).get("cable_od_min")))

    def fit_mm(self) -> tuple[float, float, float]:
        """(Ø máx. del cable, Ø mín. y máx. de cada conductor); 0 = sin
        dato."""
        out = []
        for k in ("cable_od_max", "wire_od_min", "wire_od_max"):
            try:
                out.append(max(0.0, float(self.cable_fit.get(k) or 0)))
            except (TypeError, ValueError, AttributeError):
                out.append(0.0)
        return tuple(out)

    def body_mm(self) -> tuple[float, float, float] | None:
        """(largo, ancho, alto) reales del cuerpo, o None si no se conocen."""
        try:
            v = tuple(float(self.body.get(k) or 0)
                      for k in ("length", "width", "height"))
        except (TypeError, ValueError, AttributeError):
            return None
        return v if all(x > 0 for x in v) else None

    @property
    def pin_count(self) -> int:
        return len(self.pins)

    # ----- contactos por pin --------------------------------------------
    def groups(self) -> list[dict]:
        """Grupos de contactos normalizados (al menos el de todos los
        pines si el conector tiene terminales)."""
        out = []
        for g in self.contact_groups or []:
            if not isinstance(g, dict):
                continue
            terms = [str(t) for t in g.get("terminals", []) if str(t).strip()]
            out.append({"pins": [str(x) for x in g.get("pins", [])],
                        "terminals": terms,
                        "default": str(g.get("default", "") or "")})
        if out:
            return out
        terms = list(self.compatible_terminals)
        if self.terminal and self.terminal not in terms:
            terms.append(self.terminal)
        return [{"pins": [], "terminals": terms, "default": self.terminal}] \
            if terms else []

    def group_for_pin(self, pin: str) -> dict | None:
        rest = None
        for g in self.groups():
            if str(pin) in g["pins"]:
                return g
            if not g["pins"] and rest is None:
                rest = g
        return rest

    def terminals_for_pin(self, pin: str) -> list[str]:
        g = self.group_for_pin(pin)
        return list(g["terminals"]) if g else []

    def default_terminal_for_pin(self, pin: str) -> str:
        g = self.group_for_pin(pin)
        return g["default"] if g else ""

    def pin_terminal_overrides(self) -> dict[str, str]:
        """Pines cuyo contacto por defecto no es el del conector."""
        out = {}
        for n in self.pins:
            d = self.default_terminal_for_pin(n)
            if d and d != self.terminal:
                out[str(n)] = d
        return out

    def image_abs(self) -> str:
        base = os.path.dirname(self.source_path) if self.source_path else ""
        return resolve_image(self.image, base)

    def instantiate(self, ref: str, x=0.0, y=0.0) -> Connector:
        return Connector(
            ref=ref, sku=self.sku, part_number=self.part_number,
            manufacturer=self.manufacturer, description=self.description,
            color=self.color, image=self.image, library=self.library, x=x, y=y,
            terminal=self.terminal, terminal_desc=self.terminal_desc,
            pins=[Pin(number=n,
                      terminal=self.pin_terminal_overrides().get(str(n), ""))
                  for n in self.pins],
            params=dict(self.params),
        )

    def to_dict(self) -> dict:
        d = {
            "kind": "connector", "sku": self.sku,
            "part_number": self.part_number, "manufacturer": self.manufacturer,
            "description": self.description, "category": self.category,
            "color": self.color, "image": self.image,
            "terminal": self.terminal, "terminal_desc": self.terminal_desc,
            "pins": list(self.pins),
        }
        if self.compatible_terminals:
            d["compatible_terminals"] = list(self.compatible_terminals)
        if self.compatible_backshells:
            d["compatible_backshells"] = list(self.compatible_backshells)
        if self.mating:
            d["mating"] = list(self.mating)
        if self.contact_groups:
            d["contact_groups"] = [dict(g) for g in self.contact_groups]
        for k in ("gender", "shape", "coding", "interface", "coupling"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.params:
            d["params"] = dict(self.params)
        if self.field_labels:
            d["field_labels"] = dict(self.field_labels)
        if self.footprint:
            d["footprint"] = dict(self.footprint)
        if self.body:
            d["body"] = dict(self.body)
        fit = {k: v for k, v in (self.cable_fit or {}).items() if v}
        if fit:
            d["cable_fit"] = fit
        for k in ("url", "family"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        return d

    @classmethod
    def from_dict(cls, d: dict, source_path: str = "") -> "Part":
        return cls(
            part_number=d["part_number"], sku=d.get("sku", ""),
            manufacturer=d.get("manufacturer", ""),
            description=d.get("description", ""),
            category=d.get("category", "General"),
            color=d.get("color", "#37474f"), image=d.get("image", ""),
            terminal=d.get("terminal", ""),
            terminal_desc=d.get("terminal_desc", ""),
            compatible_terminals=list(d.get("compatible_terminals", [])),
            compatible_backshells=[
                str(x) for x in d.get("compatible_backshells", [])
                if str(x).strip()],
            mating=[str(x) for x in d.get("mating", []) if str(x).strip()],
            gender=d.get("gender", ""), shape=d.get("shape", ""),
            coding=d.get("coding", ""),
            interface=str(d.get("interface", "") or "").strip(),
            coupling=str(d.get("coupling", "") or ""),
            contact_groups=[dict(g) for g in d.get("contact_groups", [])
                            if isinstance(g, dict)],
            pins=list(d.get("pins", [])),
            params=dict(d.get("params", {})),
            field_labels=dict(d.get("field_labels", {})),
            footprint=dict(d.get("footprint") or {}),
            body=dict(d.get("body") or {}),
            cable_fit=dict(d.get("cable_fit") or {}),
            url=str(d.get("url", "") or ""),
            family=str(d.get("family", "") or ""),
            source_path=source_path,
        )


def mates_of(part_number: str, libraries) -> list[str]:
    """Parejas de un conector en todas las librerías: primero las
    declaradas a mano (en ambos sentidos), después las de su misma interfaz
    y género opuesto (o las que permite la tabla de interfaces), los de
    cable antes que los de panel."""
    from .compat import Compatibility, is_wall
    out: list[str] = []
    if not part_number:
        return out
    libraries = list(libraries)
    me = None
    for lib in libraries:
        for p in getattr(lib, "connectors", []):
            if p.part_number == part_number:
                cand = list(p.mating)
            elif part_number in (p.mating or []):
                cand = [p.part_number]
            else:
                continue
            if p.part_number == part_number and me is None:
                me = p
            for pn in cand:
                # sin género (Powerpole): puede declararse pareja de sí mismo
                if pn and pn not in out and (
                        pn != part_number or p.part_number == part_number):
                    out.append(pn)
    if me is None:
        me = next((p for lib in libraries
                   for p in getattr(lib, "connectors", [])
                   if p.part_number == part_number), None)
    by_pn = {p.part_number: p for lib in libraries
             for p in getattr(lib, "connectors", [])}
    if me is not None and me.interface:
        comp = Compatibility.from_libraries(libraries)
        for p in by_pn.values():
            if p.part_number not in out and comp.compatible(me, p):
                out.append(p.part_number)
    # las de cable antes que las de panel (la primera es la que se sugiere)
    order = {pn: i for i, pn in enumerate(out)}
    return sorted(out, key=lambda pn: (
        pn in by_pn and is_wall(by_pn[pn]), order[pn]))


@dataclass
class CablePart:
    """Plantilla de cable multiconductor."""

    part_number: str
    sku: str = ""
    manufacturer: str = ""
    description: str = ""
    category: str = "Cables"
    cable_type: str = ""                   # etiqueta legible: "4H 22AWG", "2+2AWG 120OHMS"
    gauge: str = "22"
    conductor_colors: list[str] = field(default_factory=list)
    shield: str = ""                       # "", "foil", "braid", "foil+braid"
    twist: int = 0                         # conductores por grupo trenzado
    od_mm: float = 0.0                     # diámetro exterior (0 = sin dato)
    # cada conductor con su aislamiento (0 = se estima por el calibre)
    core_od_mm: float = 0.0
    image: str = ""
    params: dict = field(default_factory=dict)   # parámetros personalizados
    field_labels: dict = field(default_factory=dict)  # etiquetas renombradas de campos fijos
    source_path: str = ""
    library: str = ""                            # nickname de la librería (se asigna al cargar)

    kind = "cable"

    @property
    def conductor_count(self) -> int:
        return len(self.conductor_colors)

    @property
    def pin_count(self) -> int:           # para mostrar en el arbol
        return len(self.conductor_colors)

    def type_label(self) -> str:
        return self.cable_type.strip() or f"{self.conductor_count}H {self.gauge}AWG"

    def image_abs(self) -> str:
        base = os.path.dirname(self.source_path) if self.source_path else ""
        return resolve_image(self.image, base)

    def instantiate(self, ref: str, length_mm=0.0, x=0.0, y=0.0) -> Cable:
        return Cable(
            ref=ref, sku=self.sku, part_number=self.part_number,
            manufacturer=self.manufacturer, description=self.description,
            cable_type=self.cable_type, gauge=self.gauge,
            conductor_colors=list(self.conductor_colors),
            shield=self.shield, twist=self.twist,
            image=self.image, library=self.library, length_mm=length_mm, x=x, y=y,
            params=dict(self.params),
        )

    def to_dict(self) -> dict:
        d = {
            "kind": "cable", "sku": self.sku,
            "part_number": self.part_number, "manufacturer": self.manufacturer,
            "description": self.description, "category": self.category,
            "cable_type": self.cable_type, "gauge": self.gauge,
            "conductor_colors": list(self.conductor_colors), "image": self.image,
        }
        if self.od_mm:
            d["od_mm"] = self.od_mm
        if self.core_od_mm:
            d["core_od_mm"] = self.core_od_mm
        if self.shield:
            d["shield"] = self.shield
        if self.twist:
            d["twist"] = int(self.twist)
        if self.params:
            d["params"] = dict(self.params)
        if self.field_labels:
            d["field_labels"] = dict(self.field_labels)
        return d

    @classmethod
    def from_dict(cls, d: dict, source_path: str = "") -> "CablePart":
        return cls(
            part_number=d["part_number"], sku=d.get("sku", ""),
            manufacturer=d.get("manufacturer", ""),
            description=d.get("description", ""),
            category=d.get("category", "Cables"),
            cable_type=d.get("cable_type", ""), gauge=d.get("gauge", "22"),
            conductor_colors=list(d.get("conductor_colors", [])),
            shield=str(d.get("shield", "") or ""),
            twist=int(d.get("twist", 0) or 0),
            od_mm=float(d.get("od_mm", 0) or 0),
            core_od_mm=float(d.get("core_od_mm", 0) or 0),
            image=d.get("image", ""),
            params=dict(d.get("params", {})),
            field_labels=dict(d.get("field_labels", {})), source_path=source_path,
        )


@dataclass
class TerminalPart:
    """Plantilla de terminal/contacto crimpado para la libreria."""

    part_number: str
    sku: str = ""
    manufacturer: str = ""
    description: str = ""
    category: str = "Terminales"
    image: str = ""
    orientation: str = "h"    # "h" horizontal | "v" vertical
    # datos físicos para el DRC (ver model/terminals.py)
    term_type: str = ""       # ferrule | ring | fork | pin | blade | contact
    awg_from: str = ""        # rango de calibre admitido (AWG, cualquier orden)
    awg_to: str = ""
    stud: str = ""            # perno para ojo/horquilla, p.ej. "M4"
    wires: int = 1            # hilos por terminal: 1, 2 (doble) o 3 (triple)
    term_color: str = ""      # color del aislante (rojo/azul/amarillo…)
    strip_mm: float = 0.0     # largo de pelado del hilo (0 = sin dato)
    params: dict = field(default_factory=dict)        # parámetros personalizados
    field_labels: dict = field(default_factory=dict)  # etiquetas renombradas de campos fijos
    source_path: str = ""
    library: str = ""                                 # nickname de la librería (se asigna al cargar)

    kind = "terminal"

    @property
    def pin_count(self) -> int:
        return 0

    def image_abs(self) -> str:
        base = os.path.dirname(self.source_path) if self.source_path else ""
        return resolve_image(self.image, base)

    def to_dict(self) -> dict:
        d = {
            "kind": "terminal", "sku": self.sku,
            "part_number": self.part_number, "manufacturer": self.manufacturer,
            "description": self.description, "category": self.category,
            "image": self.image, "orientation": self.orientation,
        }
        for k in ("term_type", "awg_from", "awg_to", "stud", "term_color"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.wires and self.wires != 1:
            d["wires"] = int(self.wires)
        if self.strip_mm:
            d["strip_mm"] = float(self.strip_mm)
        if self.params:
            d["params"] = dict(self.params)
        if self.field_labels:
            d["field_labels"] = dict(self.field_labels)
        return d

    @classmethod
    def from_dict(cls, d: dict, source_path: str = "") -> "TerminalPart":
        return cls(
            part_number=d["part_number"], sku=d.get("sku", ""),
            manufacturer=d.get("manufacturer", ""),
            description=d.get("description", ""),
            category=d.get("category", "Terminales"),
            image=d.get("image", ""),
            orientation=d.get("orientation", "h"),
            term_type=str(d.get("term_type", "") or ""),
            awg_from=str(d.get("awg_from", "") or ""),
            awg_to=str(d.get("awg_to", "") or ""),
            stud=str(d.get("stud", "") or ""),
            wires=_int(d.get("wires", 1), 1),
            term_color=str(d.get("term_color", "") or ""),
            strip_mm=_float(d.get("strip_mm", 0.0)),
            params=dict(d.get("params", {})),
            field_labels=dict(d.get("field_labels", {})),
            source_path=source_path,
        )


@dataclass
class BackshellPart:
    """Pieza que va detrás de un conector aéreo: backshell (para tubo
    corrugado, con o sin alivio de tracción) o capuchón flexible. Un
    adaptador (codo a 90°) no calza en el conector: va en la salida de otro
    backshell, los de ``over``."""

    part_number: str
    sku: str = ""
    manufacturer: str = ""
    description: str = ""
    category: str = "Backshells"
    image: str = ""
    angle: int = 180              # salida del cable: 180 (recta) o 90
    strain_relief: bool = False   # sujeta la chaqueta del cable
    tubing_mm: list = field(default_factory=list)   # tubos que aloja (mm)
    # conectores en que calza; es el dato antiguo: ahora la lista la lleva
    # cada conector (compatible_backshells). Se sigue leyendo.
    fits: list = field(default_factory=list)
    over: list = field(default_factory=list)        # backshells en que se monta
    params: dict = field(default_factory=dict)
    body: dict = field(default_factory=dict)
    url: str = ""
    family: str = ""
    source_path: str = ""
    library: str = ""

    kind = "backshell"

    @property
    def is_adapter(self) -> bool:
        return bool(self.over)

    @property
    def pin_count(self) -> int:
        return 0

    def image_abs(self) -> str:
        base = os.path.dirname(self.source_path) if self.source_path else ""
        return resolve_image(self.image, base)

    def to_dict(self) -> dict:
        d = {"kind": self.kind, "sku": self.sku,
             "part_number": self.part_number,
             "manufacturer": self.manufacturer,
             "description": self.description, "category": self.category,
             "image": self.image, "angle": int(self.angle),
             "strain_relief": bool(self.strain_relief),
             "tubing_mm": list(self.tubing_mm)}
        for k in ("fits", "over", "params", "body", "url", "family"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        return d

    @classmethod
    def from_dict(cls, d: dict, source_path: str = "") -> "BackshellPart":
        return cls(
            part_number=d["part_number"], sku=d.get("sku", ""),
            manufacturer=d.get("manufacturer", ""),
            description=d.get("description", ""),
            category=d.get("category", "Backshells"),
            image=d.get("image", ""), angle=_int(d.get("angle", 180), 180),
            strain_relief=bool(d.get("strain_relief", False)),
            tubing_mm=[_float(x) for x in d.get("tubing_mm") or []],
            fits=[str(x) for x in d.get("fits") or [] if str(x).strip()],
            over=[str(x) for x in d.get("over") or [] if str(x).strip()],
            params=dict(d.get("params") or {}),
            body=dict(d.get("body") or {}),
            url=str(d.get("url", "") or ""),
            family=str(d.get("family", "") or ""), source_path=source_path)


def backshells_for(part_number: str, libraries) -> list[BackshellPart]:
    """Backshells y capuchones que calzan en ese conector: los de su lista
    en la librería y, de librerías antiguas, los que lo nombran en ``fits``."""
    own: list[str] = []
    for lib in libraries:
        for c in getattr(lib, "connectors", []):
            if c.part_number == part_number:
                own += [b for b in c.compatible_backshells if b not in own]
    found = {b.part_number: b for b in _backshells_where(
        lambda b: b.part_number in own or part_number in b.fits, libraries)}
    return [found[pn] for pn in own if pn in found] + [
        b for pn, b in found.items() if pn not in own]


def connectors_for_backshell(backshell: str, libraries) -> list[str]:
    """Conectores en que calza ese backshell (o, si es un adaptador, los
    backshells sobre los que se monta)."""
    out: list[str] = []
    for lib in libraries:
        for b in getattr(lib, "backshells", []):
            if b.part_number == backshell:
                out += [x for x in b.fits + b.over if x not in out]
        for c in getattr(lib, "connectors", []):
            if backshell in c.compatible_backshells \
                    and c.part_number not in out:
                out.append(c.part_number)
    return out


def adapters_for(backshell: str, libraries) -> list[BackshellPart]:
    """Adaptadores que se montan en la salida de ese backshell."""
    return _backshells_where(lambda b: backshell in b.over, libraries)


def _backshells_where(test, libraries) -> list[BackshellPart]:
    seen, out = set(), []
    for lib in libraries:
        for b in getattr(lib, "backshells", []):
            if test(b) and b.part_number not in seen:
                seen.add(b.part_number)
                out.append(b)
    return out


# lados de un gabinete por donde pueden salir cables
ENCLOSURE_SIDES = ("top", "bottom", "left", "right")


@dataclass
class EnclosurePart:
    """Gabinete o caja de la librería: medidas exteriores y de la plancha
    de montaje (mm), dibujo frontal (SVG, p. ej. hecho en Inkscape) y las
    salidas de cable: en qué lado y a cuántos mm del inicio de ese lado
    (desde la izquierda en arriba/abajo, desde arriba en los costados)."""

    part_number: str
    sku: str = ""
    manufacturer: str = ""
    description: str = ""
    category: str = "Gabinetes"
    image: str = ""            # SVG/PNG frontal, relativo a la librería
    width: float = 0.0         # exterior, mm
    height: float = 0.0
    depth: float = 0.0
    plate_w: float = 0.0       # plancha de montaje, mm
    plate_h: float = 0.0
    # [{"name": "PG1", "kind": "gland"|"bulkhead", "part_number": "PG13.5",
    #   "side": "bottom", "pos": 60.0}]
    ports: list = field(default_factory=list)
    params: dict = field(default_factory=dict)
    field_labels: dict = field(default_factory=dict)
    source_path: str = ""
    library: str = ""

    kind = "enclosure"

    @property
    def pin_count(self) -> int:
        return 0

    def label(self) -> str:
        return self.description or self.part_number

    def image_abs(self) -> str:
        base = os.path.dirname(self.source_path) if self.source_path else ""
        return resolve_image(self.image, base)

    def side_length(self, side: str) -> float:
        return self.width if side in ("top", "bottom") else self.height

    def to_dict(self) -> dict:
        d = {"kind": self.kind, "sku": self.sku,
             "part_number": self.part_number,
             "manufacturer": self.manufacturer,
             "description": self.description, "category": self.category,
             "image": self.image, "width": self.width, "height": self.height,
             "depth": self.depth, "plate_w": self.plate_w,
             "plate_h": self.plate_h,
             "ports": [dict(p) for p in self.ports]}
        if self.params:
            d["params"] = dict(self.params)
        if self.field_labels:
            d["field_labels"] = dict(self.field_labels)
        return d

    @classmethod
    def from_dict(cls, d: dict, source_path: str = "") -> "EnclosurePart":
        def num(k):
            try:
                return float(d.get(k, 0) or 0)
            except (TypeError, ValueError):
                return 0.0
        ports = []
        for p in d.get("ports", []) or []:
            if not isinstance(p, dict):
                continue
            side = p.get("side", "bottom")
            try:
                pos = float(p.get("pos", 0) or 0)
            except (TypeError, ValueError):
                pos = 0.0
            ports.append({"name": str(p.get("name", "") or ""),
                          "kind": p.get("kind", "gland") or "gland",
                          "part_number": str(p.get("part_number", "") or ""),
                          "side": side if side in ENCLOSURE_SIDES
                          else "bottom",
                          "pos": pos})
        return cls(part_number=d["part_number"], sku=d.get("sku", ""),
                   manufacturer=d.get("manufacturer", ""),
                   description=d.get("description", ""),
                   category=d.get("category", cls.category),
                   image=d.get("image", ""), width=num("width"),
                   height=num("height"), depth=num("depth"),
                   plate_w=num("plate_w"), plate_h=num("plate_h"),
                   ports=ports, params=dict(d.get("params", {})),
                   field_labels=dict(d.get("field_labels", {})),
                   source_path=source_path)


@dataclass
class DevicePart(EnclosurePart):
    """Equipo de campo de la librería (un controlador, un sensor…): medidas
    de su cuerpo en mm, su imagen y sus conectores en el borde.
    ``part_number`` de cada puerto es el conector del equipo."""

    category: str = "Equipos de campo"
    # parte de la imagen que es el cuerpo: fracciones (x, y, ancho, alto)
    crop: list = field(default_factory=list)

    kind = "fielddevice"

    def to_dict(self) -> dict:
        d = super().to_dict()
        for k in ("plate_w", "plate_h"):
            d.pop(k, None)
        if self.crop:
            d["crop"] = [round(float(v), 5) for v in self.crop]
        return d

    @classmethod
    def from_dict(cls, d: dict, source_path: str = "") -> "DevicePart":
        e = super().from_dict(d, source_path)
        crop = d.get("crop")
        e.crop = list(crop) if isinstance(crop, (list, tuple)) \
            and len(crop) == 4 else []
        for p in e.ports:
            p["kind"] = "connector"
        return e


def _int(v, default: int) -> int:
    try:
        return max(1, int(v))
    except (TypeError, ValueError):
        return default


def _float(v) -> float:
    try:
        return max(0.0, float(v or 0))
    except (TypeError, ValueError):
        return 0.0


def _json_files(directory: str) -> list[str]:
    """JSON de la librería: los de la raíz y los de sus subcarpetas
    (connectors/, enclosures/…), sin entrar en images/ ni ocultas."""
    out = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs
                         if not d.startswith(".") and d != "images")
        out += [os.path.join(root, fn) for fn in sorted(files)
                if fn.endswith(".json") and fn != LIBRARY_INFO_FILE]
    return out


LIBRARY_INFO_FILE = "library.json"


# ===================================================================
#  Libreria (carpeta de componentes)
# ===================================================================
class ComponentLibrary:
    def __init__(self, directory: str, name: str = "") -> None:
        self.directory = directory
        self.name = name or os.path.basename(directory.rstrip("/")) or "Librería"
        self.connectors: list[Part] = []
        self.cables: list[CablePart] = []
        self.terminals: list[TerminalPart] = []
        self.enclosures: list[EnclosurePart] = []
        self.devices: list[DevicePart] = []
        self.backshells: list[BackshellPart] = []
        # tabla de interfaces de la librería (excepciones de compatibilidad)
        self.interface_rules: list = []

    # ----- acceso -----------------------------------------------------
    def __len__(self) -> int:
        return (len(self.connectors) + len(self.cables) + len(self.terminals)
                + len(self.enclosures) + len(self.devices)
                + len(self.backshells))

    def find_connector(self, part_number: str) -> Part | None:
        return next((p for p in self.connectors
                     if p.part_number == part_number), None)

    def find_terminal(self, part_number: str) -> TerminalPart | None:
        return next((t for t in self.terminals
                     if t.part_number == part_number), None)

    def find_cable(self, part_number: str) -> CablePart | None:
        return next((c for c in self.cables
                     if c.part_number == part_number), None)

    def find_enclosure(self, part_number: str) -> EnclosurePart | None:
        return next((e for e in self.enclosures
                     if e.part_number == part_number), None)

    def find_device(self, part_number: str) -> DevicePart | None:
        return next((e for e in self.devices
                     if e.part_number == part_number), None)

    def find_backshell(self, part_number: str) -> BackshellPart | None:
        return next((b for b in self.backshells
                     if b.part_number == part_number), None)

    def connectors_by_category(self) -> dict[str, list[Part]]:
        out: dict[str, list[Part]] = {}
        for p in sorted(self.connectors, key=lambda x: x.part_number):
            out.setdefault(p.category, []).append(p)
        return out

    def all_parts(self) -> list:
        return (list(self.connectors) + list(self.cables)
                + list(self.terminals) + list(self.enclosures)
                + list(self.devices) + list(self.backshells))

    def find_part(self, kind: str, part_number: str):
        if kind == "connector":
            return self.find_connector(part_number)
        if kind == "cable":
            return self.find_cable(part_number)
        if kind == "enclosure":
            return self.find_enclosure(part_number)
        if kind == "fielddevice":
            return self.find_device(part_number)
        if kind == "backshell":
            return self.find_backshell(part_number)
        return self.find_terminal(part_number)

    # ----- imagenes internas -----------------------------------------
    def import_image(self, src_path: str) -> str:
        """Copia una imagen externa dentro de ``<dir>/images`` y devuelve la
        ruta *relativa* a la libreria (para guardarla en el JSON)."""
        if not src_path:
            return ""
        # ya es interna (relativa a esta libreria): no recopiar
        if not os.path.isabs(src_path):
            return src_path
        base = os.path.abspath(self.directory)
        ap = os.path.abspath(src_path)
        if ap.startswith(base + os.sep):
            return os.path.relpath(ap, base)
        img_dir = os.path.join(self.directory, "images")
        os.makedirs(img_dir, exist_ok=True)
        ext = os.path.splitext(src_path)[1].lower() or ".png"
        name = f"{slug(os.path.splitext(os.path.basename(src_path))[0])}-{uuid.uuid4().hex[:6]}{ext}"
        dst = os.path.join(img_dir, name)
        shutil.copyfile(src_path, dst)
        return os.path.join("images", name)

    # ----- carga / guardado ------------------------------------------
    @classmethod
    def load(cls, directory: str, name: str = "") -> "ComponentLibrary":
        lib = cls(directory, name)
        if not os.path.isdir(directory):
            return lib
        for path in _json_files(directory):
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                continue
            if d.get("kind") == "cable" or "conductor_colors" in d:
                comp = CablePart.from_dict(d, path)
                lib.cables.append(comp)
            elif d.get("kind") == "terminal":
                comp = TerminalPart.from_dict(d, path)
                lib.terminals.append(comp)
            elif d.get("kind") == "enclosure":
                try:
                    comp = EnclosurePart.from_dict(d, path)
                except (KeyError, TypeError):
                    continue
                lib.enclosures.append(comp)
            elif d.get("kind") == "fielddevice":
                try:
                    comp = DevicePart.from_dict(d, path)
                except (KeyError, TypeError):
                    continue
                lib.devices.append(comp)
            elif d.get("kind") == "backshell":
                comp = BackshellPart.from_dict(d, path)
                lib.backshells.append(comp)
            elif d.get("kind") in ("library", "interfaces"):
                continue
            else:
                comp = Part.from_dict(d, path)
                lib.connectors.append(comp)
            comp.library = lib.name      # nickname de origen (para resolver imágenes)
        from .compat import load_rules
        lib.interface_rules = load_rules(directory)
        return lib

    @classmethod
    def load_builtin(cls) -> "ComponentLibrary":
        return cls.load(_BUILTIN_DIR, name=BUILTIN_CONNECTORS)

    @classmethod
    def load_builtins(cls) -> list["ComponentLibrary"]:
        """Todas las librerías de fábrica: Genéricos, Cables, Terminales,
        Equipos de tablero y las de conectores comerciales."""
        libs = [cls.load_builtin()]
        for nick, sub in _EXTRA_BUILTINS:
            d = os.path.join(_DATA_DIR, sub)
            if os.path.isdir(d):
                libs.append(cls.load(d, name=nick))
        return libs

    @staticmethod
    def builtin_names() -> set[str]:
        return ({BUILTIN_CONNECTORS} | {n for n, _ in _EXTRA_BUILTINS}
                | set(LEGACY_LIBRARY_NAMES))

    def _path_for(self, comp) -> str:
        base = slug(comp.sku or comp.part_number)
        return os.path.join(self.directory, f"{comp.kind}_{base}.json")

    def save_component(self, comp) -> str:
        """Escribe (o reescribe) el archivo individual del componente."""
        os.makedirs(self.directory, exist_ok=True)
        comp.library = self.name     # asegura el nickname para instanciar al vuelo
        path = comp.source_path or self._path_for(comp)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(comp.to_dict(), f, indent=2, ensure_ascii=False)
        comp.source_path = path
        return path

    def add_connector(self, part: Part) -> None:
        existing = self.find_connector(part.part_number)
        if existing:
            part.source_path = existing.source_path
            self.connectors[self.connectors.index(existing)] = part
        else:
            self.connectors.append(part)
        self.save_component(part)

    def add_cable(self, cp: CablePart) -> None:
        existing = self.find_cable(cp.part_number)
        if existing:
            cp.source_path = existing.source_path
            self.cables[self.cables.index(existing)] = cp
        else:
            self.cables.append(cp)
        self.save_component(cp)

    def add_enclosure(self, ep: EnclosurePart) -> None:
        existing = self.find_enclosure(ep.part_number)
        if existing:
            ep.source_path = existing.source_path
            self.enclosures[self.enclosures.index(existing)] = ep
        else:
            self.enclosures.append(ep)
        self.save_component(ep)

    def add_device(self, dp: DevicePart) -> None:
        existing = self.find_device(dp.part_number)
        if existing:
            dp.source_path = existing.source_path
            self.devices[self.devices.index(existing)] = dp
        else:
            self.devices.append(dp)
        self.save_component(dp)

    def add_terminal(self, tp: TerminalPart) -> None:
        existing = self.find_terminal(tp.part_number)
        if existing:
            tp.source_path = existing.source_path
            self.terminals[self.terminals.index(existing)] = tp
        else:
            self.terminals.append(tp)
        self.save_component(tp)

    def add_backshell(self, bp: BackshellPart) -> None:
        existing = self.find_backshell(bp.part_number)
        if existing:
            bp.source_path = existing.source_path
            self.backshells[self.backshells.index(existing)] = bp
        else:
            self.backshells.append(bp)
        self.save_component(bp)

    def remove_component(self, comp) -> None:
        """Quita el componente de la libreria y borra su archivo JSON."""
        if comp in self.connectors:
            self.connectors.remove(comp)
        elif comp in self.cables:
            self.cables.remove(comp)
        elif comp in self.terminals:
            self.terminals.remove(comp)
        elif comp in self.enclosures:
            self.enclosures.remove(comp)
        elif comp in self.devices:
            self.devices.remove(comp)
        elif comp in self.backshells:
            self.backshells.remove(comp)
        if comp.source_path and os.path.exists(comp.source_path):
            try:
                os.remove(comp.source_path)
            except OSError:
                pass

    def update_component(self, old_comp, new_comp) -> None:
        """Reemplaza ``old_comp`` por ``new_comp`` (modo edicion).

        Si el archivo destino cambia (porque cambio el SKU/part number que da
        nombre al JSON), borra el archivo viejo para no dejar huerfanos.
        """
        new_comp.source_path = old_comp.source_path or self._path_for(new_comp)
        target = self._path_for(new_comp)
        old_path = old_comp.source_path
        # si el nombre de archivo deberia cambiar, migramos a la nueva ruta
        if old_path and os.path.abspath(old_path) != os.path.abspath(target):
            new_comp.source_path = target
            if os.path.exists(old_path):
                try:
                    os.remove(old_path)
                except OSError:
                    pass
        lst = {"connector": self.connectors,
               "cable": self.cables,
               "terminal": self.terminals,
               "enclosure": self.enclosures,
               "fielddevice": self.devices,
               "backshell": self.backshells}[new_comp.kind]
        if old_comp in lst:
            lst[lst.index(old_comp)] = new_comp
        else:
            lst.append(new_comp)
        self.save_component(new_comp)

    def update_connector_image(self, part_number: str, image: str) -> Part | None:
        """Cambia la imagen de un conector y la guarda de forma permanente."""
        p = self.find_connector(part_number)
        if p:
            p.image = image
            self.save_component(p)
        return p

    def update_cable_image(self, part_number: str, image: str) -> CablePart | None:
        c = self.find_cable(part_number)
        if c:
            c.image = image
            self.save_component(c)
        return c


# ===================================================================
#  Raiz de librerias estilo KiCad
# ===================================================================
def ensure_libraries_root() -> str:
    """Crea (si falta) la carpeta raiz ``librerias/`` y devuelve su ruta."""
    os.makedirs(LIBRARIES_ROOT, exist_ok=True)
    return LIBRARIES_ROOT


def discover_libraries(root: str | None = None) -> list["ComponentLibrary"]:
    """Carga cada subcarpeta de la raiz como una libreria independiente.

    Para compartir una libreria basta copiar su carpeta dentro de
    ``librerias/``; al arrancar se detecta automaticamente.
    """
    root = root or LIBRARIES_ROOT
    libs: list[ComponentLibrary] = []
    if not os.path.isdir(root):
        return libs
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if os.path.isdir(path) and not name.startswith("."):
            libs.append(ComponentLibrary.load(path, name=name))
    return libs


# ===================================================================
#  Librería de ensamblajes (cable assemblies reutilizables)
# ===================================================================
# Carpeta con ensamblajes ya armados; cada archivo JSON es un Harness que se
# puede insertar en cualquier proyecto.
ASSEMBLIES_ROOT = os.path.join(_PROJECT_ROOT, "ensamblajes")


def ensure_assemblies_root() -> str:
    os.makedirs(ASSEMBLIES_ROOT, exist_ok=True)
    return ASSEMBLIES_ROOT


# ---- recuperación ante cuelgues (autoguardado) --------------------------
# Un JSON autocontenido con el proyecto completo. Mientras este archivo exista
# significa que la sesión anterior NO se cerró de forma limpia (posible cuelgue)
# y por tanto hay progreso que ofrecer para recuperar.
RECOVERY_FILE = os.path.join(_PROJECT_ROOT, "recuperacion.wfbak")


def recovery_file_path() -> str:
    """Ruta del archivo de autoguardado/recuperación."""
    return RECOVERY_FILE


def discover_assemblies(root: str | None = None) -> list[tuple[str, str]]:
    """Lista los ensamblajes guardados como ``(nombre, ruta)``."""
    root = root or ASSEMBLIES_ROOT
    out: list[tuple[str, str]] = []
    if not os.path.isdir(root):
        return out
    for fn in sorted(os.listdir(root)):
        if fn.endswith(".json"):
            out.append((os.path.splitext(fn)[0], os.path.join(root, fn)))
    return out


def assembly_path_for(name: str, root: str | None = None) -> str:
    root = ensure_assemblies_root() if root is None else root
    return os.path.join(root, f"{slug(name)}.json")


def import_library_folder(src_dir: str, root: str | None = None) -> "ComponentLibrary":
    """Copia una carpeta de libreria externa dentro de ``librerias/``."""
    root = ensure_libraries_root() if root is None else root
    name = os.path.basename(src_dir.rstrip("/\\")) or "libreria"
    dst = os.path.join(root, name)
    n = 2
    while os.path.exists(dst):
        dst = os.path.join(root, f"{name}-{n}")
        n += 1
    shutil.copytree(src_dir, dst)
    return ComponentLibrary.load(dst, name=os.path.basename(dst))


# ===================================================================
#  Tabla de librerías estilo KiCad (nickname -> ruta)
# ===================================================================
# Archivo ``librerias.tbl`` (JSON) que mapea un APODO (nickname) explícito a una
# ruta. Existe a dos niveles: GLOBAL (junto a ``librerias/``) y POR PROYECTO
# (dentro de la carpeta del proyecto). Permite que una librería viva en
# CUALQUIER carpeta —con cualquier nombre— y se referencie por su apodo, así un
# proyecto copiado a otra PC se resuelve aunque allí la carpeta tenga otro
# nombre o esté en otra ruta. Soporta variables: ``${PROJ}`` (carpeta del
# proyecto), ``${LIBS}`` (raíz de librerías) y ``~`` (home); las rutas relativas
# se anclan a la ubicación del propio .tbl (o a la carpeta del proyecto).
LIBRARY_TABLE_NAME = "librerias.tbl"


def resolve_table_path(path: str, base_dir: str = "", project_dir: str = "") -> str:
    """Resuelve la ruta de una entrada de tabla a ruta absoluta normalizada."""
    if not path:
        return ""
    s = path
    home = os.path.expanduser("~")
    for token, value in (("${PROJ}", project_dir), ("${LIBS}", LIBRARIES_ROOT),
                         ("${HOME}", home)):
        if value:
            s = s.replace(token, value)
    s = os.path.expanduser(s)
    if not os.path.isabs(s):
        anchor = base_dir or project_dir
        if anchor:
            s = os.path.join(anchor, s)
    return os.path.normpath(s)


def portable_table_path(abs_path: str, project_dir: str = "",
                        libs_root: str | None = None) -> str:
    """Convierte una ruta absoluta a una forma PORTABLE para guardar en la
    tabla: ``${PROJ}/…`` si cuelga del proyecto, ``${LIBS}/…`` si cuelga de la
    raíz de librerías; si no, la ruta absoluta tal cual."""
    libs_root = libs_root if libs_root is not None else LIBRARIES_ROOT
    ap = os.path.abspath(abs_path)
    if project_dir:
        pj = os.path.abspath(project_dir)
        if ap == pj or ap.startswith(pj + os.sep):
            rel = os.path.relpath(ap, pj).replace(os.sep, "/")
            return "${PROJ}/" + rel if rel != "." else "${PROJ}"
    lr = os.path.abspath(libs_root)
    if ap == lr or ap.startswith(lr + os.sep):
        rel = os.path.relpath(ap, lr).replace(os.sep, "/")
        return "${LIBS}/" + rel if rel != "." else "${LIBS}"
    return ap


@dataclass
class LibraryEntry:
    nickname: str
    path: str          # puede contener ${PROJ}/${LIBS}/~ o ser relativa

    def to_dict(self) -> dict:
        return {"nickname": self.nickname, "path": self.path}

    @classmethod
    def from_dict(cls, d: dict) -> "LibraryEntry":
        return cls(nickname=d.get("nickname", ""), path=d.get("path", ""))


class LibraryTable:
    """Tabla de librerías: lista ordenada de ``LibraryEntry`` (apodo -> ruta)."""

    def __init__(self, entries: list[LibraryEntry] | None = None,
                 source_path: str = "") -> None:
        self.entries: list[LibraryEntry] = entries or []
        self.source_path = source_path

    # ----- carga / guardado ------------------------------------------
    @classmethod
    def load(cls, path: str) -> "LibraryTable":
        t = cls(source_path=path)
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
                t.entries = [LibraryEntry.from_dict(e)
                             for e in d.get("libraries", [])]
            except Exception:
                pass
        return t

    def save(self, path: str | None = None) -> str:
        path = path or self.source_path
        if not path:
            raise ValueError("LibraryTable.save necesita una ruta")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 1,
                       "libraries": [e.to_dict() for e in self.entries]},
                      f, indent=2, ensure_ascii=False)
        self.source_path = path
        return path

    # ----- edición ----------------------------------------------------
    def find(self, nickname: str) -> LibraryEntry | None:
        return next((e for e in self.entries if e.nickname == nickname), None)

    def add(self, nickname: str, path: str) -> None:
        """Agrega o REEMPLAZA la entrada con ese apodo."""
        e = self.find(nickname)
        if e:
            e.path = path
        else:
            self.entries.append(LibraryEntry(nickname, path))

    def remove(self, nickname: str) -> None:
        self.entries = [e for e in self.entries if e.nickname != nickname]

    # ----- resolución -------------------------------------------------
    def resolved(self, project_dir: str = "") -> list[tuple[str, str]]:
        """Lista ``(apodo, carpeta_absoluta)`` resolviendo variables/relativas."""
        base = os.path.dirname(self.source_path) if self.source_path else ""
        out: list[tuple[str, str]] = []
        for e in self.entries:
            if not e.nickname:
                continue
            out.append((e.nickname,
                        resolve_table_path(e.path, base_dir=base,
                                           project_dir=project_dir)))
        return out


def global_table_path() -> str:
    return os.path.join(_PROJECT_ROOT, LIBRARY_TABLE_NAME)


def project_table_path(project_dir: str) -> str:
    return os.path.join(project_dir, LIBRARY_TABLE_NAME) if project_dir else ""


def load_global_table() -> "LibraryTable":
    return LibraryTable.load(global_table_path())


def load_project_table(project_dir: str) -> "LibraryTable":
    if not project_dir:
        return LibraryTable()
    return LibraryTable.load(project_table_path(project_dir))
