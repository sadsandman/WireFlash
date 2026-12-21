"""Rótulo de tipo de un conector («M12 5P Male A», «Deutsch DTM 4P
Male»), para elegirlo por lo que es y no por su número de parte."""

from __future__ import annotations

import re

from PySide6.QtCore import QCoreApplication

# series de TE que se conocen por la marca Deutsch
_DEUTSCH = ("DT", "DTM", "DTP", "HD", "HDP")


def _brand(maker: str) -> str:
    """Marca corta del fabricante; vacía en los genéricos."""
    m = (maker or "").strip()
    if not m or m.lower().startswith(("genérico", "generico", "generic")):
        return ""
    if "deutsch" in m.lower():
        return "Deutsch"
    if m.startswith("TE "):
        return "TE"
    return re.split(r"[\s(/]", m)[0]


def type_label(part) -> str:
    """Qué es el conector, para elegirlo: «M12 5P Male A», «Deutsch DTM 4P
    Male»… (serie, vías, género y codificación). El número de parte va en
    la ficha y en el texto emergente."""
    iface = (getattr(part, "interface", "") or "").strip()
    ways = len(getattr(part, "pins", []) or [])
    series, coding, with_ways = iface, "", True
    base, _, last = iface.rpartition("-")
    m = re.fullmatch(r"(\d+)([A-Z]?)", last) if base else None
    if m:
        series, coding = base, m.group(2)
        ways = ways or int(m.group(1))
        head, _, mid = base.rpartition("-")
        if head and re.fullmatch(r"[A-Z]", mid):      # M12-A-5
            series, coding = head, mid
        elif head and mid.isdigit():                  # HD-3-96: inserto
            series, coding = f"{head} {mid}-{last}", ""
    elif iface:
        with_ways = False          # CEE-16A-4P-6h, D-Sub DB9: ya lo dice
    if not series:
        series = getattr(part, "category", "") or \
            getattr(part, "part_number", "")
    brand = _brand(getattr(part, "manufacturer", ""))
    if series.split(" ")[0].split("-")[0] in _DEUTSCH:
        brand = "Deutsch"
    gender = {"male": QCoreApplication.translate("ConnectorPicker", "Male"),
              "female": QCoreApplication.translate("ConnectorPicker",
                                                   "Female"),
              "hermaphrodite": QCoreApplication.translate(
                  "ConnectorPicker", "Hermaphrodite")}.get(
        getattr(part, "gender", "") or "", "")
    bits = [brand if brand and not series.startswith(brand) else "",
            series, f"{ways}P" if with_ways and ways else "", gender,
            coding]
    return " ".join(b for b in bits if b)
