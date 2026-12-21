"""Campos de usuario de los componentes, al estilo de KiCad.

Un campo es un nombre libre (Precio, Proveedor, Plano…) con un valor por
componente, guardado en ``params``. Hay dos fuentes de nombres que aparecen
vacíos en todos los componentes aunque nadie les haya dado valor:

* **globales**: valen para todos los proyectos y para el editor de
  librerías (se guardan en la configuración del usuario);
* **del proyecto**: ``Project.field_templates``.

El valor de la pieza de librería es el predeterminado: al colocarla se
copia a la instancia, que puede cambiarlo. Aquí no hay Qt; la vista carga y
guarda los globales.
"""

from __future__ import annotations

from typing import Callable, Iterable

_GLOBAL: list[str] = []
_LOOKUP: Callable[[str, str], object] | None = None

# tipos de pieza de librería y su atributo en ComponentLibrary
KINDS = (("connector", "connectors"), ("cable", "cables"),
         ("terminal", "terminals"), ("backshell", "backshells"),
         ("enclosure", "enclosures"), ("fielddevice", "devices"))


def set_global_templates(names: Iterable[str]) -> None:
    _GLOBAL[:] = _clean(names)


def global_templates() -> list[str]:
    return list(_GLOBAL)


def templates(project=None) -> list[str]:
    """Los campos que existen en todos los componentes: globales primero,
    después los del proyecto (sin repetir)."""
    extra = getattr(project, "field_templates", []) if project else []
    return _clean(list(_GLOBAL) + list(extra))


def _clean(names: Iterable[str]) -> list[str]:
    out: list[str] = []
    for n in names:
        n = str(n).strip()
        if n and n not in out:
            out.append(n)
    return out


def set_part_lookup(find: Callable[[str, str], object] | None) -> None:
    """``find(kind, pn)`` devuelve la pieza de librería (o None); con ella
    los terminales y backshells de los reportes traen sus campos."""
    global _LOOKUP
    _LOOKUP = find


def library_part(kind: str, pn: str):
    if not pn or _LOOKUP is None:
        return None
    try:
        return _LOOKUP(kind, pn)
    except Exception:
        return None


def library_params(kind: str, pn: str) -> dict:
    part = library_part(kind, pn)
    return dict(getattr(part, "params", {}) or {}) if part else {}


def value(comp, name: str) -> str:
    return str((getattr(comp, "params", None) or {}).get(name, "") or "")


def set_value(comp, name: str, val: str) -> bool:
    """Pone (o quita, si queda vacío) el campo; True si cambió algo."""
    val = (val or "").strip()
    params = dict(getattr(comp, "params", None) or {})
    if params.get(name, "") == val or (not val and name not in params):
        return False
    if val:
        params[name] = val
    else:
        params.pop(name, None)
    comp.params = params
    return True


def field_names(comps: Iterable, names: Iterable[str] = ()) -> list[str]:
    """Columnas para una tabla: ``names`` en su orden y luego las claves que
    tengan los componentes, ordenadas."""
    return names_from((getattr(c, "params", None) or {} for c in comps),
                      names)


def names_from(dicts: Iterable[dict], names: Iterable[str] = ()) -> list[str]:
    out = _clean(names)
    seen = set(out)
    return out + sorted({str(k) for d in dicts for k in d if k not in seen})


def rename(comps: Iterable, old: str, new: str) -> int:
    """Renombra el campo en los componentes; devuelve cuántos cambiaron."""
    n = 0
    for c in comps:
        params = getattr(c, "params", None) or {}
        if old in params and old != new:
            params[new] = params.pop(old)
            c.params = params
            n += 1
    return n


def library_parts(lib) -> list[tuple[str, object]]:
    """(tipo, pieza) de todas las piezas de una librería."""
    out = []
    for kind, attr in KINDS:
        for p in getattr(lib, attr, []) or []:
            out.append((kind, p))
    return out
