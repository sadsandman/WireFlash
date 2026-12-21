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
_MAX_SUBS = 500     # reemplazos por texto (variables dentro de variables)
_MAX_LEN = 4000     # largo máximo del resultado
# lo pone la interfaz: (ensamblaje o None) -> (variables del proyecto para
# ese ensamblaje, ensamblaje); None = el activo
_CONTEXT = {"fn": lambda h=None: ({}, h)}


def set_context(fn) -> None:
    _CONTEXT["fn"] = fn or (lambda h=None: ({}, h))


def context(harness=None) -> tuple[dict, object]:
    try:
        return _CONTEXT["fn"](harness)
    except Exception:
        return {}, harness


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
           comp=None) -> str:
    """Reemplaza las variables de ``text``. ``variables`` son las del
    proyecto; ``harness`` permite ${REF:CAMPO}; ``comp`` es el componente
    dueño del texto (para ${REF}, ${PN}, ${Campo}).

    Un campo que se nombra a sí mismo (directa o indirectamente) queda
    escrito tal cual, y hay un tope de reemplazos y de largo para que un
    valor mal armado nunca cuelgue el programa."""
    if not text or "${" not in text:
        return text or ""
    if variables is None or harness is None:
        cv, ch = context(harness)
        variables = cv if variables is None else variables
        harness = ch if harness is None else harness
    vars_ = {_norm(k): v for k, v in (variables or {}).items()}
    comps = _components(harness)
    budget = [_MAX_SUBS]

    def run(txt: str, owner, stack: frozenset) -> str:
        own = component_vars(owner) if owner is not None else {}

        def one(m) -> str:
            if budget[0] <= 0:
                return m.group(0)
            budget[0] -= 1
            key = m.group(1)
            if ":" in key:
                ref, _, name = key.partition(":")
                c = comps.get(ref.strip())
                v = component_vars(c).get(_norm(name)) if c else None
                tag = (id(c), _norm(name))
                if v is None or tag in stack:
                    return m.group(0)
                return run(v, c, stack | {tag})
            k = _norm(key)
            if k in own:
                tag = (id(owner), k)
                if tag in stack:
                    return m.group(0)
                return run(own[k], owner, stack | {tag})
            if k in vars_:
                return vars_[k]
            return m.group(0)

        if "${" not in txt:
            return txt
        out = _VAR.sub(one, txt)
        return out if len(out) <= _MAX_LEN else out[:_MAX_LEN] + "…"

    return run(text, comp, frozenset())
