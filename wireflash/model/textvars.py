"""Variables de texto, al estilo de KiCad.

En notas, cajetines y valores de campo se puede escribir:

* ``${NOMBRE}``: variable del proyecto. Las de siempre son PROJECT,
  ASSEMBLY, AUTHOR, VERSION y DATE (y lo que traiga el cajetín: REVISION…);
  además, las que el usuario define en la información del proyecto.
* ``${X1:Campo}``: un campo de un componente del ensamblaje por su
  referencia: REF, PN, DESCRIPTION, MANUFACTURER o cualquier campo de
  usuario (Precio…).
* dentro del valor de un campo, ``${REF}``, ``${PN}`` o ``${OtroCampo}``
  se refieren al propio componente.

Una variable que no existe queda escrita tal cual, para que se note.
"""

from __future__ import annotations

import re

_VAR = re.compile(r"\$\{([^{}]+)\}")
_DEPTH = 4          # variables que contienen variables (sin ciclos)
# lo pone la interfaz: () -> (variables del proyecto, ensamblaje actual)
_CONTEXT = {"fn": lambda: ({}, None)}


def set_context(fn) -> None:
    _CONTEXT["fn"] = fn or (lambda: ({}, None))


def context() -> tuple[dict, object]:
    try:
        return _CONTEXT["fn"]()
    except Exception:
        return {}, None


def _norm(key: str) -> str:
    return key.strip().upper()


def component_vars(comp) -> dict:
    """Las variables propias de un componente (para ${X1:…} y ${REF})."""
    out = {"REF": getattr(comp, "ref", "") or "",
           "PN": getattr(comp, "part_number", "") or "",
           "DESCRIPTION": getattr(comp, "description", "") or "",
           "MANUFACTURER": getattr(comp, "manufacturer", "") or ""}
    for k, v in (getattr(comp, "params", None) or {}).items():
        out[_norm(k)] = str(v)
    return {_norm(k): v for k, v in out.items()}


def project_vars(project, harness=None, extra: dict | None = None) -> dict:
    from datetime import date
    out = {"PROJECT": getattr(project, "name", "") or "",
           "AUTHOR": getattr(project, "author", "") or "",
           "VERSION": getattr(project, "version", "") or "",
           "DATE": date.today().isoformat()}
    if harness is not None:
        out["ASSEMBLY"] = getattr(harness, "name", "") or ""
    for k, v in (extra or {}).items():
        if isinstance(v, str):
            out[_norm(k)] = v
    for k, v in (getattr(project, "text_vars", None) or {}).items():
        out[_norm(k)] = str(v)
    return out


def _components(harness) -> dict:
    if harness is None:
        return {}
    comps = list(getattr(harness, "connectors", [])) \
        + list(getattr(harness, "cables", []))
    return {c.ref: c for c in comps if getattr(c, "ref", "")}


def expand(text: str, variables: dict | None = None, harness=None,
           comp=None, _depth: int = 0) -> str:
    """Reemplaza las variables de ``text``. ``variables`` son las del
    proyecto; ``harness`` permite ${REF:CAMPO}; ``comp`` es el componente
    dueño del texto (para ${REF}, ${PN}, ${Campo})."""
    if not text or "${" not in text or _depth > _DEPTH:
        return text or ""
    if variables is None or harness is None:
        cv, ch = context()
        variables = cv if variables is None else variables
        harness = ch if harness is None else harness
    vars_ = {_norm(k): v for k, v in (variables or {}).items()}
    own = component_vars(comp) if comp is not None else {}
    comps = None

    def one(m) -> str:
        nonlocal comps
        key = m.group(1)
        if ":" in key:
            ref, _, name = key.partition(":")
            if comps is None:
                comps = _components(harness)
            c = comps.get(ref.strip())
            if c is not None:
                v = component_vars(c).get(_norm(name))
                if v is not None:
                    return expand(v, variables, harness, c, _depth + 1)
            return m.group(0)
        k = _norm(key)
        if k in own:
            return own[k]
        if k in vars_:
            return vars_[k]
        return m.group(0)

    for _ in range(_DEPTH):
        new = _VAR.sub(one, text)
        if new == text:
            break
        text = new
    return text

