"""Crea o actualiza la carpeta de datos de cada librería.

Recorre las librerías de fábrica (wireflash/data/) y las propias
(librerias/) y, por cada una, deja en datos/<librería>/ las subcarpetas de
documentos y la planilla medidas.csv con todos sus números de parte. Lo ya
escrito en la planilla se conserva; las partes nuevas se agregan como
"Por verificar".

Uso, desde la carpeta de WireFlash:

    python3 datos/actualizar.py
"""
import csv
import glob
import json
import os

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
SUBCARPETAS = ("datasheets", "fotos", "planos", "modelos_3d")
COLUMNAS = ["numero_de_parte", "tipo", "fabricante", "descripcion",
            "largo_cuerpo_mm", "ancho_cuerpo_mm", "alto_cuerpo_mm",
            "datasheet", "foto", "plano", "modelo_3d", "fuente", "estado"]
EDITABLES = COLUMNAS[4:12]


def librerias():
    fabrica = os.path.join(RAIZ, "wireflash", "data")
    for d in sorted(glob.glob(os.path.join(fabrica, "components"))
                    + glob.glob(os.path.join(fabrica, "lib_*"))):
        yield os.path.basename(d), d
    for d in sorted(glob.glob(os.path.join(RAIZ, "librerias", "*"))):
        if os.path.isdir(d):
            yield os.path.basename(d), d


def partes(carpeta):
    out = []
    for f in sorted(glob.glob(os.path.join(carpeta, "*.json"))):
        try:
            with open(f, encoding="utf-8") as fh:
                j = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(j, dict):
            continue
        pn = j.get("part_number") or j.get("key") or ""
        if pn:
            out.append((pn, j.get("kind", ""), j.get("manufacturer", ""),
                        j.get("description", "") or j.get("name", "")))
    return out


def actualizar(nombre, carpeta):
    destino = os.path.join(AQUI, nombre)
    for s in SUBCARPETAS:
        os.makedirs(os.path.join(destino, s), exist_ok=True)
        open(os.path.join(destino, s, ".gitkeep"), "a").close()
    planilla = os.path.join(destino, "medidas.csv")
    antes = {}
    if os.path.exists(planilla):
        with open(planilla, encoding="utf-8") as fh:
            antes = {r["numero_de_parte"]: r for r in csv.DictReader(fh)}
    filas = partes(carpeta)
    vistos = {pn for pn, *_ in filas}
    # lo que se anotó de partes que ya no están en la librería no se pierde
    filas += [(pn, r.get("tipo", ""), r.get("fabricante", ""),
               r.get("descripcion", "")) for pn, r in antes.items()
              if pn not in vistos]
    with open(planilla, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNAS)
        for pn, tipo, fab, desc in filas:
            r = antes.get(pn, {})
            w.writerow([pn, tipo, fab, desc]
                       + [r.get(k, "") for k in EDITABLES]
                       + [r.get("estado") or "Por verificar"])
    return len(filas)


if __name__ == "__main__":
    for nombre, carpeta in librerias():
        print(f"{nombre}: {actualizar(nombre, carpeta)} partes")
