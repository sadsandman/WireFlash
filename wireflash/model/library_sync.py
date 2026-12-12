"""Sincronización entre las instancias de un proyecto y sus librerías.

Las instancias (conectores y cables colocados) guardan el número de parte y
el nickname de la librería; el catálogo (descripción, imagen, pines,
colores…) vive en la librería. Aquí está la lógica para volcar ese catálogo
a las instancias, sin Qt: la ventana solo decide cuándo llamarla y qué
mostrar después.

Dos intensidades:

* ``hydrate_*``: al abrir un archivo «slim». Rellena el catálogo pero no toca
  la topología (pines y conductores guardados mandan).
* ``apply_part`` / ``update_assemblies``: «Actualizar desde librerías».
  También resincroniza pines y colores; las conexiones que queden huérfanas
  se limpian.
"""

from __future__ import annotations

from .configs import all_items
from .library import LEGACY_LIBRARY_NAMES
from .system import is_placeholder

_POOLS = (("connector", "connectors"), ("cable", "cables"))


def find_part_for(libraries, kind: str, library: str, part_number: str):
    """El Part de catálogo de una instancia. Prioriza la librería con ese
    nickname; si no está, cualquier librería con ese número de parte (para
    instancias antiguas sin nickname)."""
    # apodos antiguos: "Gabinete" → "Equipos de tablero"; "Estándar" se
    # repartió por tipo y se resuelve por número de parte
    library = LEGACY_LIBRARY_NAMES.get(library, library)
    if library:
        for lib in libraries:
            if lib.name == library:
                p = lib.find_part(kind, part_number)
                if p is not None:
                    return p
    for lib in libraries:
        p = lib.find_part(kind, part_number)
        if p is not None:
            return p
    return None


def _catalog(inst, part) -> None:
    inst.sku = part.sku
    inst.manufacturer = part.manufacturer
    inst.description = part.description
    inst.image = part.image          # relativa a la librería (portable)
    # los params de librería son la base; los valores por instancia
    # (p.ej. campos generales del proyecto) NUNCA se pisan
    inst.params = {**dict(getattr(part, "params", {})),
                   **(inst.params or {})}
    if part.kind == "connector":
        inst.color = part.color
        inst.terminal = part.terminal
        inst.terminal_desc = part.terminal_desc


def apply_part(inst, part) -> None:
    """Vuelca el catálogo de un Part a una instancia. Respeta los datos
    propios de la instancia (ref, posición, longitud, nombres de pin)."""
    _catalog(inst, part)
    inst.part_number = part.part_number
    inst.library = getattr(part, "library", "")
    if part.kind == "connector":
        # resincroniza cantidad y numeración de pines (conserva los ids, así
        # no se rompen las conexiones cuyo índice siga existiendo). El
        # auxiliar no: tiene tantos pines como conductores le llegan.
        if not is_placeholder(inst.part_number):
            inst.resync_pins(list(part.pins))
            # pines con otro contacto que el del conector (grupos)
            over = part.pin_terminal_overrides() \
                if hasattr(part, "pin_terminal_overrides") else {}
            for pin in inst.pins:
                if not pin.terminal.strip() and str(pin.number) in over:
                    pin.terminal = over[str(pin.number)]
    elif part.kind == "cable":
        inst.cable_type = part.cable_type
        inst.gauge = part.gauge
        inst.conductor_colors = list(part.conductor_colors)
    elif part.kind == "terminal":
        inst.orientation = part.orientation


def hydrate_instance(inst, part) -> None:
    """Rellena el catálogo SIN tocar la topología: pines y conductores
    guardados mandan (las conexiones dependen de ellos)."""
    _catalog(inst, part)
    if part.kind == "cable":
        inst.cable_type = part.cable_type
        inst.gauge = part.gauge
        # los colores solo se refrescan si la cantidad coincide
        if len(part.conductor_colors) == len(inst.conductor_colors):
            inst.conductor_colors = list(part.conductor_colors)


def _instances(h, with_suppressed: bool):
    for kind, attr in _POOLS:
        insts = all_items(h, attr) if with_suppressed else getattr(h, attr)
        for inst in insts:
            if inst.part_number:
                yield kind, inst


def hydrate_assemblies(assemblies, libraries) -> set[str]:
    """Rehidrata el catálogo de los ensamblajes dados (los archivos van
    «slim»). Devuelve los números de parte que no se encontraron."""
    missing: set[str] = set()
    for h in assemblies:
        for kind, inst in _instances(h, with_suppressed=False):
            part = find_part_for(libraries, kind,
                                 getattr(inst, "library", ""),
                                 inst.part_number)
            if part is None:
                missing.add(inst.part_number)
            else:
                hydrate_instance(inst, part)
    return missing


def update_assemblies(assemblies, libraries) -> tuple[int, set[str]]:
    """«Actualizar desde librerías» para los ensamblajes: también las piezas
    suprimidas en la configuración activa. Devuelve (actualizadas,
    números de parte que faltan)."""
    updated = 0
    missing: set[str] = set()
    for h in assemblies:
        for kind, inst in _instances(h, with_suppressed=True):
            part = find_part_for(libraries, kind,
                                 getattr(inst, "library", ""),
                                 inst.part_number)
            if part is None:
                missing.add(inst.part_number)
                continue
            apply_part(inst, part)
            updated += 1
        h.prune_orphan_wires()   # conexiones rotas por cambios de pines
    return updated, missing


def propagate_part(harness, part, old_pn: str) -> int:
    """Tras editar un Part: lo vuelca a las instancias del ensamblaje que
    tenían el número de parte anterior. Devuelve cuántas cambió."""
    if part is None:
        return 0
    pool = harness.connectors if part.kind == "connector" else harness.cables
    count = 0
    for inst in pool:
        if inst.part_number == old_pn:
            apply_part(inst, part)
            count += 1
    if count:
        harness.prune_orphan_wires()   # por si cambió la cantidad de pines
    return count
