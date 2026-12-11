"""Configuraciones (variantes) de una plancha o de un ensamblaje.

Como las configuraciones de una pieza en CAD: un mismo dibujo guarda varias
variantes. Cada una puede **suprimir** elementos (equipos, hilos, cables,
conectores…), **reemplazar** el número de parte de un equipo o conector,
cambiar el **largo** de un cable o el **gabinete**, y tiene su propio número
de parte y descripción.

La posición y el cableado se comparten entre todas. La configuración activa
se aplica sobre el objeto mismo: lo suprimido sale de sus listas (y así el
lienzo, la lista de materiales, el PDF y el DRC ven solo esa variante) y los
reemplazos se escriben en los equipos. ``base_state`` devuelve todo a la
forma común para guardar o sincronizar con el sistema.
"""
from __future__ import annotations

import copy
import csv
import io
from contextlib import contextmanager
from dataclasses import dataclass, field

SELF = "@"                 # id de las sobreescrituras del objeto mismo
SUPPRESSED_CELL = "-"      # celda de la tabla: elemento suprimido

# listas de cada tipo de objeto, en el orden en que se suprimen
_PANEL_KINDS = ("devices", "rails", "wires", "cables", "jumpers")
_HARNESS_KINDS = ("connectors", "splices", "cables", "wires")

# campos que una configuración puede cambiar
PANEL_SELF_KEYS = ("enclosure", "width", "height")
DEVICE_PART_KEYS = ("part_number", "library", "description", "color",
                    "pins", "footprint")
CONNECTOR_PART_KEYS = ("sku", "part_number", "manufacturer", "description",
                       "color", "image", "library", "terminal",
                       "terminal_desc")
CABLE_LENGTH_KEYS = ("length_mm",)


@dataclass
class Config:
    name: str
    part_number: str = ""
    description: str = ""
    suppressed: list = field(default_factory=list)
    # id del elemento (o SELF) -> {campo: valor}
    overrides: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d: dict = {"name": self.name}
        if self.part_number:
            d["part_number"] = self.part_number
        if self.description:
            d["description"] = self.description
        if self.suppressed:
            d["suppressed"] = list(self.suppressed)
        if self.overrides:
            d["overrides"] = copy.deepcopy(self.overrides)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        return cls(str(d.get("name", "")),
                   str(d.get("part_number", "")),
                   str(d.get("description", "")),
                   [str(x) for x in d.get("suppressed", [])],
                   {str(k): dict(v) for k, v in
                    (d.get("overrides") or {}).items()
                    if isinstance(v, dict)})


# ===================================================================
#  estado en el objeto
# ===================================================================
def init_state(obj) -> None:
    obj.configs = []
    obj.active_config = ""
    obj._held = {}             # tipo -> [(índice, elemento)]
    obj._base = []             # [(id, elemento, {campo: valor base})]
    obj._base_depth = 0


def _kinds(obj) -> tuple:
    return _PANEL_KINDS if hasattr(obj, "devices") else _HARNESS_KINDS


def is_panel(obj) -> bool:
    return hasattr(obj, "devices")


def has_configs(obj) -> bool:
    return bool(getattr(obj, "configs", None))


def config(obj, name: str | None = None) -> Config | None:
    name = obj.active_config if name is None else name
    return next((c for c in getattr(obj, "configs", []) if c.name == name),
                None)


def active(obj) -> Config | None:
    return config(obj)


def all_items(obj, kind: str) -> list:
    """Elementos de un tipo, incluidos los suprimidos en la configuración
    activa (en su orden original)."""
    items = list(getattr(obj, kind))
    for idx, it in sorted(getattr(obj, "_held", {}).get(kind, []),
                          key=lambda t: t[0]):
        items.insert(min(idx, len(items)), it)
    return items


def find_item(obj, oid: str):
    if oid == SELF:
        return obj
    for kind in _kinds(obj):
        for it in all_items(obj, kind):
            if getattr(it, "id", None) == oid:
                return it
    return None


