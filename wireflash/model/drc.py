"""DRC: verificación de reglas eléctricas/mecánicas del proyecto.

Revisa los ensamblajes del diagrama (terminal de cada pin contra el calibre
del hilo, compatibilidad con el conector, hilos por terminal) y las planchas
del modo Instalación (terminal de cada extremo contra el calibre y el borne,
perno, entradas por borne, terminales dobles/triples, equipos fuera de la
plancha o solapados, elementos sin paso, bornes inexistentes).

No depende de Qt. Los mensajes son plantillas en inglés (fuente de la
traducción) con argumentos ``{0}``, ``{1}``…; la interfaz las traduce en el
contexto ``"drc"`` y luego las formatea.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .terminals import (
    STUD_TERMS,
    TERM_BARE,
    TermSpec,
    awg_in_range,
    awg_value,
    entries_for,
    fmt_awg_range,
    stud_value,
)
from .compat import MOUNT_SURFACE, PLACE_PANEL, fits_place, mount_class
from .system import (PORT_GLAND, cable_connector_pn, connector_place,
                     gland_range, is_placeholder)

ERROR = "error"
WARNING = "warning"
INFO = "info"

IGNORE = "ignore"

SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}

# Catálogo de reglas: código -> (severidad por defecto, descripción en
# inglés para la pestaña "Rule severities"). Como en KiCad, cada regla se
# puede subir/bajar a error, aviso, información o ignorar por proyecto.
RULES = {
    "term-gauge": (ERROR, "Terminal wire range does not match the wire gauge"),
    "term-wires": (ERROR, "More wires than the terminal admits (diagram)"),
    "term-compat": (WARNING, "Terminal not in the connector's compatible list"),
    "term-unknown": (INFO, "Terminal not found in the libraries"),
    "term-multi": (WARNING, "Twin/triple terminal not shared by its wires"),
    "pad-gauge": (ERROR, "Wire gauge outside the device terminal range"),
    "pad-type": (ERROR, "Terminal type not accepted by the device terminal"),
    "stud": (ERROR, "Ring/fork size does not match the stud"),
    "pad-entries": (ERROR, "Too many wires/terminals in one device terminal"),
    "pad-missing": (ERROR, "Wire lands on a terminal that no longer exists"),
    "jumper-missing": (ERROR, "Jumper on a terminal that no longer exists"),
    "jumper-same": (WARNING, "Jumper joins two terminals of the same device"),
    "dev-outside": (WARNING, "Device outside the plate"),
    "dev-overlap": (WARNING, "Overlapping devices"),
    "dev-mount": (WARNING, "Device that is not DIN mountable on a DIN rail"),
    "no-step": (WARNING, "Items not in any step of the manual"),
    "cable-free": (INFO, "Cable conductors not landed on the plate"),
    "sys-mate-missing": (WARNING, "System port without its mating connector"),
    "sys-mate-mismatch": (WARNING, "Connectors at a system port do not mate"),
    "sys-pins": (ERROR, "Cable with more conductors than connector pins"),
    "sys-port-free": (INFO, "System port without cable"),
    "sys-gender": (WARNING, "Same gender at both sides of a system port"),
    "sys-gland-range": (WARNING, "Cable outside the clamping range of its "
                                 "gland"),
    "sys-place": (WARNING, "Cable connector on an enclosure wall, or panel "
                           "connector on a cable"),
    "backshell-fit": (WARNING, "Backshell not made for its connector"),
    "sys-cable-fit": (ERROR, "Cable or conductors that do not fit in the "
                             "connector at its end"),
    "placeholder": (ERROR, "Auxiliary connector not replaced by a real "
                           "part"),
    "sys-asm-orphan": (INFO, "Assembly not generated from any system cable"),
}


# tipos de regla agrupados como en la pestaña de severidades de KiCad
CATEGORIES = (
    ("system", "System"),
    ("assembly", "Assemblies"),
    ("panel", "Panels (installation)"),
)
RULE_CATEGORY = {
    "term-gauge": "assembly", "term-wires": "assembly",
    "term-compat": "assembly", "term-unknown": "assembly",
    "term-multi": "assembly", "backshell-fit": "assembly",
    "pad-gauge": "panel", "pad-type": "panel", "stud": "panel",
    "pad-entries": "panel", "pad-missing": "panel",
    "jumper-missing": "panel", "jumper-same": "panel",
    "dev-outside": "panel", "dev-overlap": "panel", "dev-mount": "panel",
    "no-step": "panel", "cable-free": "panel",
    "sys-mate-missing": "system", "sys-mate-mismatch": "system",
    "sys-pins": "system", "sys-port-free": "system", "sys-gender": "system",
    "sys-gland-range": "system", "placeholder": "system",
    "sys-place": "system", "sys-cable-fit": "system",
    "sys-asm-orphan": "system",
}


def rule_title(code: str) -> str:
    return RULES.get(code, ("", code))[1]


def normalize_settings(st: dict | None) -> dict:
    """Ajustes del DRC del proyecto con todas sus claves:
    ``severities`` {regla: severidad}, ``exclusions`` [clave de violación],
    ``comments`` {clave: comentario} y ``excluded_rules`` {regla:
    comentario} (todas las violaciones de ese tipo excluidas)."""
    st = st if isinstance(st, dict) else {}
    st.setdefault("severities", {})
    st.setdefault("exclusions", [])
    st.setdefault("comments", {})
    st.setdefault("excluded_rules", {})
    return st


def is_excluded(issue: "Issue", st: dict | None) -> bool:
    st = st or {}
    return (issue.key() in set(st.get("exclusions", []) or [])
            or issue.code in (st.get("excluded_rules", {}) or {}))


def exclusion_comment(issue: "Issue", st: dict | None) -> str:
    st = st or {}
    if issue.key() in set(st.get("exclusions", []) or []):
        return (st.get("comments", {}) or {}).get(issue.key(), "")
    return (st.get("excluded_rules", {}) or {}).get(issue.code, "")


def exclude(st: dict, issue: "Issue", comment: str = "") -> None:
    st = normalize_settings(st)
    k = issue.key()
    if k not in st["exclusions"]:
        st["exclusions"].append(k)
    if comment.strip():
        st["comments"][k] = comment.strip()
    else:
        st["comments"].pop(k, None)


def unexclude(st: dict, issue: "Issue") -> None:
    st = normalize_settings(st)
    k = issue.key()
    if k in st["exclusions"]:
        st["exclusions"].remove(k)
    st["comments"].pop(k, None)


def exclude_rule(st: dict, code: str, comment: str = "") -> None:
    normalize_settings(st)["excluded_rules"][code] = comment.strip()


def unexclude_rule(st: dict, code: str) -> None:
    normalize_settings(st)["excluded_rules"].pop(code, None)


@dataclass
class Issue:
    severity: str
    code: str
    template: str                 # mensaje en inglés con {0}, {1}…
    args: tuple = ()
    scope_kind: str = ""          # "panel" | "assembly"
    scope: str = ""               # nombre de la plancha o del ensamblaje
    targets: list = field(default_factory=list)   # [(kind, id), …]
    pads: list = field(default_factory=list)      # [(device_id, pin), …]

    def key(self) -> str:
        """Identificador estable (para exclusiones guardadas)."""
        return "|".join([self.code, self.scope_kind, self.scope]
                        + [str(a) for a in self.args])

    def text(self, translate: Optional[Callable[[str], str]] = None) -> str:
        t = translate(self.template) if translate else self.template
        args = [translate(a) if translate and a in ARG_TEXTS else a
                for a in self.args]
        try:
            return t.format(*args)
        except (IndexError, KeyError, ValueError):
            return t


# argumentos de los mensajes que también se traducen
ESTIMATED = " (estimated)"
ARG_TEXTS = {ESTIMATED}

TermLookup = Optional[Callable[[str], Optional[object]]]


def _spec(pn: str, find_terminal: TermLookup) -> Optional[TermSpec]:
    if not pn or find_terminal is None:
        return None
    part = find_terminal(pn)
    return TermSpec.from_part(part) if part is not None else None


# ===========================================================================
#  Plancha (modo Instalación)
# ===========================================================================
def check_panel(panel, find_terminal: TermLookup = None) -> list[Issue]:
    out: list[Issue] = []

    def add(sev, code, template, *args, targets=(), pads=()):
        out.append(Issue(sev, code, template, tuple(args), "panel",
                         panel.name, list(targets), list(pads)))

    unknown: set[str] = set()

    def spec_of(pn: str) -> Optional[TermSpec]:
        s = _spec(pn, find_terminal)
        if pn and s is None and find_terminal is not None and pn not in unknown:
            unknown.add(pn)
            add(INFO, "term-unknown",
                "Terminal {0} is not in the libraries: it cannot be verified.",
                pn)
        return s

    # ---- bornes inexistentes / huérfanos ---------------------------------
    for w in panel.wires:
        for pr in (w.a, w.b):
            d = panel.device(pr.device)
            if d is None or str(pr.pin) not in {str(x) for x in d.pins}:
                add(ERROR, "pad-missing",
                    "Wire {0}: terminal {1} no longer exists on the device.",
                    _wname(panel, w), panel.pad_label(pr) if d else pr.pin,
                    targets=[("wire", w.id)])

    # ---- cada extremo: terminal vs hilo vs borne --------------------------
    # entradas por borne: (device_id, pin) -> [(label, TermSpec|None, target)]
    at_pad: dict = {}
    for w in panel.wires:
        for side, pr in (("A", w.a), ("B", w.b)):
            pn = w.terminal_at(side)
            t = spec_of(pn)
            _check_end(panel, add, pr, w.gauge, pn, t,
                       _wname(panel, w), ("wire", w.id))
            at_pad.setdefault(pr.key(), []).append((pn, t, ("wire", w.id)))
    for c in panel.cables:
        for k, pr in c.ends.items():
            i, _, side = k.partition(":")
            if not i.isdigit():
                continue
            pn = c.terminal_at(int(i), side)
            t = spec_of(pn)
            name = f"{c.ref}/{int(i) + 1}"
            _check_end(panel, add, pr, c.gauge, pn, t, name, ("cable", c.id))
            at_pad.setdefault(pr.key(), []).append((pn, t, ("cable", c.id)))

    # ---- entradas por borne y terminales dobles/triples -------------------
    for key, items in at_pad.items():
        dev = panel.device(key[0])
        if dev is None:
            continue
        label = f"{dev.ref}:{key[1]}"
        spec = dev.footprint.pad_spec(key[1])
        terms = [t for _, t, _ in items]
        n_entries = entries_for(terms)
        targets = [tg for _, _, tg in items] + [("device", dev.id)]
        if spec.max_entries and n_entries > spec.max_entries:
            add(ERROR, "pad-entries",
                "{0}: {1} terminals/wires in a terminal that admits {2}. Use "
                "a twin ferrule or a jumper.", label, n_entries,
                spec.max_entries, targets=targets, pads=[key])
        # dobles/triples: deben compartir el borne con 2/3 hilos
        by_pn: dict = {}
        for pn, t, tg in items:
            if t is not None and t.wires > 1:
                by_pn.setdefault(pn, []).append(tg)
        for pn, tgs in by_pn.items():
            ts = spec_of(pn)
            cap = ts.wires if ts else 1
            if len(tgs) % cap:
                add(WARNING, "term-multi",
                    "{0}: terminal {1} is for {2} wires but {3} wire(s) use "
                    "it there.", label, pn, cap, len(tgs), targets=tgs,
                    pads=[key])

    # ---- puentes enchufables ---------------------------------------------
    for j in panel.jumpers:
        devs = {pr.device for pr in j.pads}
        missing = [pr for pr in j.pads if panel.device(pr.device) is None]
        if missing:
            add(ERROR, "jumper-missing",
                "Jumper {0}: one of its terminals no longer exists.",
                j.label(), targets=[("jumper", j.id)])
        elif len(devs) < len(j.pads):
            add(WARNING, "jumper-same",
                "Jumper {0} joins two terminals of the same device.",
                j.label(), targets=[("jumper", j.id)])

    # ---- equipos sobre un riel DIN que no son de riel DIN -----------------
    for r in panel.rails:
        if r.kind != "din":
            continue
        for d in r.mounted(panel.devices):
            if not d.footprint.din_mountable():
                add(WARNING, "dev-mount",
                    "{0} ({1}) is not a DIN rail device but sits on a DIN "
                    "rail.", d.ref, d.part_number or "—",
                    targets=[("device", d.id)])

    # ---- equipos: fuera de la plancha y solapes ---------------------------
    boxes = []
    for d in panel.devices:
        if d.footprint.mount == "wall":
            continue        # conector de panel: va en la pared, no en la plancha
        w, h = d.size()
        if (d.x < -0.5 or d.y < -0.5 or d.x + w > panel.width + 0.5
                or d.y + h > panel.height + 0.5):
            add(WARNING, "dev-outside", "Device {0} is outside the plate.",
                d.ref, targets=[("device", d.id)])
        boxes.append((d, d.x, d.y, d.x + w, d.y + h))
    for i, (a, ax0, ay0, ax1, ay1) in enumerate(boxes):
        for b, bx0, by0, bx1, by1 in boxes[i + 1:]:
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox > 0.3 and oy > 0.3:
                add(WARNING, "dev-overlap", "Devices {0} and {1} overlap.",
                    a.ref, b.ref, targets=[("device", a.id), ("device", b.id)])

    # ---- manual completo --------------------------------------------------
    if panel.steps:
        ws, cs = panel.unassigned()
        js = panel.unassigned_jumpers()
        n = len(ws) + len(cs) + len(js)
        if n:
            add(WARNING, "no-step",
                "{0} wire(s)/cable(s)/jumper(s) are not in any step of the "
                "manual.", n,
                targets=[("wire", w.id) for w in ws]
                + [("cable", c.id) for c in cs]
                + [("jumper", j.id) for j in js])
    for c in panel.cables:
        free = sum(1 for i in range(len(c.conductor_colors))
                   if c.end(i, "A") is None and c.end(i, "B") is None)
        if free:
            add(INFO, "cable-free",
                "Cable {0}: {1} conductor(s) not landed on the plate.",
                c.ref, free, targets=[("cable", c.id)])
    return out


def _wname(panel, w) -> str:
    return (w.signal.strip()
            or f"{panel.pad_label(w.a)}→{panel.pad_label(w.b)}")


def _check_end(panel, add, pr, gauge, pn, t: Optional[TermSpec], name,
               target) -> None:
    dev = panel.device(pr.device)
    if dev is None:
        return
    label = f"{dev.ref}:{pr.pin}"
    spec = dev.footprint.pad_spec(pr.pin)
    tgs = [target]
    pad = [pr.key()]

    def add_(*a, **k):
        k.setdefault("pads", pad)
        add(*a, **k)
    # terminal vs calibre del hilo
    if t is not None:
        ok = awg_in_range(gauge, t.range)
        if ok is False:
            add_(ERROR, "term-gauge",
                "{0}: {1} AWG wire with terminal {2} for {3} AWG ({4}).",
                name, gauge, pn, fmt_awg_range(t.awg_from, t.awg_to), label,
                targets=tgs)
    # hilo vs borne
    ok = awg_in_range(gauge, spec.range)
    if ok is False:
        add_(ERROR, "pad-gauge",
            "{0}: {1} AWG wire, terminal {2} admits {3} AWG.",
            name, gauge, label, fmt_awg_range(spec.awg_from, spec.awg_to),
            targets=tgs + [("device", dev.id)])
    # tipo de terminal vs tipo de borne
    accepted = spec.accepted()
    ttype = t.type if t is not None else (TERM_BARE if not pn else None)
    if accepted is not None and ttype is not None and ttype not in accepted:
        add_(ERROR, "pad-type",
            "{0}: terminal {1} ({2}) does not accept {3}.",
            name, label, spec.type or "?", ttype or "bare wire",
            targets=tgs + [("device", dev.id)])
    # perno: ojo/horquilla de la medida del perno
    if t is not None and t.type in STUD_TERMS:
        ts, ps = stud_value(t.stud), stud_value(spec.stud)
        if ts is not None and ps is not None and abs(ts - ps) > 1e-6:
            add_(ERROR, "stud",
                "{0}: terminal {1} is for {2} but the stud of {3} is {4}.",
                name, pn, t.stud, label, spec.stud,
                targets=tgs + [("device", dev.id)])


# ===========================================================================
#  Ensamblaje del diagrama
# ===========================================================================
def check_harness(harness, find_terminal: TermLookup = None,
                  find_connector: TermLookup = None,
                  find_backshell: TermLookup = None) -> list[Issue]:
    """``find_connector(conn)`` devuelve el Part de librería del conector
    (para su lista de terminales compatibles)."""
    out: list[Issue] = []

    def add(sev, code, template, *args, targets=()):
        out.append(Issue(sev, code, template, tuple(args), "assembly",
                         harness.name, list(targets)))

    for conn in harness.connectors:
        if is_placeholder(conn.part_number):
            add(ERROR, "placeholder",
                "{0}: auxiliary connector {1}; replace it with a real "
                "part.", conn.ref, conn.part_number,
                targets=[("connector", conn.id)])

    unknown: set[str] = set()
    for conn in harness.connectors:
        pn = getattr(conn, "backshell", "")
        shell = find_backshell(pn) if pn and find_backshell else None
        elbow = getattr(conn, "backshell_adapter", "")
        part = find_backshell(elbow) if elbow and find_backshell else None
        if shell is not None and shell.is_adapter:
            add(WARNING, "backshell-fit",
                "{0}: {1} is an adapter; it goes on a backshell, not on the "
                "connector.", conn.ref, pn, targets=[("connector", conn.id)])
        elif elbow and (not pn or (part is not None
                                   and pn not in part.over)):
            add(WARNING, "backshell-fit",
                "{0}: adapter {1} needs a backshell that takes it.",
                conn.ref, elbow, targets=[("connector", conn.id)])
        cpart = find_connector(conn) if find_connector else None
        own = list(getattr(cpart, "compatible_backshells", []) or [])
        if shell is not None and not shell.is_adapter \
                and (own or shell.fits) \
                and pn not in own and conn.part_number not in shell.fits:
            add(WARNING, "backshell-fit",
                "{0}: backshell {1} is not made for {2}.", conn.ref, pn,
                conn.part_number, targets=[("connector", conn.id)])
    # hilos por pin
    per_pin: dict = {}
    for w in harness.wires:
        gauge, _ = harness.wire_style(w)
        for ep in (w.a, w.b):
            if ep.kind == "conn":
                per_pin.setdefault((ep.node, ep.port), []).append((w, gauge))

    for (cid, pid), lst in per_pin.items():
        conn = harness.connector_by_id(cid)
        pin = conn.pin_by_id(pid) if conn else None
        if conn is None or pin is None:
            continue
        label = f"{conn.ref}:{pin.number}"
        pn = conn.pin_terminal(pin)
        if pn in ("", "-"):
            continue
        part = find_terminal(pn) if find_terminal else None
        if part is None:
            if find_terminal is not None and pn not in unknown:
                unknown.add(pn)
                add(INFO, "term-unknown",
                    "Terminal {0} is not in the libraries: it cannot be "
                    "verified.", pn)
            continue
        t = TermSpec.from_part(part)
        tg = [("connector", conn.id)] + [("hwire", w.id) for w, _ in lst]
        cpart = find_connector(conn) if find_connector else None
        if cpart is not None and hasattr(cpart, "terminals_for_pin"):
            compat = [c for c in cpart.terminals_for_pin(pin.number) if c]
        else:
            compat = [c for c in (getattr(cpart, "compatible_terminals",
                                          None) or []) if c]
        for w, gauge in lst:
            if awg_in_range(gauge, t.range) is False:
                where = harness.endpoint_label(
                    w.b if w.a.node == cid else w.a) + " → " + label
                rng = fmt_awg_range(t.awg_from, t.awg_to)
                # un contacto intercambiable de esa cavidad que sí sirve
                alt = ""
                for c in compat:
                    other = find_terminal(c) if c != pn else None
                    if other is not None and awg_in_range(
                            gauge, TermSpec.from_part(other).range):
                        alt = c
                        break
                if alt:
                    add(ERROR, "term-gauge",
                        "{0}: {1} AWG wire with terminal {2} for {3} AWG "
                        "({4}); {5} is interchangeable there and fits.",
                        where, gauge, pn, rng, label, alt, targets=tg)
                else:
                    add(ERROR, "term-gauge",
                        "{0}: {1} AWG wire with terminal {2} for {3} AWG "
                        "({4}).", where, gauge, pn, rng, label, targets=tg)
        if len(lst) > t.wires:
            add(ERROR, "term-wires",
                "{0}: {1} wires in terminal {2}, which admits {3}.",
                label, len(lst), pn, t.wires, targets=tg)
        if compat and pn not in compat:
            add(WARNING, "term-compat",
                "{0}: terminal {1} is not in the compatible list of {2}.",
                label, pn, conn.part_number, targets=tg)
    return out


# ===========================================================================
def check_system(design, find_part: TermLookup = None,
                 find_mates: TermLookup = None) -> list[Issue]:
    """Sistema: en cada puerto con conector, el cable debe llevar la pareja
    del conector del bloque y tener pines para todos sus conductores."""
    out: list[Issue] = []

    def add(sev, code, template, *args, targets=()):
        out.append(Issue(sev, code, template, tuple(args), "system", "",
                         list(targets)))

    def part(pn):
        return find_part(pn) if (find_part and pn) else None

    def mates(pn):
        if find_mates is not None:
            return list(find_mates(pn) or [])
        p = part(pn)
        return list(getattr(p, "mating", None) or []) if p else []

    for b in design.blocks:
        for p in b.ports:
            if p.kind != PORT_GLAND:
                for pn in dict.fromkeys((p.part_number, p.mate)):
                    if is_placeholder(pn):
                        add(ERROR, "placeholder",
                            "{0}: auxiliary connector {1}; replace it with "
                            "a real part.", f"{b.ref}:{p.name}", pn,
                            targets=[("block", b.id), ("port", f"{b.id}:{p.id}")])
            # conector de cable en la pared de una caja, o de panel en un
            # cable
            for which in ("part_number", "mate"):
                if p.kind == PORT_GLAND and which == "part_number":
                    continue
                pn = getattr(p, which)
                pt = part(pn) if pn and not is_placeholder(pn) else None
                place = connector_place(b, p, which)
                if pt is None or fits_place(pt, place):
                    continue
                tg = [("block", b.id), ("port", f"{b.id}:{p.id}")]
                if place == PLACE_PANEL:
                    add(WARNING, "sys-place",
                        "{0}: {1} is a cable connector; the enclosure wall "
                        "takes a panel one.", f"{b.ref}:{p.name}", pn,
                        targets=tg)
                elif mount_class(pt) == MOUNT_SURFACE:
                    add(WARNING, "sys-place",
                        "{0}: {1} is a fixed (surface-mounted) connector; "
                        "it does not go on a cable.", f"{b.ref}:{p.name}",
                        pn, targets=tg)
                else:
                    add(WARNING, "sys-place",
                        "{0}: {1} is a panel connector; it does not go on "
                        "a cable.", f"{b.ref}:{p.name}", pn, targets=tg)
            if not design.port_used(b.id, p.id):
                add(INFO, "sys-port-free", "Port {0}:{1} has no cable.",
                    b.ref, p.name, targets=[("block", b.id), ("port", f"{b.id}:{p.id}")])
    for ln in design.links:
        n = len(ln.conductor_colors)
        for side in ("a", "b"):
            b, p = design.endpoint(ln, side)
            if b is None or p is None:
                continue
            tag = f"{b.ref}:{p.name}"
            if is_placeholder(p.part_number) or is_placeholder(p.mate):
                continue          # ya avisado arriba, por puerto
            _cable_fit(add, ln, part(cable_connector_pn(p)), tag,
                       [("link", ln.id), ("port", f"{b.id}:{p.id}")])
            if p.kind == PORT_GLAND:
                rng = gland_range(p.part_number)
                od = getattr(ln, "od_mm", 0) or 0
                if rng and od and not (rng[0] <= od <= rng[1]):
                    add(WARNING, "sys-gland-range",
                        "{0}: cable {1} is {2} mm but {3} clamps {4}–{5} "
                        "mm.", tag, ln.ref, f"{od:g}", p.part_number,
                        f"{rng[0]:g}", f"{rng[1]:g}",
                        targets=[("link", ln.id), ("port", f"{b.id}:{p.id}")])
                con = part(p.mate) if p.mate else None
                if con is not None and n and len(con.pins) < n:
                    add(ERROR, "sys-pins",
                        "Cable {0} has {1} conductors but {2} at {3} has {4} "
                        "pins.", ln.ref, n, con.part_number, tag,
                        len(con.pins), targets=[("link", ln.id), ("port", f"{b.id}:{p.id}")])
                continue
            if p.part_number and p.mate:
                ga = getattr(part(p.part_number), "gender", "")
                gb = getattr(part(p.mate), "gender", "")
                if ga and ga == gb:
                    add(WARNING, "sys-gender",
                        "{0}: {1} and {2} are both pins or both sockets.",
                        tag, p.part_number, p.mate,
                        targets=[("link", ln.id), ("port", f"{b.id}:{p.id}")])
            if p.part_number and not p.mate:
                own = mates(p.part_number)
                if own:
                    add(WARNING, "sys-mate-missing",
                        "{0}: the cable {1} gets {2} itself; its mating "
                        "connector is {3}.", tag, ln.ref, p.part_number,
                        ", ".join(own), targets=[("link", ln.id), ("port", f"{b.id}:{p.id}")])
            if p.part_number and p.mate:
                ma, mm = mates(p.part_number), mates(p.mate)
                if ma or mm:
                    ok = p.mate in ma or p.part_number in mm
                    if not ok:
                        add(WARNING, "sys-mate-mismatch",
                            "{0}: {1} does not mate with {2}.", tag,
                            p.mate, p.part_number,
                            targets=[("link", ln.id), ("port", f"{b.id}:{p.id}")])
            con = part(cable_connector_pn(p))
            if con is not None and n and len(con.pins) < n:
                add(ERROR, "sys-pins",
                    "Cable {0} has {1} conductors but {2} at {3} has {4} "
                    "pins.", ln.ref, n, con.part_number, tag, len(con.pins),
                    targets=[("link", ln.id), ("port", f"{b.id}:{p.id}")])
    return out


def _cable_fit(add, ln, con, tag: str, targets) -> None:
    """¿Entra el cable en el conector que lleva en ese extremo? El cable
    entero por su capuchón y cada conductor por el sello de su vía."""
    if con is None or not hasattr(con, "fit_mm"):
        return
    from .cablesize import cable_od, conductor_od
    od_max, w_min, w_max = con.fit_mm()
    od_min = con.cable_od_min()
    known = bool(getattr(ln, "od_mm", 0) or ln.conductor_colors)
    od = cable_od(ln)
    if od_min and known and od < od_min:
        add(WARNING, "sys-cable-fit",
            "{0}: cable {1} is {2} mm{3}; the gland of {4} needs at least "
            "{5} mm (it would not seal).", tag, ln.ref, f"{od:g}",
            "" if getattr(ln, "od_mm", 0) else ESTIMATED,
            con.part_number, f"{od_min:g}", targets=targets)
    if od_max:
        if known and od > od_max:
            add(ERROR, "sys-cable-fit",
                "{0}: cable {1} is {2} mm{3} but {4} takes up to {5} mm.",
                tag, ln.ref, f"{od:g}",
                "" if getattr(ln, "od_mm", 0) else ESTIMATED,
                con.part_number, f"{od_max:g}", targets=targets)
    if (w_min or w_max) and ln.conductor_colors:
        d = conductor_od(ln)
        est = "" if getattr(ln, "core_od_mm", 0) else ESTIMATED
        if w_max and d > w_max:
            add(ERROR, "sys-cable-fit",
                "{0}: the conductors of {1} are {2} mm{3} but the seals of "
                "{4} take up to {5} mm.", tag, ln.ref, f"{d:.2f}", est,
                con.part_number, f"{w_max:g}", targets=targets)
        elif w_min and d < w_min:
            add(WARNING, "sys-cable-fit",
                "{0}: the conductors of {1} are {2} mm{3}; the seals of {4} "
                "need at least {5} mm (they would not seal).", tag, ln.ref,
                f"{d:.2f}", est, con.part_number, f"{w_min:g}",
                targets=targets)


def check_project(project, find_terminal: TermLookup = None,
                  find_connector: TermLookup = None,
                  find_part: TermLookup = None,
                  find_mates: TermLookup = None,
                  find_backshell: TermLookup = None) -> list[Issue]:
    out: list[Issue] = []
    system = getattr(project, "system", None)
    if system is not None:
        out += check_system(system, find_part, find_mates)
        if system.links:
            for h in getattr(project, "assemblies", []):
                if not system.link_for_assembly(h.name) and (
                        h.connectors or h.cables):
                    out.append(Issue(
                        INFO, "sys-asm-orphan",
                        "Assembly {0} does not come from any cable of the "
                        "system.", (h.name,), "assembly", h.name, []))
    for h in getattr(project, "assemblies", []):
        out += check_harness(h, find_terminal, find_connector,
                             find_backshell)
    for p in getattr(project, "panels", []):
        out += check_panel(p, find_terminal)
    out.sort(key=lambda i: (SEVERITY_ORDER.get(i.severity, 9), i.scope_kind,
                            i.scope))
    return out


def apply_settings(issues: list[Issue], settings: dict | None) -> list[Issue]:
    """Aplica las severidades del proyecto (``{"severities": {code: sev}}``)
    y descarta las reglas ignoradas. Las exclusiones no se quitan aquí:
    la interfaz las muestra aparte (filtro "Exclusions")."""
    sev = (settings or {}).get("severities", {}) or {}
    out = []
    for i in issues:
        s = sev.get(i.code)
        if s == IGNORE:
            continue
        if s in SEVERITY_ORDER:
            i.severity = s
        out.append(i)
    out.sort(key=lambda i: (SEVERITY_ORDER.get(i.severity, 9), i.scope_kind,
                            i.scope))
    return out


def summary(issues: list[Issue]) -> tuple[int, int, int]:
    e = sum(1 for i in issues if i.severity == ERROR)
    w = sum(1 for i in issues if i.severity == WARNING)
    return e, w, len(issues) - e - w


__all__ = ["Issue", "ERROR", "WARNING", "INFO", "IGNORE", "RULES",
           "CATEGORIES", "RULE_CATEGORY", "normalize_settings",
           "is_excluded", "exclusion_comment", "exclude", "unexclude",
           "exclude_rule", "unexclude_rule", "rule_title",
           "check_panel", "check_harness", "check_project", "apply_settings",
           "summary", "awg_value"]
