"""Lectura de un gabinete dibujado en Inkscape (SVG).

Convención (todo opcional salvo el tamaño de la página):

* La **página** es el contorno exterior del gabinete: su ancho y alto
  (en mm, cm, in, pt o px a 96 ppp) son las medidas del gabinete. En
  Inkscape: *Documento → Ajustar página al dibujo*.
* Un rectángulo con id o etiqueta ``plancha`` (o ``plate``) marca la plancha
  de montaje: de él salen su ancho y alto.
* Las **salidas de cable** son círculos, elipses o rectángulos dentro de una
  capa o grupo llamado ``puertos`` (o ``ports``), o cuya etiqueta empiece
  con ``puerto`` / ``port``. La etiqueta da el nombre y la pieza:
  ``PG1 PG13.5``, ``X1 M20``, ``J1 DT04-4P``. El lado sale del borde más
  cercano al centro de la marca y la posición, de su distancia al inicio de
  ese lado (desde la izquierda arriba y abajo, desde arriba en los costados).
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

_SVG = "{http://www.w3.org/2000/svg}"
_INK = "{http://www.inkscape.org/namespaces/inkscape}"

_UNITS = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72.0,
          "pc": 25.4 / 6.0, "px": 25.4 / 96.0, "": 25.4 / 96.0}

_PLATE_NAMES = ("plancha", "plate", "mounting-plate", "placa")
_PORT_GROUPS = ("puertos", "ports", "salidas")
_PORT_PREFIXES = ("puerto", "port")
_GLAND_RE = re.compile(r"^(PG\s?\d+(\.\d+)?|M\d+|NPT.*)$", re.I)


def _length_mm(v: str | None) -> float | None:
    if not v:
        return None
    m = re.match(r"\s*([-+]?[\d.]+(?:e[-+]?\d+)?)\s*([a-z%]*)", v, re.I)
    if not m or m.group(2) == "%":
        return None
    unit = m.group(2).lower()
    if unit not in _UNITS:
        return None
    return float(m.group(1)) * _UNITS[unit]


# ----------------------------------------------------------- transformadas
def _mul(a, b):
    """Producto de matrices afines (a, b, c, d, e, f) como en SVG."""
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4],
            a[1] * b[4] + a[3] * b[5] + a[5])


_IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _parse_transform(t: str | None):
    m = _IDENT
    if not t:
        return m
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", t):
        v = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "translate":
            k = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale":
            k = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "matrix" and len(v) == 6:
            k = tuple(v)
        elif name == "rotate":
            a = math.radians(v[0])
            r = (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)
            if len(v) == 3:
                k = _mul(_mul((1, 0, 0, 1, v[1], v[2]), r),
                         (1, 0, 0, 1, -v[1], -v[2]))
            else:
                k = r
        else:
            continue
        m = _mul(m, k)
    return m


def _apply(m, x, y):
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _num(el, k, default=0.0) -> float:
    try:
        return float(re.match(r"[-+]?[\d.]+(?:e[-+]?\d+)?",
                              el.get(k, "")).group(0))
    except (AttributeError, ValueError):
        return default


def _bbox(el, m):
    """Caja (x0, y0, x1, y1) en unidades de usuario del documento."""
    tag = el.tag.replace(_SVG, "")
    if tag == "rect":
        x, y = _num(el, "x"), _num(el, "y")
        pts = [(x, y), (x + _num(el, "width"), y),
               (x, y + _num(el, "height")),
               (x + _num(el, "width"), y + _num(el, "height"))]
    elif tag == "circle":
        cx, cy, r = _num(el, "cx"), _num(el, "cy"), _num(el, "r")
        pts = [(cx - r, cy - r), (cx + r, cy + r), (cx - r, cy + r),
               (cx + r, cy - r)]
    elif tag == "ellipse":
        cx, cy = _num(el, "cx"), _num(el, "cy")
        rx, ry = _num(el, "rx"), _num(el, "ry")
        pts = [(cx - rx, cy - ry), (cx + rx, cy + ry), (cx - rx, cy + ry),
               (cx + rx, cy - ry)]
    else:
        return None
    tp = [_apply(m, x, y) for x, y in pts]
    xs, ys = [p[0] for p in tp], [p[1] for p in tp]
    return min(xs), min(ys), max(xs), max(ys)


def _label(el) -> str:
    return (el.get(_INK + "label") or el.get("id") or "").strip()


# ------------------------------------------------------------------ lectura
def parse_enclosure_svg(path: str) -> dict:
    """Lee el SVG y devuelve ``{"width", "height", "plate_w", "plate_h",
    "ports": [...], "warnings": [...]}`` con medidas en mm."""
    root = ET.parse(path).getroot()
    warnings: list[str] = []
    vb = [float(x) for x in re.split(r"[\s,]+",
                                     (root.get("viewBox") or "").strip())
          if x] or None
    w_mm, h_mm = _length_mm(root.get("width")), _length_mm(root.get("height"))
    if vb and len(vb) == 4:
        vx, vy, vw, vh = vb
        if w_mm is None and h_mm is None:
            w_mm, h_mm = vw * _UNITS["px"], vh * _UNITS["px"]
            warnings.append("no-units")
        elif w_mm is None:
            w_mm = h_mm * vw / vh
        elif h_mm is None:
            h_mm = w_mm * vh / vw
        sx, sy = w_mm / vw, h_mm / vh
    else:
        vx = vy = 0.0
        if w_mm is None or h_mm is None:
            raise ValueError("SVG sin tamaño de página")
        # sin viewBox las unidades de usuario son px
        sx = sy = _UNITS["px"]

    if w_mm is None or h_mm is None:
        raise ValueError("SVG sin tamaño de página")

    def to_mm(x, y):
        return (x - vx) * sx, (y - vy) * sy

    plate = None
    marks = []

    def walk(el, m, in_ports):
        m = _mul(m, _parse_transform(el.get("transform")))
        lab = _label(el)
        low = lab.lower()
        tag = el.tag.replace(_SVG, "")
        if tag in ("g", "svg"):
            sub_ports = in_ports or low in _PORT_GROUPS
            for ch in el:
                walk(ch, m, sub_ports)
            return
        bb = _bbox(el, m)
        if bb is None:
            return
        nonlocal plate
        if low in _PLATE_NAMES:
            plate = bb
            return
        if in_ports or low.startswith(_PORT_PREFIXES):
            marks.append((lab, bb))

    for ch in root:
        walk(ch, _IDENT, False)

    out = {"width": round(w_mm, 1), "height": round(h_mm, 1),
           "plate_w": 0.0, "plate_h": 0.0, "ports": [],
           "warnings": warnings}
    if plate is not None:
        x0, y0 = to_mm(plate[0], plate[1])
        x1, y1 = to_mm(plate[2], plate[3])
        out["plate_w"], out["plate_h"] = round(x1 - x0, 1), round(y1 - y0, 1)
    used: set[str] = set()
    counters = {"gland": 0, "bulkhead": 0}
    for lab, bb in marks:
        cx, cy = to_mm((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        d = {"left": cx, "right": w_mm - cx, "top": cy, "bottom": h_mm - cy}
        side = min(d, key=d.get)
        pos = cx if side in ("top", "bottom") else cy
        span = w_mm if side in ("top", "bottom") else h_mm
        words = lab.split()
        if words and words[0].lower().startswith(_PORT_PREFIXES):
            words = words[1:]
        name, pn = "", ""
        if len(words) >= 2:
            name, pn = words[0], " ".join(words[1:])
        elif len(words) == 1:
            if _GLAND_RE.match(words[0]):
                pn = words[0]
            else:
                name = words[0]
        kind = "gland" if (not pn or _GLAND_RE.match(pn)) else "bulkhead"
        if not pn and kind == "gland":
            pn = "PG13.5"
        if not name or name in used:
            counters[kind] += 1
            prefix = "PG" if kind == "gland" else "X"
            while f"{prefix}{counters[kind]}" in used:
                counters[kind] += 1
            name = f"{prefix}{counters[kind]}"
        used.add(name)
        out["ports"].append({"name": name, "kind": kind, "part_number": pn,
                             "side": side,
                             "pos": round(max(0.0, min(span, pos)), 1)})
    order = {"top": 0, "right": 1, "bottom": 2, "left": 3}
    out["ports"].sort(key=lambda p: (order[p["side"]], p["pos"]))
    return out


def strip_port_marks(src: str, dst: str) -> None:
    """Copia el SVG ocultando las marcas de salida (la capa ``puertos`` y
    las formas ``puerto…``): el dibujo queda limpio para mostrarlo."""
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("inkscape", _INK[1:-1])
    ET.register_namespace(
        "sodipodi", "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd")
    tree = ET.parse(src)

    def hide(el):
        style = el.get("style", "")
        style = re.sub(r"display\s*:\s*[^;]+;?", "", style).strip("; ")
        el.set("style", (style + ";" if style else "") + "display:none")

    def walk(el):
        for ch in el:
            low = _label(ch).lower()
            if low in _PORT_GROUPS or low.startswith(_PORT_PREFIXES):
                hide(ch)
            else:
                walk(ch)

    walk(tree.getroot())
    tree.write(dst, encoding="utf-8", xml_declaration=True)