def is_suppressed(obj, oid: str) -> bool:
    return any(getattr(it, "id", None) == oid
               for held in getattr(obj, "_held", {}).values()
               for _, it in held)


# --- leer / escribir campos de un elemento ---------------------------
def _snap(it, keys) -> dict:
    if hasattr(it, "to_dict") and not hasattr(it, "configs"):
        d = it.to_dict()
        return {k: copy.deepcopy(d[k]) for k in keys if k in d}
    return {k: copy.deepcopy(getattr(it, k)) for k in keys
            if hasattr(it, k)}


def _put(it, vals: dict) -> None:
    if not vals:
        return
    if hasattr(it, "to_dict") and not hasattr(it, "configs"):
        tmp = type(it).from_dict({**it.to_dict(), **copy.deepcopy(vals)})
        for k in vals:
            if hasattr(tmp, k):
                setattr(it, k, getattr(tmp, k))
    else:
        for k, v in vals.items():
            setattr(it, k, copy.deepcopy(v))


def base_value(obj, it, key: str):
    """Valor común (sin la configuración activa) de un campo."""
    for _, o, vals in getattr(obj, "_base", []):
        if o is it and key in vals:
            return vals[key]
    return _snap(it, (key,)).get(key)


# ===================================================================
#  aplicar / quitar
# ===================================================================
def _closure(obj, ids: set) -> dict:
    """Qué sale de cada lista al suprimir ``ids``: lo que cuelga de un
    elemento suprimido (hilos de un equipo, cables que aterrizan en él)
    sale con él."""
    out: dict = {}
    if is_panel(obj):
        devs = {d.id for d in obj.devices if d.id in ids}
        out["devices"] = devs
        out["rails"] = {r.id for r in obj.rails if r.id in ids}
        out["wires"] = {w.id for w in obj.wires
                        if w.id in ids or w.a.device in devs
                        or w.b.device in devs}
        out["cables"] = {
            c.id for c in obj.cables
            if c.id in ids
            or any(e.device in devs for e in c.ends.values())
            or any(p.get("device") in devs for p in c.plugs.values())}
        out["jumpers"] = {j.id for j in obj.jumpers
                          if j.id in ids
                          or any(p.device in devs for p in j.pads)}
    else:
        nodes = {o.id for o in obj.connectors + obj.splices + obj.cables
                 if o.id in ids}
        out["connectors"] = {c.id for c in obj.connectors if c.id in nodes}
        out["splices"] = {s.id for s in obj.splices if s.id in nodes}
        out["cables"] = {c.id for c in obj.cables if c.id in nodes}
        out["wires"] = {w.id for w in obj.wires
                        if w.id in ids or w.a.node in nodes
                        or w.b.node in nodes}
    return out


def _wall_places(panel) -> list:
    """(equipo, lado, fracción) de los conectores de pared, medidos en el
    gabinete actual."""
    from .install import WALL_ROTATION, enclosure_frame
    x0, y0, x1, y1 = enclosure_frame(panel)
    side_of = {v: k for k, v in WALL_ROTATION.items()}
    out = []
    for d in panel.devices:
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


def restore(obj) -> None:
    """Vuelve a la forma común. Lo que se editó en un campo reemplazado
    queda guardado en la configuración activa."""
    held = getattr(obj, "_held", {})
    for kind, items in held.items():
        lst = getattr(obj, kind)
        for idx, it in sorted(items, key=lambda t: t[0]):
            lst.insert(min(idx, len(lst)), it)
    obj._held = {}
    cfg = active(obj)
    for oid, it, vals in reversed(getattr(obj, "_base", [])):
        ov = cfg.overrides.get(oid) if cfg is not None else None
        if ov:
            cur = _snap(it, [k for k in vals if k in ov])
            ov.update(cur)
        _put(it, vals)
    obj._base = []


