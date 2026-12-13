"""Dibujo o foto de un equipo: qué parte es el cuerpo y a qué escala está.

El recorte son fracciones (x, y, ancho, alto) de la imagen entera: la parte
que ocupa el cuerpo del equipo. Así la imagen original no se toca y se puede
volver a ajustar."""
from __future__ import annotations

WHOLE = (0.0, 0.0, 1.0, 1.0)


def clean_crop(crop) -> tuple:
    """Recorte válido, o la imagen entera."""
    try:
        x, y, w, h = (float(v) for v in crop)
    except (TypeError, ValueError):
        return WHOLE
    x, y = max(0.0, min(x, 0.99)), max(0.0, min(y, 0.99))
    w, h = min(w, 1.0 - x), min(h, 1.0 - y)
    if w < 0.005 or h < 0.005:
        return WHOLE
    return (x, y, w, h)


def move_ports(ports: list, old: tuple, new: tuple) -> None:
    """Recoloca los conectores cuando cambia el cuerpo. ``old`` y ``new``:
    (x, y, ancho, alto) del cuerpo en las mismas unidades de la imagen, y el
    ancho y el alto en mm: (x, y, w, h, w_mm, h_mm). Cada uno sigue sobre el
    mismo punto del dibujo, sin salirse de su lado."""
    for p in ports:
        i = 0 if p.get("side") in ("top", "bottom") else 1
        span_old, span_new = old[4 + i] or 1.0, new[4 + i] or 1.0
        at = old[i] + old[2 + i] * float(p.get("pos", 0)) / span_old
        t = (at - new[i]) / (new[2 + i] or 1.0)
        p["pos"] = round(max(0.0, min(1.0, t)) * span_new, 1)
