"""Reportes derivados del modelo: BOM, tabla de corte y netlist.

Funciones puras sobre un Harness, sin dependencias de la GUI (QtCore no es
GUI: se usa solo para traducir las etiquetas visibles de los reportes; sin
traductor instalado devuelven el texto fuente en inglés).
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field

from . import fields as _fields
from . import textvars
from .harness import ASSEMBLY_FIELDS, Endpoint, Harness
from .library import strip_length


# el modelo no depende de Qt: la interfaz le pasa su traductor
# (i18n.py, con QCoreApplication.translate); sin él, los textos en inglés
_translate = {"fn": lambda context, text: text}


def set_translator(fn) -> None:
    """``fn(contexto, texto) -> texto traducido``; None = sin traducir."""
    _translate["fn"] = fn or (lambda context, text: text)


def _tr(text: str) -> str:
    """Traduce una etiqueta de reporte (contexto "reports"; los marcadores
    para lupdate viven en i18n.py)."""
    return _translate["fn"]("reports", text)


@dataclass
class BomRow:
    category: str
    item: str
    description: str
    qty: float
    unit: str
    level: int = 0   # 0 = fila normal, 1 = subitem (indentado)
    fields: dict = field(default_factory=dict)   # campos de usuario


def _params(comp, h=None) -> dict:
    """Campos de usuario del componente, con sus variables (${REF},
    ${X1:Precio}…) ya resueltas."""
    return {str(k): textvars.expand(str(v), harness=h, comp=comp) for k, v in
            (getattr(comp, "params", None) or {}).items()}


def _lib(kind: str, pn: str) -> dict:
    return {str(k): str(v) for k, v in
            _fields.library_params(kind, pn).items()}


def _fields_key(f: dict) -> tuple:
    return tuple(sorted(f.items()))


def bom_field_names(rows: list[BomRow], names=()) -> list[str]:
    """Columnas de campos de usuario de una lista de materiales: solo las
    pedidas (plantillas globales y del proyecto). Las notas internas de
    las librerías no aparecen, y sin plantillas el formato es el de
    siempre."""
    return _fields.names_from((), names)


def bill_of_materials(h: Harness) -> list[BomRow]:
    rows: list[BomRow] = []

    # conectores: un renglón por instancia + terminales como subitems
    for c in sorted(h.connectors, key=lambda x: x.ref):
        pn = c.part_number or _tr("(no PN)")
        item_label = f"{c.ref}  —  {pn}"
        desc = " · ".join(x for x in (c.manufacturer, c.description,
                                      c.location) if x)
        rows.append(BomRow(_tr("Connector"), item_label, desc, 1,
                           _tr("pc"), level=0, fields=_params(c, h)))
        if c.backshell:
            rows.append(BomRow("  ↳ " + _tr("Backshell"), c.backshell, "",
                               1, _tr("pc"), level=1,
                               fields=_lib("backshell", c.backshell)))
        if c.backshell_adapter:
            rows.append(BomRow("  ↳ " + _tr("Backshell adapter"),
                               c.backshell_adapter, "", 1, _tr("pc"),
                               level=1, fields=_lib("backshell",
                                                    c.backshell_adapter)))
        term_sub: dict[tuple[str, str], int] = defaultdict(int)
        for p in c.pins:
            term = c.pin_terminal(p)
            if term:
                is_default = not p.terminal.strip()
                tdesc = c.terminal_desc if is_default else ""
                term_sub[(term, tdesc)] += 1
        for (term, tdesc), qty in sorted(term_sub.items()):
            rows.append(BomRow("  ↳ " + _tr("Terminal"), term, tdesc, qty,
                               _tr("pc"), level=1,
                               fields=_lib("terminal", term)))

    rows += _cable_wire_rows(h)
    return rows


def _cable_wire_rows(h: Harness) -> list[BomRow]:
    """Filas de cables fisicos, cortes y hilos sueltos (comunes a ambos BOM)."""
    rows: list[BomRow] = []
    # cables fisicos por (part_number, campos): la misma pieza con
    # otro proveedor o precio va en su propia fila
    cab_qty: dict[tuple, int] = defaultdict(int)
    cab_len: dict[tuple, float] = defaultdict(float)
    cab_desc: dict[tuple, str] = {}
    cab_fields: dict[tuple, dict] = {}
    for c in h.cables:
        f = _params(c, h)
        key = (c.part_number or _tr("(cable without PN)"), _fields_key(f))
        cab_fields[key] = f
        cab_qty[key] += 1
        cab_len[key] += c.length_mm
        cab_desc[key] = _tr("{0} wires AWG{1} · {2}").format(
            c.conductor_count, c.gauge, c.description).strip()
    for key, qty in sorted(cab_qty.items()):
        pn, _f = key
        desc = f"{qty}x · {cab_desc.get(key, '')}".strip()
        rows.append(BomRow(_tr("Cable"), pn, desc,
                           round(cab_len[key] / 1000.0, 3), "m",
                           fields=cab_fields[key]))

    # hilos sueltos / puenteos
    #   - con cable de origen: se acumula la longitud consumida de ese cable
    #     de stock (de el se cortan los conductores).
    #   - sin origen: linea de "hilo suelto" por AWG/color.
    #
    # CORTE FISICO: los conductores que salen del MISMO corte del cable de
    # stock cuentan UNA sola vez como el MAXIMO de sus longitudes, no la suma.
    # Asi, 3 cm amarillo + 2 cm negro de un AWG22 4H = 3 cm de ese cable.
    #
    # Agrupacion = (cable de origen, grupo de corte). Por defecto el grupo de
    # corte esta vacio, asi que TODO lo sacado del mismo cable se considera un
    # solo corte (el maximo). Si de un mismo cable haces cortes realmente
    # separados, asignales etiquetas distintas en "grupo de corte".
    cut_lengths: dict[tuple, list[float]] = defaultdict(list)   # (src, grupo) -> [largos]
    src_conductors: dict[str, int] = defaultdict(int)
    loose_len: dict[tuple, float] = defaultdict(float)
    loose_qty: dict[tuple, int] = defaultdict(int)
    for w in h.wires:
        if not w.is_loose:
            continue
        if w.source_cable:
            key = (w.source_cable, w.cut_group)
            cut_lengths[key].append(w.total_length_mm)
            src_conductors[w.source_cable] += 1
            continue
        g, col = h.wire_style(w)
        loose_len[(g, col)] += w.total_length_mm
        loose_qty[(g, col)] += 1

    # un corte por (cable, grupo de corte); consume el maximo de sus patas
    src_len: dict[str, float] = defaultdict(float)
    src_cuts: dict[str, int] = defaultdict(int)
    for (src, _grp), lengths in cut_lengths.items():
        src_len[src] += max(lengths)
        src_cuts[src] += 1
    for src, length in sorted(src_len.items()):
        rows.append(BomRow(
            _tr("Cable (to cut)"), src,
            _tr("{0} cut(s) · {1} conductors").format(
                src_cuts[src], src_conductors[src]),
            round(length / 1000.0, 3), "m", fields=_lib("cable", src)))
    for (g, col), length in sorted(loose_len.items()):
        rows.append(BomRow(_tr("Loose wire"), f"AWG {g} {col}",
                           _tr("{0} piece(s)").format(loose_qty[(g, col)]),
                           round(length / 1000.0, 3), "m"))
    return rows


def purchase_bom(h: Harness) -> list[BomRow]:
    """BOM de **compras**: cantidades totales por part number, sin desglose por
    conector (los conectores iguales se suman y los terminales se totalizan)."""
    rows: list[BomRow] = []

    # conectores sumados por (PN, campos): la misma pieza con otro
    # proveedor o precio va en su propia fila
    conn_qty: dict[tuple, int] = defaultdict(int)
    conn_desc: dict[tuple, str] = {}
    conn_fields: dict[tuple, dict] = {}
    for c in h.connectors:
        f = _params(c, h)
        key = (c.part_number or _tr("(no PN)"), _fields_key(f))
        conn_fields[key] = f
        conn_qty[key] += 1
        conn_desc[key] = " · ".join(x for x in (c.manufacturer, c.description) if x)
    for key, qty in sorted(conn_qty.items()):
        pn, _f = key
        rows.append(BomRow(_tr("Connector"), pn, conn_desc[key],
                           qty, _tr("pc"), fields=conn_fields[key]))

    shells: dict[str, int] = defaultdict(int)
    for c in h.connectors:
        if c.backshell:
            shells[c.backshell] += 1
    for pn, qty in sorted(shells.items()):
        rows.append(BomRow(_tr("Backshell"), pn, "", qty, _tr("pc"),
                           fields=_lib("backshell", pn)))
    adapters: dict[str, int] = defaultdict(int)
    for c in h.connectors:
        if c.backshell_adapter:
            adapters[c.backshell_adapter] += 1
    for pn, qty in sorted(adapters.items()):
        rows.append(BomRow(_tr("Backshell adapter"), pn, "", qty,
                           _tr("pc"), fields=_lib("backshell", pn)))

    # terminales totalizados por PN (de los pines de los conectores)
    term_qty: dict[str, int] = defaultdict(int)
    term_desc: dict[str, str] = {}
    for c in h.connectors:
        for p in c.pins:
            term = c.pin_terminal(p)
            if not term:
                continue
            term_qty[term] += 1
            if not p.terminal.strip() and term not in term_desc:
                term_desc[term] = c.terminal_desc
    for pn, qty in sorted(term_qty.items()):
        rows.append(BomRow(_tr("Terminal"), pn, term_desc.get(pn, ""),
                           qty, _tr("pc"), fields=_lib("terminal", pn)))

    rows += _cable_wire_rows(h)
    return rows


def assembly_block_rows(h: Harness) -> list[dict]:
    """Filas estructuradas para el cajetín de ensamblaje: cada conector con sus
    terminales indentados debajo, y luego los cables del ensamblaje. Cada fila
    lleva item, pn, desc, cant, level (0=conector/cable, 1=terminal) y los
    parámetros personalizados del componente aplanados (clave->valor)."""
    out: list[dict] = []
    for c in sorted(h.connectors, key=lambda x: x.ref):
        row = {"item": c.ref, "pn": c.part_number or "",
               "desc": c.description or "", "cant": "", "level": 0}
        row.update(_params(c, h))
        out.append(row)
        if c.backshell:
            out.append({"item": f"↳ {c.backshell}", "pn": "",
                        "desc": _tr("Backshell"), "cant": 1, "level": 1})
        if c.backshell_adapter:
            out.append({"item": f"↳ {c.backshell_adapter}",
                        "pn": "", "desc": _tr("Backshell adapter"),
                        "cant": 1, "level": 1})
        tq: dict[str, int] = defaultdict(int)
        td: dict[str, str] = {}
        for p in c.pins:
            term = c.pin_terminal(p)
            if not term:
                continue
            tq[term] += 1
            if term not in td:
                td[term] = c.terminal_desc if not p.terminal.strip() else ""
        for term, qty in sorted(tq.items()):
            out.append({"item": f"↳ {term}", "pn": "",
                        "desc": td.get(term, ""), "cant": qty, "level": 1})
    for cab in sorted(h.cables, key=lambda x: x.ref):
        length = f"{cab.length_mm / 1000:.2f} m" if cab.length_mm else ""
        row = {"item": cab.ref, "pn": cab.part_number or "",
               "desc": cab.type_label(), "cant": length, "level": 0}
        row.update(_params(cab, h))
        out.append(row)
    return out


def assembly_field_options(h: Harness,
                           general_fields: list[str] | None = None) -> list[tuple]:
    """Campos disponibles para el cajetín: los de fábrica + los campos
    generales del proyecto (aunque estén vacíos) + los parámetros
    personalizados presentes en conectores/cables del ensamblaje."""
    opts = list(ASSEMBLY_FIELDS)
    known = {k for k, _ in opts}
    for key in (general_fields or []):
        if key not in known:
            known.add(key)
            opts.append((key, key))
    extra: list[str] = []
    for comp in list(h.connectors) + list(h.cables):
        for key in (getattr(comp, "params", {}) or {}):
            if key not in known:
                known.add(key)
                extra.append(key)
    opts += [(k, k) for k in sorted(extra)]
    return opts


@dataclass
class CutRow:
    cable: str
    signal: str
    gauge: str
    color: str
    length_mm: float
    from_end: str
    to_end: str
    strip_a: float = 0.0     # largo de pelado en cada punta (0 = sin dato)
    strip_b: float = 0.0

    @property
    def strip_text(self) -> str:
        return strip_pair_text(self.strip_a, self.strip_b)


def strip_pair_text(a: float, b: float) -> str:
    """'7', '7 / 10', '7 / —' o '' según el pelado de las dos puntas (mm)."""
    if not a and not b:
        return ""
    if a == b:
        return f"{a:g}"
    return " / ".join(f"{v:g}" if v else "—" for v in (a, b))


def _end_terminal(h: Harness, ep) -> str:
    """PN efectivo del terminal en un extremo (vacío si no es un pin)."""
    if ep is None or ep.kind != "conn":
        return ""
    c = h.connector_by_id(ep.node)
    p = c.pin_by_id(ep.port) if c else None
    return c.pin_terminal(p) if (c and p) else ""


def _strip(h: Harness, ep) -> float:
    return strip_length(_end_terminal(h, ep))


def cut_list(h: Harness) -> list[CutRow]:
    rows: list[CutRow] = []

    # un renglon por conductor de cable conectado (estilo WireViz)
    for cab in h.cables:
        for i in range(cab.conductor_count):
            left = h.counterpart(cab.id, f"{i}:L")
            right = h.counterpart(cab.id, f"{i}:R")
            if not left and not right:
                continue
            from_end = h.endpoint_label(left) if left else f"{cab.ref}:{i+1}L"
            to_end = h.endpoint_label(right) if right else f"{cab.ref}:{i+1}R"
            rows.append(CutRow(
                cable=f"{cab.ref}:{i+1}", signal="",
                gauge=cab.gauge, color=cab.conductor_color(i),
                length_mm=cab.length_mm, from_end=from_end, to_end=to_end,
                strip_a=_strip(h, left), strip_b=_strip(h, right)))

    # hilos sueltos / puenteos (conector-conector)
    for w in h.wires:
        if not w.is_loose:
            continue
        g, col = h.wire_style(w)
        cable = w.source_cable or (_tr("JUMPER") if w.is_jumper else "")
        signal = w.signal
        if w.is_jumper and w.extra_length_mm:
            signal = (signal + " " if signal else "") + f"(+{w.extra_length_mm:.0f}mm)"
        rows.append(CutRow(
            cable=cable, signal=signal, gauge=g, color=col,
            length_mm=w.total_length_mm,
            from_end=h.endpoint_label(w.a), to_end=h.endpoint_label(w.b),
            strip_a=_strip(h, w.a), strip_b=_strip(h, w.b)))

    rows.sort(key=lambda r: (r.cable, r.gauge, r.color, r.from_end))
    return rows


def netlist(h: Harness) -> list[tuple[str, list[str]]]:
    # nombre de senal por pin
    pin_name: dict[tuple, str] = {}
    for c in h.connectors:
        for p in c.pins:
            if p.name:
                pin_name[("conn", c.id, p.id)] = p.name

    out: list[tuple[str, list[str]]] = []
    for i, net in enumerate(h.nets(), start=1):
        labels = sorted(h.endpoint_label(Endpoint(*k)) for k in net)
        name = next((pin_name[k] for k in net if k in pin_name), f"NET{i}")
        out.append((name, labels))
    out.sort(key=lambda t: t[0])
    return out


# ----- hojas de armado (modo Armado, una por cable) --------------------

@dataclass
class BuildEnd:
    """Un extremo de conductor en la hoja de armado."""
    label: str = ""          # "J1:1" (vacío = conductor sin conectar)
    terminal: str = ""       # PN efectivo del terminal/contacto (o vacío)
    strip_mm: float = 0.0    # largo de pelado de esa punta (0 = sin dato)


@dataclass
class BuildRow:
    index: int               # número de conductor (1-based) o correlativo
    color: str
    gauge: str
    signal: str
    length_mm: float
    a: BuildEnd
    b: BuildEnd
    origin: str = ""         # hilos sueltos: cable de origen o "JUMPER"


@dataclass
class BuildSheet:
    """Instrucción de fabricación de UN cable físico (o de los hilos
    sueltos/puenteos del ensamblaje). Se genera del diagrama: misma fuente
    de verdad, otra representación (como esquema→PCB)."""
    kind: str                # "cable" | "loose"
    ref: str = ""            # "C1" (vacío en la hoja de sueltos)
    cable_type: str = ""
    gauge: str = ""
    length_mm: float = 0.0
    rows: list[BuildRow] = field(default_factory=list)
    shield: str = ""         # pantalla del cable ("", "foil", "braid"…)
    twist: int = 0           # conductores por grupo trenzado
    # backshell (y codo) de cada conector al que llega el cable:
    # [(ref, backshell, adaptador)]
    shells: list = field(default_factory=list)


def _end_info(h: Harness, ep) -> BuildEnd:
    if ep is None:
        return BuildEnd()
    if ep.kind == "conn":
        c = h.connector_by_id(ep.node)
        p = c.pin_by_id(ep.port) if c else None
        term = c.pin_terminal(p) if (c and p) else ""
        return BuildEnd(label=h.endpoint_label(ep), terminal=term,
                        strip_mm=strip_length(term))
    return BuildEnd(label=h.endpoint_label(ep))


def build_sheets(h: Harness) -> list[BuildSheet]:
    """Una hoja por cable colocado (con al menos un conductor conectado) más,
    si los hay, una hoja final con los hilos sueltos/puenteos."""
    sheets: list[BuildSheet] = []

    for cab in h.cables:
        rows: list[BuildRow] = []
        connected = False
        for i in range(cab.conductor_count):
            left = h.counterpart(cab.id, f"{i}:L")
            right = h.counterpart(cab.id, f"{i}:R")
            connected = connected or bool(left or right)
            signal = ""
            for side in ("L", "R"):
                for w in h.wires_on_port(cab.id, f"{i}:{side}"):
                    signal = signal or w.signal
            rows.append(BuildRow(
                index=i + 1, color=cab.conductor_color(i), gauge=cab.gauge,
                signal=signal, length_mm=cab.length_mm,
                a=_end_info(h, left), b=_end_info(h, right)))
        if connected:
            ids = [ep.node for i in range(cab.conductor_count)
                   for side in ("L", "R")
                   for ep in [h.counterpart(cab.id, f"{i}:{side}")]
                   if ep is not None and ep.kind == "conn"]
            shells = [(c.ref, c.backshell, c.backshell_adapter)
                      for cid in dict.fromkeys(ids)
                      for c in [h.connector_by_id(cid)]
                      if c is not None and c.backshell]
            sheets.append(BuildSheet(
                kind="cable", ref=cab.ref, cable_type=cab.cable_type,
                gauge=cab.gauge, length_mm=cab.length_mm, rows=rows,
                shield=cab.shield, twist=cab.twist, shells=shells))

    loose: list[BuildRow] = []
    for w in h.wires:
        if not w.is_loose:
            continue
        g, col = h.wire_style(w)
        origin = w.source_cable or (_tr("JUMPER") if w.is_jumper else "")
        loose.append(BuildRow(
            index=len(loose) + 1, color=col, gauge=g, signal=w.signal,
            length_mm=w.total_length_mm,
            a=_end_info(h, w.a), b=_end_info(h, w.b), origin=origin))
    if loose:
        sheets.append(BuildSheet(kind="loose", rows=loose))
    return sheets


# ----- hojas de crimpado (una por puenteo / red electrica) -------------

@dataclass
class CrimpTerm:
    """Extremo a crimpear: pin de conector con su terminal efectivo. Lleva los
    datos de catálogo del conector (imagen por nickname+ruta relativa) para
    que la vista pueda dibujarlo; la imagen del TERMINAL se resuelve por PN
    desde las librerías registradas (solo se muestra en esta vista)."""
    conn_ref: str
    pin: str
    pin_name: str = ""
    terminal: str = ""        # PN efectivo del terminal ("" = sin terminal)
    strip_mm: float = 0.0     # largo de pelado del terminal (0 = sin dato)
    conn_pn: str = ""
    conn_desc: str = ""
    conn_library: str = ""
    conn_image: str = ""


@dataclass
class CrimpSeg:
    """Tramo físico de un ramal: un hilo suelto o un conductor de cable."""
    kind: str                 # "wire" | "cable"
    color: str
    gauge: str
    length_mm: float
    ref: str = ""             # cable: "W1" (vacío en hilos sueltos)
    detail: str = ""          # cable: tipo legible; hilo: cable de origen


@dataclass
class CrimpBranch:
    """Ramal desde la zona de empalmes hacia un extremo."""
    segs: list[CrimpSeg] = field(default_factory=list)
    end: CrimpTerm | None = None   # None = ramal que muere sin conector


@dataclass
class CrimpSheet:
    """Instrucción de crimpado de UNA red eléctrica (puenteo): sus extremos
    con conector+terminal y los tramos que los unen. ``splices`` vacío =
    red en cadena (se dibuja lineal con ``chain``); con empalmes se dibujan
    ``branches`` alrededor de la zona de empalmes."""
    title: str
    signal: str = ""
    splices: list[str] = field(default_factory=list)
    chain: list = field(default_factory=list)      # CrimpTerm|None y CrimpSeg alternados
    branches: list[CrimpBranch] = field(default_factory=list)


def _crimp_term(h: Harness, key) -> CrimpTerm | None:
    _, node, port = key
    c = h.connector_by_id(node)
    p = c.pin_by_id(port) if c else None
    if not c or not p:
        return None
    term = c.pin_terminal(p)
    return CrimpTerm(
        conn_ref=c.ref, pin=p.number, pin_name=p.name,
        terminal=term, strip_mm=strip_length(term), conn_pn=c.part_number,
        conn_desc=c.description, conn_library=c.library, conn_image=c.image)


def _net_edges(h: Harness, keys: set) -> list[tuple]:
    """Aristas físicas de la red: (key_a, key_b, CrimpSeg)."""
    edges: list[tuple] = []
    for w in h.wires:
        ka, kb = w.a.key(), w.b.key()
        if ka in keys and kb in keys:
            g, col = h.wire_style(w)
            edges.append((ka, kb, CrimpSeg(
                "wire", col, g, w.total_length_mm, "", w.source_cable)))
    for cab in h.cables:
        for i in range(cab.conductor_count):
            kl = ("cable", cab.id, f"{i}:L")
            kr = ("cable", cab.id, f"{i}:R")
            if kl in keys and kr in keys:
                edges.append((kl, kr, CrimpSeg(
                    "cable", cab.conductor_color(i), cab.gauge,
                    cab.length_mm, cab.ref, cab.type_label())))
    return edges


def crimp_sheets(h: Harness) -> list[CrimpSheet]:
    """Una hoja por red eléctrica con al menos un pin de conector: el detalle
    de crimpado de cada puenteo (extremos, terminales, tramos y empalmes).
    Se genera del diagrama, como las hojas de armado (misma fuente de
    verdad). Redes sin empalme salen como CADENA (extremo·tramos·extremo,
    con pines intermedios si un pin encadena dos hilos); redes con empalme
    salen como RAMALES desde la zona de empalmes."""

    sheets: list[CrimpSheet] = []
    for i, net in enumerate(h.nets(), start=1):
        keys = set(net)
        if not any(k[0] == "conn" for k in keys):
            continue
        edges = _net_edges(h, keys)
        if not edges:
            continue

        adj: dict[tuple, list[int]] = defaultdict(list)
        for ei, (ka, kb, _seg) in enumerate(edges):
            adj[ka].append(ei)
            adj[kb].append(ei)

        def other_end(ei: int, k):
            ka, kb, _ = edges[ei]
            return kb if k == ka else ka

        # nombre de la red: primera señal encontrada (hilo o pin) o NET n
        signal = ""
        for w in h.wires:
            if w.a.key() in keys and w.signal:
                signal = w.signal
                break
        if not signal:
            for k in sorted(k for k in keys if k[0] == "conn"):
                c = h.connector_by_id(k[1])
                p = c.pin_by_id(k[2]) if c else None
                if p and p.name:
                    signal = p.name
                    break
        title = signal or f"NET{i}"

        splice_keys = sorted(
            (k for k in keys if k[0] == "splice"),
            key=lambda k: h.endpoint_label(Endpoint(*k)))
        splice_refs = [h.endpoint_label(Endpoint(*k)) for k in splice_keys]
        visited: set[int] = set()

        def walk(start_key, first_edge: int):
            """Recorre desde ``start_key`` por ``first_edge`` hasta un pin de
            conector, otro empalme o un extremo muerto. Devuelve (segs, key
            final o None)."""
            segs: list[CrimpSeg] = []
            cur = start_key
            ei = first_edge
            while True:
                visited.add(ei)
                segs.append(edges[ei][2])
                cur = other_end(ei, cur)
                if cur[0] in ("conn", "splice"):
                    return segs, cur
                nxt = [e for e in adj[cur] if e not in visited]
                if not nxt:
                    return segs, None
                ei = nxt[0]

        if splice_keys:
            branches: list[CrimpBranch] = []
            for sk in splice_keys:
                for ei in adj[sk]:
                    if ei in visited:
                        continue
                    segs, endk = walk(sk, ei)
                    if endk is not None and endk[0] == "splice":
                        continue    # unión interna entre empalmes: dentro de la zona
                    end = _crimp_term(h, endk) if endk else None
                    branches.append(CrimpBranch(segs=segs, end=end))
            branches.sort(key=lambda b: (b.end is None,
                                         (b.end.conn_ref, b.end.pin) if b.end else ("", "")))
            sheets.append(CrimpSheet(title=title, signal=signal,
                                     splices=splice_refs, branches=branches))
            continue

        # red en cadena: arrancar en un pin con UNA sola arista (o cualquiera)
        conn_keys = sorted((k for k in keys if k[0] == "conn"),
                           key=lambda k: h.endpoint_label(Endpoint(*k)))
        start = next((k for k in conn_keys if len(adj[k]) == 1), conn_keys[0])
        chain: list = [_crimp_term(h, start)]
        cur = start
        while True:
            nxt = [e for e in adj[cur] if e not in visited]
            if not nxt:
                break
            segs, endk = walk(cur, nxt[0])
            chain.extend(segs)
            chain.append(_crimp_term(h, endk) if endk else None)
            if endk is None:
                break
            cur = endk
        sheets.append(CrimpSheet(title=title, signal=signal, chain=chain))
    return sheets


# ----- exportadores CSV ------------------------------------------------

def bom_to_csv(h: Harness, names=None) -> str:
    """``names``: campos de usuario que van como columnas aunque estén
    vacíos (por defecto, los globales)."""
    return _bom_csv(bill_of_materials(h), _tr("Item"), names)


def purchase_bom_to_csv(h: Harness, names=None) -> str:
    return _bom_csv(purchase_bom(h), "PartNumber", names)


def _bom_csv(rows: list[BomRow], item_head: str, names) -> str:
    keys = bom_field_names(rows, _fields.global_templates()
                           if names is None else names)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_tr("Category"), item_head, _tr("Description"),
                _tr("Quantity"), _tr("Unit")] + keys)
    for r in rows:
        w.writerow([r.category, r.item, r.description, r.qty, r.unit]
                   + [r.fields.get(k, "") for k in keys])
    return buf.getvalue()


def cut_list_to_csv(h: Harness) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_tr("Cable"), _tr("Signal"), "AWG", _tr("Color"),
                _tr("Length(mm)"), _tr("From"), _tr("To"),
                _tr("Strip (mm)")])
    for r in cut_list(h):
        w.writerow([r.cable, r.signal, r.gauge, r.color, r.length_mm,
                    r.from_end, r.to_end, r.strip_text])
    return buf.getvalue()


def netlist_to_csv(h: Harness) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Net", _tr("Pins")])
    for name, labels in netlist(h):
        w.writerow([name, " , ".join(labels)])
    return buf.getvalue()