def apply(obj, name: str) -> None:
    """Activa la configuración ``name`` ("" = ninguna)."""
    restore(obj)
    obj.active_config = name if config(obj, name) is not None else ""
    cfg = active(obj)
    if cfg is None:
        return
    walls = _wall_places(obj) if (is_panel(obj)
                                  and cfg.overrides.get(SELF)) else []
    for oid, vals in cfg.overrides.items():
        it = find_item(obj, oid)
        if it is None or not vals:
            continue
        obj._base.append((oid, it, _snap(it, vals.keys())))
        _put(it, vals)
    if walls:
        # otro gabinete: los conectores de pared siguen a su pared
        from .install import place_on_wall
        for dev, side, frac in walls:
            obj._base.append((dev.id, dev, _snap(dev, ("x", "y",
                                                       "rotation"))))
            place_on_wall(obj, dev, side, frac)
    hide = _closure(obj, set(cfg.suppressed))
    for kind, ids in hide.items():
        if not ids:
            continue
        lst = getattr(obj, kind)
        keep, held = [], []
        for i, it in enumerate(lst):
            (held.append((i, it)) if it.id in ids else keep.append(it))
        lst[:] = keep
        if held:
            obj._held[kind] = held


def reapply(obj) -> None:
    apply(obj, obj.active_config)


@contextmanager
def base_state(obj):
    """Con todo en la forma común (para guardar o sincronizar)."""
    name = getattr(obj, "active_config", "")
    depth = getattr(obj, "_base_depth", 0)
    if not has_configs(obj) or depth:
        obj._base_depth = depth + 1
        try:
            yield
        finally:
            obj._base_depth = depth
        return
    restore(obj)
    obj._base_depth = 1
    try:
        yield
    finally:
        obj._base_depth = 0
        apply(obj, name)


def project_base_state(project):
    """``base_state`` de todas las planchas y ensamblajes a la vez."""
    from contextlib import ExitStack
    stack = ExitStack()
    for o in list(project.panels) + list(project.assemblies):
        stack.enter_context(base_state(o))
    return stack


# ===================================================================
#  serialización
# ===================================================================
def dump(obj, d: dict) -> dict:
    if has_configs(obj):
        d["configs"] = [c.to_dict() for c in obj.configs]
        d["active_config"] = obj.active_config
    return d


def load(obj, d: dict) -> None:
    init_state(obj)
    obj.configs = [Config.from_dict(c) for c in d.get("configs", [])
                   if isinstance(c, dict) and c.get("name")]
    if obj.configs:
        apply(obj, str(d.get("active_config") or obj.configs[0].name))


# ===================================================================
#  edición
# ===================================================================
DEFAULT_NAME = "Predeterminada"


def unique_name(obj, base: str) -> str:
    used = {c.name for c in obj.configs}
    if base not in used:
        return base
    n = 2
    while f"{base} ({n})" in used:
        n += 1
    return f"{base} ({n})"


def add_config(obj, name: str, default_name: str = DEFAULT_NAME) -> Config:
    """Nueva configuración, copia de la activa, y la activa. La primera vez
    crea también la predeterminada (el dibujo tal como está)."""
    if not obj.configs:
        obj.configs.append(Config(default_name))
        obj.active_config = default_name
    src = active(obj)
    restore(obj)                          # guarda lo editado en ``src``
    new = copy.deepcopy(src) if src else Config(name)
    new.name = unique_name(obj, name.strip() or default_name)
    obj.configs.append(new)
    apply(obj, new.name)
    return new


def remove_config(obj, name: str) -> bool:
    if len(obj.configs) <= 1 or config(obj, name) is None:
        if len(obj.configs) == 1 and obj.configs[0].name == name:
            restore(obj)
            obj.configs = []
            obj.active_config = ""
            return True
        return False
    was = obj.active_config
    restore(obj)
    obj.configs = [c for c in obj.configs if c.name != name]
    apply(obj, was if was != name else obj.configs[0].name)
    return True


