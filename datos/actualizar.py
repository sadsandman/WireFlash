"""Crea o actualiza la carpeta de datos de cada componente.

Recorre las librerías de fábrica (wireflash/data/) y las propias
(librerias/). Por cada componente deja una carpeta
datos/<librería>/<número de parte>/ con un PENDIENTE.md que dice qué
archivos y qué medidas faltan según su tipo, y por cada librería la
planilla medidas.csv. Las medidas de cuerpo de las filas en estado
"Verificado" se copian al componente en la librería (clave "body"), que es
lo que usa el programa para dibujarlo a escala. Lo ya escrito en las planillas se conserva; los
archivos que se dejen en cada carpeta se detectan solos.

Uso, desde la carpeta de WireFlash:

    python3 datos/actualizar.py
"""
import csv
import glob
import json
import os
import re

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)

# Archivos que se buscan en la carpeta de cada componente: el nombre empieza
# así (plano.pdf, plano_hoja2.pdf, foto_lado.jpg…)
ARCHIVOS = {
    "plano": ("Plano acotado del fabricante (customer drawing)",
              (".pdf", ".dxf", ".png", ".jpg")),
    "datasheet": ("Hoja de datos / catálogo de la serie", (".pdf",)),
    "foto": ("Foto del producto, fondo claro", (".jpg", ".jpeg", ".png")),
    "modelo": ("Modelo 3D", (".step", ".stp", ".igs", ".iges")),
}

# Qué necesita cada tipo de componente para dibujarse y calcularse bien:
# (columna, descripción, obligatoria)
MEDIDAS = {
    "conector": [
        ("largo_cuerpo_mm", "Largo total del cuerpo, del frente a la parte "
         "de atrás (sin tapas opcionales)", True),
        ("ancho_cuerpo_mm", "Ancho del cuerpo visto de frente", True),
        ("alto_cuerpo_mm", "Alto del cuerpo visto de frente (con la traba)",
         True),
        ("awg_min", "Calibre de cable mínimo (número AWG mayor)", False),
        ("awg_max", "Calibre de cable máximo (número AWG menor)", False),
        ("aislamiento_min_mm", "Diámetro de aislamiento mínimo que sella",
         False),
        ("aislamiento_max_mm", "Diámetro de aislamiento máximo que sella",
         False),
        ("contacto", "Número de parte del contacto / terminal que usa",
         False),
    ],
    "conector_panel": [
        ("largo_cuerpo_mm", "Largo total, del frente a la parte de atrás",
         True),
        ("ancho_cuerpo_mm", "Ancho de la brida o del cuerpo", True),
        ("alto_cuerpo_mm", "Alto de la brida o del cuerpo", True),
        ("recorte_panel", "Recorte del panel (diámetro o ancho × alto, "
         "y agujeros de fijación)", True),
        ("fondo_detras_mm", "Lo que sobresale detrás de la pared", False),
        ("contacto", "Número de parte del contacto / terminal que usa",
         False),
    ],
    "equipo_tablero": [
        ("ancho_mm", "Ancho del equipo", True),
        ("alto_mm", "Alto del equipo", True),
        ("fondo_mm", "Profundidad desde la plancha o el riel", True),
        ("paso_bornes_mm", "Distancia entre bornes", False),
        ("montaje", "Riel DIN 35, tornillo…", False),
    ],
    "cable": [
        ("diametro_exterior_mm", "Diámetro exterior de la chaqueta", True),
        ("awg", "Calibre de los conductores", True),
        ("conductores", "Cantidad y colores de los conductores", True),
        ("pantalla", "Sin pantalla, lámina, malla o ambas", True),
        ("radio_curvatura_mm", "Radio mínimo de curvatura (fijo)", False),
    ],
    "terminal": [
        ("awg_min", "Calibre mínimo (número AWG mayor)", True),
        ("awg_max", "Calibre máximo (número AWG menor)", True),
        ("largo_mm", "Largo total", True),
        ("ancho_mm", "Ancho (o diámetro del ojal / del pin)", True),
        ("herramienta", "Herramienta de crimpado recomendada", False),
    ],
    "gabinete": [
        ("ancho_ext_mm", "Ancho exterior", True),
        ("alto_ext_mm", "Alto exterior", True),
        ("fondo_ext_mm", "Profundidad exterior", True),
        ("plancha_ancho_mm", "Ancho de la plancha de montaje", True),
        ("plancha_alto_mm", "Alto de la plancha de montaje", True),
    ],
}
# archivos obligatorios por tipo (los demás se piden igual, como opcionales)
OBLIGATORIOS = {
    "conector": ("plano",),
    "conector_panel": ("plano",),
    "equipo_tablero": ("plano",),
    "cable": ("datasheet",),
    "terminal": ("datasheet",),
    "gabinete": ("plano",),
}
COMUNES_INICIO = ["numero_de_parte", "carpeta", "tipo", "fabricante",
                  "descripcion"]
