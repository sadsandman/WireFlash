"""Operaciones de edición del modo Instalación que no dependen de la vista.

* Conectores de pared: en qué pared y a qué altura va un conector soltado
  cerca del borde del gabinete, sin tapar las salidas que ya hay.
* Copiar y pegar equipos, rieles, hilos y puentes de una plancha, con ids y
  referencias nuevas.

El widget solo convierte la posición del ratón, refresca la escena y avisa.
"""

from __future__ import annotations

import copy
import uuid

from .install import (Panel, PanelDevice, PanelJumper, PanelWire, Rail,
                      enclosure_frame)
from .system import (BLOCK_ENCLOSURE, PORT_BULKHEAD, port_fraction,
                     sync_panel_connectors)

PASTE_OFFSET = 20.0


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


# ===================================================================
#  conectores de pared
# ===================================================================
def free_slot(t: float, taken: list, gap: float = 0.09) -> float:
    """Posición libre (0…1) más cercana a ``t`` que quede a ``gap`` de las
    ocupadas."""
    for k in range(0, 23):
        for cand in ((t,) if k == 0 else (t + k * gap / 2, t - k * gap / 2)):
            if 0.04 <= cand <= 0.96 and all(abs(cand - o) >= gap
                                            for o in taken):
                return cand
    return t


def enclosure_block(project, panel: Panel):
    """El bloque de Sistema del gabinete de esta plancha (o None)."""
    design = getattr(project, "system", None)
    return next((b for b in (design.blocks if design else [])
                 if b.kind == BLOCK_ENCLOSURE and b.panel_id == panel.id),
                None)


def is_wall_part(part) -> bool:
    fp = getattr(part, "footprint", None) or {}
    return isinstance(fp, dict) and fp.get("mount") == "wall"


def nearest_wall(panel: Panel, x: float, y: float) -> tuple[str, float]:
    """(lado, fracción 0…1 a lo largo de ese lado) más cercanos a (x, y)."""
    x0, y0, x1, y1 = enclosure_frame(panel)
    dist = {"left": abs(x - x0), "right": abs(x1 - x),
            "top": abs(y - y0), "bottom": abs(y1 - y)}
    side = min(dist, key=dist.get)
    if side in ("top", "bottom"):
        return side, (x - x0) / (x1 - x0)
    return side, (y - y0) / (y1 - y0)


def place_wall_port(project, panel: Panel, part, x: float, y: float,
                    find_part):
    """Agrega ``part`` como salida del gabinete en la pared más cercana a
    (x, y), si corresponde: un conector de pared, o cualquiera soltado fuera
    de la plancha. Devuelve ``(bloque, puerto)`` o None si no aplica.

    Las demás salidas de ese lado quedan fijas donde están y la nueva se
    corre al hueco libre más cercano."""
    block = enclosure_block(project, panel)
    if block is None:
        return None
    on_plate = 0 <= x <= panel.width and 0 <= y <= panel.height
    if not is_wall_part(part) and on_plate:
        return None
    side, frac = nearest_wall(panel, x, y)
    taken = []
    for p in block.ports:
        if p.side == side:
            p.pos = round(port_fraction(block, p), 3)
            taken.append(p.pos)
    frac = free_slot(max(0.04, min(0.96, frac)), taken)
    port = block.add_port(PORT_BULKHEAD, part.part_number, side)
    port.pos = round(frac, 3)
    mates = list(getattr(part, "mating", []) or [])
    port.mate = mates[0] if mates else ""
    sync_panel_connectors(project, find_part)
    return block, port


# ===================================================================
#  copiar / pegar
# ===================================================================
def ref_prefix(ref: str) -> str:
    """Prefijo de letras de una referencia: "X12" -> "X"."""
    out = ""
    for ch in ref:
        if ch.isdigit():
            break
        out += ch
    return out or "A"


def copy_items(panel: Panel, objects) -> dict | None:
    """Portapapeles con los equipos y rieles elegidos, más los hilos y
    puentes cuyos extremos están todos entre esos equipos."""
    devs = [o for o in objects if isinstance(o, PanelDevice)]
    rails = [o for o in objects if isinstance(o, Rail)]
    if not (devs or rails):
        return None
    ids = {d.id for d in devs}
    wires = [w for w in panel.wires
             if w.a.device in ids and w.b.device in ids]
    jumpers = [j for j in panel.jumpers
               if all(pr.device in ids for pr in j.pads)]
    return {"devices": [d.to_dict() for d in devs],
            "wires": [w.to_dict() for w in wires],
            "jumpers": [j.to_dict() for j in jumpers],
            "rails": [r.to_dict() for r in rails]}


def clip_count(clip: dict) -> int:
    return len(clip.get("devices", [])) + len(clip.get("rails", []))


def paste_items(panel: Panel, clip: dict,
                offset: float = PASTE_OFFSET) -> list[str]:
    """Pega el portapapeles corrido ``offset``: ids nuevos, referencias
    siguientes y sin paso ni vínculo con el diagrama. Devuelve los ids
    nuevos (para seleccionarlos)."""
    idmap: dict = {}
    new_ids: list[str] = []
    for dd in clip.get("devices", []):
        d = PanelDevice.from_dict(copy.deepcopy(dd))
        old = d.id
        d.id = _new_id()
        idmap[old] = d.id
        d.x += offset
        d.y += offset
        d.ref = panel.next_device_ref(ref_prefix(d.ref))
        d.link_ref = d.sys_port = ""
        panel.add_device(d)
        new_ids.append(d.id)
    for rd in clip.get("rails", []):
        r = Rail.from_dict(copy.deepcopy(rd))
        r.id = _new_id()
        r.y += offset
        panel.add_rail(r)
        new_ids.append(r.id)
    for wd in clip.get("wires", []):
        w = PanelWire.from_dict(copy.deepcopy(wd))
        if w is None:
            continue
        w.id = _new_id()
        w.a.device, w.b.device = idmap[w.a.device], idmap[w.b.device]
        w.points = [[x + offset, y + offset] for x, y in w.points]
        w.step = ""
        panel.add_wire(w)
        new_ids.append(w.id)
    for jd in clip.get("jumpers", []):
        j = PanelJumper.from_dict(copy.deepcopy(jd))
        if j is None:
            continue
        j.id = _new_id()
        for pr in j.pads:
            pr.device = idmap[pr.device]
        j.step = ""
        panel.add_jumper(j)
        new_ids.append(j.id)
    return new_ids