def rename_config(obj, old: str, new: str) -> bool:
    new = new.strip()
    c = config(obj, old)
    if c is None or not new or (new != old and config(obj, new)):
        return False
    c.name = new
    if obj.active_config == old:
        obj.active_config = new
    return True


def set_suppressed(obj, ids, suppressed: bool, name: str | None = None
                   ) -> None:
    cfg = config(obj, name)
    if cfg is None:
        return
    s = set(cfg.suppressed)
    s = s | set(ids) if suppressed else s - set(ids)
    cfg.suppressed = [i for i in dict.fromkeys(list(cfg.suppressed)
                                               + list(ids)) if i in s]
    if cfg.name == obj.active_config:
        reapply(obj)


def set_override(obj, oid: str, vals: dict | None,
                 name: str | None = None) -> None:
    """Reemplaza campos de un elemento en una configuración (``None`` o
    {} = vuelve al valor común)."""
    cfg = config(obj, name)
    if cfg is None:
        return
    if cfg.name == obj.active_config:
        restore(obj)
    if vals:
        cfg.overrides[oid] = copy.deepcopy(vals)
    else:
        cfg.overrides.pop(oid, None)
    if cfg.name == obj.active_config:
        apply(obj, cfg.name)


def overridden(obj, oid: str, key: str, name: str | None = None) -> bool:
    cfg = config(obj, name)
    return cfg is not None and key in cfg.overrides.get(oid, {})


# ===================================================================
#  tabla de configuraciones (como la tabla de diseño de un CAD)
# ===================================================================
@dataclass
class Column:
    key: str                 # "name", "part_number", "description",
                             # "enclosure" o el id de un elemento
    title: str
    field: str = ""          # campo que cambia la celda del elemento
    item: object = None


def table_columns(obj) -> list[Column]:
    cols = [Column("name", "Configuración"), Column("part_number",
                                                    "N° de parte"),
            Column("description", "Descripción")]
    if is_panel(obj):
        cols.append(Column("enclosure", "Gabinete"))
        for d in all_items(obj, "devices"):
            cols.append(Column(d.id, d.ref, "part_number", d))
    else:
        for c in all_items(obj, "connectors"):
            cols.append(Column(c.id, c.ref, "part_number", c))
        for c in all_items(obj, "cables"):
            cols.append(Column(c.id, f"{c.ref} (mm)", "length_mm", c))
    return cols


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:g}"
    return "" if v is None else str(v)


def cell(obj, cfg: Config, col: Column) -> str:
    if col.key in ("name", "part_number", "description"):
        return getattr(cfg, col.key)
    if col.key == "enclosure":
        v = cfg.overrides.get(SELF, {}).get("enclosure")
        return _fmt(v if v is not None else base_value(obj, obj, "enclosure"))
    if col.key in cfg.suppressed:
        return SUPPRESSED_CELL
    v = cfg.overrides.get(col.key, {}).get(col.field)
    if v is None:
        v = base_value(obj, col.item, col.field)
    return _fmt(v)


def table(obj) -> list[list[str]]:
    cols = table_columns(obj)
    rows = [[c.title for c in cols]]
    for cfg in obj.configs:
        rows.append([cell(obj, cfg, c) for c in cols])
    return rows