COMUNES_FIN = ["plano", "datasheet", "foto", "modelo", "fuente", "estado"]
# columnas de versiones anteriores de la planilla
RENOMBRES = {"modelo_3d": "modelo"}


def tipo_de(lib: str, j: dict) -> str:
    kind = j.get("kind", "")
    if kind == "cable":
        return "cable"
    if kind == "terminal":
        return "terminal"
    if kind == "enclosure":
        return "gabinete"
    if lib == "lib_tablero":
        return "equipo_tablero"
    if lib == "lib_panel" or j.get("mount") == "wall" or \
            (j.get("footprint") or {}).get("mount") == "wall":
        return "conector_panel"
    return "conector"


def carpeta_de(pn: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|]+", "-", pn.strip())
    return re.sub(r"\s+", "_", s) or "sin-numero"


def librerias():
    fabrica = os.path.join(RAIZ, "wireflash", "data")
    for d in sorted(glob.glob(os.path.join(fabrica, "components"))
                    + glob.glob(os.path.join(fabrica, "lib_*"))):
        yield os.path.basename(d), d
    for d in sorted(glob.glob(os.path.join(RAIZ, "librerias", "*"))):
        if os.path.isdir(d):
            yield os.path.basename(d), d


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def exportar_cuerpos(carpeta: str, filas: list) -> int:
    """Copia a cada JSON de la librería el cuerpo de las filas verificadas
    (y lo quita si la fila dejó de estarlo). Devuelve cuántos cambió."""
    cuerpos = {}
    for f in filas:
        if f.get("tipo") not in ("conector", "conector_panel"):
            continue
        v = [_num(f.get(c)) for c in ("largo_cuerpo_mm", "ancho_cuerpo_mm",
                                      "alto_cuerpo_mm")]
        if (f.get("estado") or "").strip().lower() == "verificado" \
                and all(x > 0 for x in v):
            cuerpos[f["numero_de_parte"]] = {
                "length": v[0], "width": v[1], "height": v[2],
                "source": (f.get("fuente") or "").strip()}
        else:
            cuerpos[f["numero_de_parte"]] = None
    cambios = 0
    for ruta in sorted(glob.glob(os.path.join(carpeta, "*.json"))):
        try:
            with open(ruta, encoding="utf-8") as fh:
                j = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(j, dict) or j.get("kind") != "connector":
            continue
        pn = j.get("part_number")
        if pn not in cuerpos:
            continue
        nuevo = cuerpos[pn]
        if nuevo == j.get("body") or (nuevo is None and "body" not in j):
            continue
        if nuevo is None:
            j.pop("body")
        else:
            j["body"] = nuevo
        with open(ruta, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(j, indent=2, ensure_ascii=False) + "\n")
        cambios += 1
    return cambios


def partes(lib, carpeta):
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
            out.append({"numero_de_parte": pn, "tipo": tipo_de(lib, j),
                        "fabricante": j.get("manufacturer", ""),
                        "descripcion": j.get("description", "")
                        or j.get("name", "")})
    return out


def archivos_en(carpeta: str) -> dict:
    """{clave: nombre de archivo} de lo que ya está en la carpeta."""
    out = {}
    if not os.path.isdir(carpeta):
        return out
    for f in sorted(os.listdir(carpeta)):
        low = f.lower()
        for clave, (_, exts) in ARCHIVOS.items():
            if low.startswith(clave) and low.endswith(exts):
                out.setdefault(clave, f)
    return out


