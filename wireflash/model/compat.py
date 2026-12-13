"""Compatibilidad entre conectores.

Cada conector de la librería declara su *interfaz* (la cara normalizada que
encaja: ``M12-A-4``, ``DT-4``, ``XLR-3``…) y su género. Dos conectores se
enchufan si tienen la misma interfaz y géneros opuestos (o los dos son
hermafroditas). Las excepciones van en la tabla de interfaces de cada
librería (``interfaces.json``):

- ``same``: dos interfaces que encajan entre sí (p. ej. de dos fabricantes
  intercambiables).
- ``accepts``: la hembra de la interfaz ``a`` recibe el macho de ``b``
  (p. ej. una hembra de 5 polos que recibe un macho de 4).

Además sigue valiendo la lista de parejas de cada conector (``mating``),
para casos puntuales.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass

MALE = "male"
FEMALE = "female"
HERMAPHRODITE = "hermaphrodite"
GENDERS = (MALE, FEMALE, HERMAPHRODITE)

RULE_SAME = "same"
RULE_ACCEPTS = "accepts"
RULE_TYPES = (RULE_SAME, RULE_ACCEPTS)

INTERFACES_FILE = "interfaces.json"

# cómo quedan enchufados un macho y su hembra (para dibujarlos acoplados)
COUPLING_THREAD = "thread"        # la tuerca del hembra cubre la rosca del macho
COUPLING_FEMALE_IN = "female-in"  # el hembra entra en la boca del macho (DT)
COUPLING_MALE_IN = "male-in"      # el macho entra en el hembra (CEE)
COUPLING_BUTT = "butt"            # frente a frente, sin solaparse
COUPLINGS = (COUPLING_THREAD, COUPLING_FEMALE_IN, COUPLING_MALE_IN,
             COUPLING_BUTT)


@dataclass
class InterfaceRule:
    a: str
    b: str
    type: str = RULE_SAME
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "InterfaceRule | None":
        a, b = str(d.get("a", "")).strip(), str(d.get("b", "")).strip()
        t = d.get("type", RULE_SAME)
        if not a or not b or t not in RULE_TYPES:
            return None
        return cls(a, b, t, str(d.get("note", "")))


def norm(interface: str) -> str:
    """Clave de comparación: sin mayúsculas ni espacios de más."""
    return re.sub(r"\s+", " ", (interface or "").strip()).upper()


def load_rules(directory: str) -> list[InterfaceRule]:
    path = os.path.join(directory, INTERFACES_FILE)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for r in d.get("rules", []) if isinstance(d, dict) else []:
        rule = InterfaceRule.from_dict(r) if isinstance(r, dict) else None
        if rule is not None:
            out.append(rule)
    return out


def save_rules(directory: str, rules: list[InterfaceRule]) -> str:
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, INTERFACES_FILE)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "interfaces",
                             "rules": [r.to_dict() for r in rules]},
                            indent=2, ensure_ascii=False) + "\n")
    return path


class Compatibility:
    """Reglas de todas las librerías juntas."""

    def __init__(self, rules=()):
        self._same: dict[str, set[str]] = {}
        self._accepts: set[tuple[str, str]] = set()
        for r in rules:
            a, b = norm(r.a), norm(r.b)
            if r.type == RULE_SAME:
                self._join(a, b)
            else:
                self._accepts.add((a, b))

    @classmethod
    def from_libraries(cls, libraries) -> "Compatibility":
        rules = []
        for lib in libraries:
            rules += list(getattr(lib, "interface_rules", []) or [])
        return cls(rules)

    def _join(self, a: str, b: str) -> None:
        ga = self._same.get(a, {a})
        gb = self._same.get(b, {b})
        g = ga | gb
        for k in g:
            self._same[k] = g

    def group(self, interface: str) -> set[str]:
        k = norm(interface)
        return self._same.get(k, {k}) if k else set()

    def interfaces_match(self, female_if: str, male_if: str) -> bool:
        """¿La hembra de ``female_if`` recibe el macho de ``male_if``?"""
        fg, mg = self.group(female_if), self.group(male_if)
        if not fg or not mg:
            return False
        if fg & mg:
            return True
        return any((f, m) in self._accepts for f in fg for m in mg)

    def compatible(self, p, q) -> bool:
        """¿Se enchufan ``p`` y ``q`` por su interfaz y género?"""
        ip, iq = getattr(p, "interface", ""), getattr(q, "interface", "")
        gp, gq = getattr(p, "gender", ""), getattr(q, "gender", "")
        if not ip or not iq:
            return False
        # dos de panel no se enchufan entre sí (los dos van fijos)
        if is_wall(p) and is_wall(q):
            return False
        if gp == HERMAPHRODITE and gq == HERMAPHRODITE:
            return bool(self.group(ip) & self.group(iq))
        if {gp, gq} != {MALE, FEMALE}:
            return False
        f, m = (p, q) if gp == FEMALE else (q, p)
        return self.interfaces_match(f.interface, m.interface)


def is_wall(part) -> bool:
    """Conector de panel (va en la pared de una caja)."""
    fp = getattr(part, "footprint", None) or {}
    return (fp.get("mount") == "wall"
            or (getattr(part, "part_number", "") or "").upper()
            .startswith("PNL-"))


# dónde va un conector: en la pared de una caja (de panel), en un cable
# (aéreo) o en un equipo de campo (cualquiera de los dos)
PLACE_PANEL = "panel"
PLACE_CABLE = "cable"
PLACE_ANY = "any"


# cómo se monta un conector (dato «mount» de su huella)
MOUNT_PANEL = "panel"      # en la pared de una caja (pasamuros, de chasis)
MOUNT_SURFACE = "surface"  # fijo con caja propia (base de pared CEE…)
MOUNT_CABLE = "cable"      # aéreo, en el extremo de un cable


def is_surface(part) -> bool:
    fp = getattr(part, "footprint", None) or {}
    return isinstance(fp, dict) and fp.get("mount") == "surface"


def mount_class(part) -> str:
    """panel, surface o cable."""
    if is_wall(part):
        return MOUNT_PANEL
    if is_surface(part):
        return MOUNT_SURFACE
    return MOUNT_CABLE


def fits_place(part, place: str) -> bool:
    """Si el conector sirve para ese lugar: en la pared de una caja sólo
    los de panel; en un cable sólo los aéreos; en un equipo, cualquiera."""
    if part is None or place == PLACE_ANY:
        return True
    want = MOUNT_PANEL if place == PLACE_PANEL else MOUNT_CABLE
    return mount_class(part) == want


# ----- interfaz deducida del número de parte ---------------------------
_RULES_PN = [
    # M8 / M12 de cable o de panel: M12-A-4P, PNL-M12-A-4S
    (re.compile(r"^(?:PNL-)?(M8|M12)-([A-Z])-(\d+)[PS]$"),
     lambda m: f"{m[1]}-{m[2]}-{m[3]}"),
    # 7/8": 7/8-5P, PNL-7/8-5P
    (re.compile(r"^(?:PNL-)?7/8-(\d+)[PS]$"), lambda m: f"7/8-{m[1]}"),
    # Deutsch DT/DTM/DTP: DT04-4P ↔ DT06-4S, DT04-08PA ↔ DT06-08SA
    (re.compile(r"^(?:PNL-)?(DTM|DTP|DT)0[46]-0?(\d+)[PS]([A-D]?)\b"),
     lambda m: f"{m[1]}-{m[2]}{m[3]}"),
    # Deutsch HD10 / HD16: HD10-6-12P ↔ HD16-6-12S
    (re.compile(r"^HD(?:10|16)-(\d+)-(\d+)[PS]\b"),
     lambda m: f"HD-{m[1]}-{m[2]}"),
    # Amphenol AT: AT04-4P ↔ AT06-4S
    (re.compile(r"^AT0[46]-0?(\d+)[PS]([A-D]?)\b"),
     lambda m: f"AT-{m[1]}{m[2]}"),
    # CEE (IEC 60309): CEE-16A-3P-6h-PLUG, PNL-CEE-16A-3P-6h
    (re.compile(r"^(?:PNL-)?CEE-(\d+A-\d+P-\d+h)\b", re.I),
     lambda m: f"CEE-{m[1].replace('H', 'h')}"),
    # D-Sub: DB9-M ↔ DB9-F, HD15-M ↔ HD15-F
    (re.compile(r"^(D[A-E]\d+|HD\d+)-[MF]$"), lambda m: f"D-Sub {m[1]}"),
    # Neutrik powerCON: NAC3FCA ↔ NAC3MPA-1 (A), NAC3FCB ↔ NAC3MPB-1 (B)
    (re.compile(r"^NAC3(?:FC|MP)([AB])\b"), lambda m: f"powerCON {m[1]}"),
]


def interface_from_pn(part_number: str) -> str:
    pn = (part_number or "").strip().upper()
    for rx, fmt in _RULES_PN:
        m = rx.match(pn)
        if m:
            return fmt(m)
    return ""


def derive_interfaces(parts) -> dict[str, str]:
    """Interfaz sugerida para cada conector ``{pn: interfaz}`` a partir del
    número de parte y de las parejas ya declaradas (los que se declaran
    pareja comparten interfaz). Los que no se pueden deducir no aparecen."""
    by_pn = {p.part_number: p for p in parts}
    parent = {pn: pn for pn in by_pn}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in parts:
        for m in getattr(p, "mating", []) or []:
            if m in parent and m != p.part_number:
                parent[find(m)] = find(p.part_number)
    groups: dict[str, list] = {}
    for pn in by_pn:
        groups.setdefault(find(pn), []).append(by_pn[pn])
    out: dict[str, str] = {}
    names: dict[str, list[str]] = {}
    for root, members in groups.items():
        if len(members) < 2:
            continue
        by_pn_name = {interface_from_pn(p.part_number) for p in members}
        by_pn_name.discard("")
        if len(by_pn_name) == 1:
            # nombre de familia normalizado: es el mismo en toda la
            # librería y no se desambigua
            name = by_pn_name.pop()
            for p in members:
                out[p.part_number] = name
            continue
        else:
            cat = (members[0].category or "").split("/")[-1].strip()
            n = len(members[0].pins or [])
            name = f"{cat}-{n}" if cat and n else ""
        if name:
            names.setdefault(name, []).append(root)
    for name, roots in names.items():
        for root in roots:
            members = groups[root]
            final = name
            if len(roots) > 1:
                # mismo nombre para grupos distintos: se distinguen por el
                # macho (o el primero) del grupo
                male = next((p for p in members if p.gender == MALE),
                            members[0])
                final = f"{name} ({male.part_number})"
            for p in members:
                out[p.part_number] = final
    # sueltos con número de parte de familia conocida (M12 de panel…)
    for pn in by_pn:
        if pn not in out:
            name = interface_from_pn(pn)
            if name:
                out[pn] = name
    return out