def set_cell(obj, cfg_name: str, col: Column, text: str,
             resolve=None) -> str:
    """Escribe una celda. ``resolve(item, pn)`` devuelve los campos de la
    pieza nueva (o lanza ValueError con el motivo). Devuelve "" o el motivo
    por el que no se pudo."""
    cfg = config(obj, cfg_name)
    if cfg is None:
        return "?"
    text = (text or "").strip()
    if col.key == "name":
        return "" if rename_config(obj, cfg_name, text) else \
            "Nombre vacío o repetido"
    if col.key in ("part_number", "description"):
        setattr(cfg, col.key, text)
        return ""
    is_act = cfg.name == obj.active_config
    if is_act:
        restore(obj)
    try:
        if col.key == "enclosure":
            ov = cfg.overrides.get(SELF, {})
            if not text or text == base_value(obj, obj, "enclosure"):
                cfg.overrides.pop(SELF, None)
            else:
                from .install import panel_preset
                pre = panel_preset(text)
                if not pre:
                    return f"Gabinete desconocido: {text}"
                ov = {"enclosure": pre[0], "width": float(pre[2]),
                      "height": float(pre[3])}
                cfg.overrides[SELF] = ov
            return ""
        sup = set(cfg.suppressed)
        if text == SUPPRESSED_CELL:
            sup.add(col.key)
            cfg.suppressed = [i for i in dict.fromkeys(
                cfg.suppressed + [col.key]) if i in sup]
            return ""
        cfg.suppressed = [i for i in cfg.suppressed if i != col.key]
        base = base_value(obj, col.item, col.field)
        if col.field == "length_mm":
            if not text:
                cfg.overrides.pop(col.key, None)
                return ""
            try:
                v = float(text.replace(",", "."))
            except ValueError:
                return f"Largo inválido: {text}"
            if v == base:
                cfg.overrides.pop(col.key, None)
            else:
                cfg.overrides[col.key] = {"length_mm": v}
            return ""
        if not text or text == base:
            cfg.overrides.pop(col.key, None)
            return ""
        if resolve is None:
            return "Sin librería para buscar la pieza"
        try:
            vals = resolve(col.item, text)
        except ValueError as e:
            return str(e)
        cfg.overrides[col.key] = vals
        return ""
    finally:
        if is_act:
            apply(obj, cfg.name)


def to_csv(obj) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in table(obj):
        w.writerow(r)
    return buf.getvalue()


def from_csv(obj, text: str, resolve=None,
             default_name: str = DEFAULT_NAME) -> list[str]:
    """Carga la tabla desde CSV: la primera fila son los títulos (como los
    exporta ``to_csv``), una fila por configuración. Las que no existen se
    crean. Devuelve los avisos."""
    rows = [r for r in csv.reader(io.StringIO(text)) if any(x.strip()
                                                            for x in r)]
    if len(rows) < 2:
        return ["La tabla no tiene configuraciones"]
    cols = table_columns(obj)
    by_title = {c.title: c for c in cols}
    head = [h.strip() for h in rows[0]]
    if not head or head[0] != cols[0].title:
        return [f"La primera columna debe ser «{cols[0].title}»"]
    warn: list[str] = []
    for h in head:
        if h not in by_title:
            warn.append(f"Columna desconocida: {h}")
    was = obj.active_config
    for r in rows[1:]:
        name = r[0].strip()
        if not name:
            continue
        if not obj.configs:
            obj.configs.append(Config(name))
            obj.active_config = name
            was = was or name
        elif config(obj, name) is None:
            restore(obj)
            obj.configs.append(Config(name))
            apply(obj, was or obj.configs[0].name)
        for h, v in zip(head[1:], r[1:]):
            col = by_title.get(h)
            if col is None:
                continue
            err = set_cell(obj, name, col, v, resolve)
            if err:
                warn.append(f"{name} / {h}: {err}")
    apply(obj, was if config(obj, was) else obj.configs[0].name)
    return warn


def label(obj) -> str:
    """Texto para títulos: «Config (PN)»."""
    cfg = active(obj)
    if cfg is None:
        return ""
    return f"{cfg.name} ({cfg.part_number})" if cfg.part_number \
        else cfg.name


def display_name(obj) -> str:
    """Nombre para títulos y cajetines: «Nombre · Config (PN)»."""
    lb = label(obj)
    return f"{obj.name} · {lb}" if lb else obj.name