def escribir_pendiente(destino: str, fila: dict, tipo: str) -> list:
    """PENDIENTE.md del componente; devuelve lo que falta (obligatorio)."""
    tiene = archivos_en(destino)
    faltan = []
    lineas = [f"# {fila['numero_de_parte']}", "",
              f"- Fabricante: {fila.get('fabricante') or '—'}",
              f"- Descripción: {fila.get('descripcion') or '—'}",
              f"- Tipo: {tipo.replace('_', ' ')}", "",
              "## Archivos (dejarlos en esta carpeta)", ""]
    for clave, (desc, exts) in ARCHIVOS.items():
        obl = clave in OBLIGATORIOS.get(tipo, ())
        ok = clave in tiene
        if obl and not ok:
            faltan.append(clave)
        marca = "x" if ok else " "
        nombre = tiene.get(clave) or f"{clave}{exts[0]}"
        lineas.append(f"- [{marca}] `{nombre}` — {desc}"
                      + ("" if obl else " (opcional)"))
    lineas += ["", "## Medidas (en datos/"
               f"{os.path.basename(os.path.dirname(destino))}/medidas.csv)",
               ""]
    for col, desc, obl in MEDIDAS[tipo]:
        ok = bool((fila.get(col) or "").strip())
        if obl and not ok:
            faltan.append(col)
        marca = "x" if ok else " "
        valor = f": {fila[col]}" if ok else ""
        lineas.append(f"- [{marca}] `{col}`{valor} — {desc}"
                      + ("" if obl else " (opcional)"))
    fuente = (fila.get("fuente") or "").strip()
    lineas += ["", f"Fuente de las medidas: {fuente or '—'}",
               f"Estado: {fila.get('estado') or 'Por verificar'}", ""]
    with open(os.path.join(destino, "PENDIENTE.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lineas))
    return faltan


def migrar_carpetas_viejas(base: str) -> None:
    """Versión anterior: datasheets/, fotos/, planos/, modelos_3d/ por
    librería con archivos <PN>.ext. Pasan a la carpeta de cada componente."""
    viejas = {"datasheets": "plano", "planos": "plano", "fotos": "foto",
              "modelos_3d": "modelo"}
    for sub, clave in viejas.items():
        d = os.path.join(base, sub)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            src = os.path.join(d, f)
            if f == ".gitkeep":
                os.remove(src)
                continue
            stem, ext = os.path.splitext(f)
            destino = os.path.join(base, carpeta_de(stem))
            os.makedirs(destino, exist_ok=True)
            dst = os.path.join(destino, clave + ext.lower())
            if not os.path.exists(dst):
                os.replace(src, dst)
        if not os.listdir(d):
            os.rmdir(d)


def actualizar(nombre, carpeta):
    base = os.path.join(AQUI, nombre)
    os.makedirs(base, exist_ok=True)
    migrar_carpetas_viejas(base)
    planilla = os.path.join(base, "medidas.csv")
    antes = {}
    if os.path.exists(planilla):
        with open(planilla, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                for viejo, nuevo in RENOMBRES.items():
                    if viejo in r and not r.get(nuevo):
                        r[nuevo] = r.pop(viejo)
                antes[r["numero_de_parte"]] = r
    filas = partes(nombre, carpeta)
    vistos = {f["numero_de_parte"] for f in filas}
    # lo anotado de partes que ya no están en la librería no se pierde
    filas += [dict(r) for pn, r in antes.items() if pn not in vistos]
    tipos = []
    for f in filas:
        t = f.get("tipo") if f.get("tipo") in MEDIDAS else "conector"
        f["tipo"] = t
        if t not in tipos:
            tipos.append(t)
    medidas = []
    for t in tipos:
        for col, _, _ in MEDIDAS[t]:
            if col not in medidas:
                medidas.append(col)
    columnas = COMUNES_INICIO + medidas + COMUNES_FIN
    completos = 0
    for f in filas:
        r = antes.get(f["numero_de_parte"], {})
        for col in medidas + COMUNES_FIN:
            f.setdefault(col, r.get(col, ""))
        f["carpeta"] = carpeta_de(f["numero_de_parte"])
        destino = os.path.join(base, f["carpeta"])
        os.makedirs(destino, exist_ok=True)
        tiene = archivos_en(destino)
        for clave in ARCHIVOS:
            f[clave] = tiene.get(clave, "")
        f["estado"] = f.get("estado") or "Por verificar"
        if not escribir_pendiente(destino, f, f["tipo"]):
            completos += 1
    with open(planilla, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, columnas, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)
    exportados = exportar_cuerpos(carpeta, filas)
    if exportados:
        print(f"  {exportados} componentes con el cuerpo actualizado")
    return len(filas), completos


def resumen(filas: list) -> None:
    lineas = ["# Avance de los datos de las librerías", "",
              "Lo genera `actualizar.py`; no editar a mano.", "",
              "| Librería | Componentes | Completos | Faltan |",
              "|---|---:|---:|---:|"]
    total = hechos = 0
    for nombre, n, ok in filas:
        lineas.append(f"| `{nombre}` | {n} | {ok} | {n - ok} |")
        total, hechos = total + n, hechos + ok
    lineas += [f"| **Total** | **{total}** | **{hechos}** | "
               f"**{total - hechos}** |", "",
               "Completo = tiene los archivos y las medidas obligatorias de "
               "su tipo (ver el PENDIENTE.md de cada componente).", ""]
    with open(os.path.join(AQUI, "AVANCE.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lineas))


if __name__ == "__main__":
    filas = []
    for nombre, carpeta in librerias():
        n, ok = actualizar(nombre, carpeta)
        filas.append((nombre, n, ok))
        print(f"{nombre}: {n} componentes, {ok} completos")
    resumen(filas)
