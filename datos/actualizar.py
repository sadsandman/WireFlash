"""Crea o actualiza la carpeta de datos de cada componente.

Recorre las librerías de fábrica (wireflash/data/) y las propias
(librerias/). Por cada componente deja una carpeta
datos/<librería>/<número de parte>/ con un <número de parte>.md que dice qué
archivos y qué medidas faltan según su tipo, y por cada librería la
planilla medidas.csv. Las medidas se pueden escribir en el .md o en la
planilla: el script pasa de uno a otra lo que haya cambiado. Las medidas de cuerpo de las filas en estado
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
import shutil
import subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)

# Archivos que se buscan en la carpeta de cada componente. Si el nombre
# empieza así (plano_hoja2.pdf, foto_lado.jpg…) manda el nombre; si no, se
# clasifica por su contenido: cualquier nombre sirve.
ARCHIVOS = {
    "plano": ("Plano acotado del fabricante (customer drawing)",
              (".pdf", ".dxf", ".png", ".jpg")),
    "datasheet": ("Hoja de datos / catálogo de la serie", (".pdf",)),
    "foto": ("Foto del producto, fondo claro",
             (".jpg", ".jpeg", ".png", ".webp")),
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
        ("cable_min_mm", "Diámetro mínimo del cable entero que aprieta el "
         "prensaestopas", False),
        ("cable_max_mm", "Diámetro máximo del cable entero (capuchón o "
         "prensaestopas del conector); vacío si sella hilo por hilo", False),
        ("contacto", "Número de parte del contacto / terminal que usa",
         False),
    ],
    "backshell": [
        ("largo_mm", "Largo total", True),
        ("ancho_mm", "Ancho visto de frente", True),
        ("alto_mm", "Alto visto de frente", True),
        ("cable_min_mm", "Diámetro mínimo del cable que sujeta (solo con "
         "alivio de tracción)", False),
        ("cable_max_mm", "Diámetro máximo del cable que sujeta (solo con "
         "alivio de tracción)", False),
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
    "conector_fijo": [
        ("largo_cuerpo_mm", "Fondo total, de la pared al frente", True),
        ("ancho_cuerpo_mm", "Ancho de la caja", True),
        ("alto_cuerpo_mm", "Alto de la caja", True),
        ("fijacion", "Fijación (agujeros y distancia entre ellos)", False),
        ("entrada_cable", "Entrada del cable (prensaestopas, rosca)", False),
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
    "backshell": ("plano",),
    "conector_panel": ("plano",),
    "conector_fijo": ("plano",),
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
    if kind in ("terminal", "backshell"):
        return kind
    if kind == "enclosure":
        return "gabinete"
    if lib == "lib_tablero":
        return "equipo_tablero"
    mount = j.get("mount") or (j.get("footprint") or {}).get("mount")
    if mount == "surface":
        return "conector_fijo"
    if mount == "wall" or str(j.get("part_number", "")).upper() \
            .startswith("PNL-"):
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


# columna de la planilla → dato «cable_fit» del conector
AJUSTE = {"cable_min_mm": "cable_od_min", "cable_max_mm": "cable_od_max",
          "aislamiento_min_mm": "wire_od_min",
          "aislamiento_max_mm": "wire_od_max"}


def exportar_cuerpos(carpeta: str, filas: list) -> int:
    """Copia a cada JSON de la librería el cuerpo de las filas verificadas
    (y lo quita si la fila dejó de estarlo). Devuelve cuántos cambió."""
    cuerpos = {}
    ajustes = {}
    for f in filas:
        if f.get("tipo") not in ("conector", "conector_panel",
                                 "conector_fijo", "backshell"):
            continue
        v = [_num(f.get(c)) for c in (
            ("largo_mm", "ancho_mm", "alto_mm") if f["tipo"] == "backshell"
            else ("largo_cuerpo_mm", "ancho_cuerpo_mm", "alto_cuerpo_mm"))]
        if (f.get("estado") or "").strip().lower() == "verificado" \
                and all(x > 0 for x in v):
            cuerpos[f["numero_de_parte"]] = {
                "length": v[0], "width": v[1], "height": v[2],
                "source": (f.get("fuente") or "").strip()}
        else:
            cuerpos[f["numero_de_parte"]] = None
        # cable que entra (conectores aéreos): sello por hilo y cable entero
        fit = {}
        if (f.get("estado") or "").strip().lower() == "verificado":
            for col, key in AJUSTE.items():
                if _num(f.get(col)) > 0:
                    fit[key] = _num(f.get(col))
            if fit:
                fit["source"] = (f.get("fuente") or "").strip()
        ajustes[f["numero_de_parte"]] = fit or None
    cambios = 0
    for ruta in sorted(glob.glob(os.path.join(carpeta, "*.json"))):
        try:
            with open(ruta, encoding="utf-8") as fh:
                j = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(j, dict) or j.get("kind") not in (
                "connector", "backshell"):
            continue
        pn = j.get("part_number")
        if pn not in cuerpos:
            continue
        antes = json.dumps(j, sort_keys=True)
        fit, viejo = ajustes.get(pn), j.get("cable_fit") or {}
        if fit and all(viejo.get(k) == v for k, v in fit.items()
                       if k != "source"):
            fit = None        # los mismos valores: se queda con su fuente
        for clave, nuevo in (("body", cuerpos[pn]), ("cable_fit", fit)):
            if nuevo is None:
                # el rango de cable de un catálogo no se borra
                if clave == "body":
                    j.pop(clave, None)
            else:
                j[clave] = nuevo
        if json.dumps(j, sort_keys=True) == antes:
            continue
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
                        or j.get("name", ""), "_json": j})
    return out


def _clase(ruta: str) -> str:
    """plano, datasheet, foto, modelo o "" según el nombre y el contenido."""
    nombre = os.path.basename(ruta).lower()
    with open(ruta, "rb") as fh:
        ini = fh.read(512)
    if ini.startswith(b"%PDF"):
        return "plano" if nombre.startswith("plano") else "datasheet"
    if b"ISO-10303-21" in ini or nombre.endswith(ARCHIVOS["modelo"][1]):
        return "modelo"
    if ini.startswith((b"\xff\xd8", b"\x89PNG")) or ini[8:12] == b"WEBP":
        return "plano" if nombre.startswith("plano") else "foto"
    if nombre.endswith(".dxf"):
        return "plano"
    return ""


def archivos_en(carpeta: str) -> dict:
    """{clave: [archivos]} de lo que ya está en la carpeta."""
    out = {}
    # también en subcarpetas: los zip del fabricante se extraen en una
    nombres = sorted(os.path.relpath(os.path.join(d, f), carpeta)
                     for d, _, fs in os.walk(carpeta) for f in fs)
    for f in nombres:
        ruta = os.path.join(carpeta, f)
        if f.endswith(".md"):
            continue
        clave = _clase(ruta)
        if clave:
            out.setdefault(clave, []).append(f)
    return out


def _texto(ruta: str) -> str | None:
    """Texto de un PDF o de un STEP; None si no se puede leer."""
    if _clase(ruta) == "modelo":
        with open(ruta, encoding="utf-8", errors="replace") as fh:
            return " ".join(re.findall(r"\bPRODUCT\s*\(\s*'([^']*)'",
                                       fh.read()))
    if not shutil.which("pdftotext"):
        return None
    r = subprocess.run(["pdftotext", "-layout", ruta, "-"],
                       capture_output=True, check=False)
    return r.stdout.decode("utf-8", "replace")


def _patron(pn: str) -> str:
    """El número con espacios, guiones o pegado: 99 0429 14 04."""
    return r"[\s-]?".join(re.escape(x) for x in re.split(r"[\s-]+", pn))


def avisos_archivos(carpeta: str, pn: str) -> list:
    """Archivos que no nombran este número de parte: pueden ser de otra
    pieza o de una variante (AT04-12PA-SS01 no es AT04-12PA)."""
    out = []
    exacto = re.compile(r"(?<![\w-])" + _patron(pn) + r"(?![\w-])", re.I)
    for clave, nombres in archivos_en(carpeta).items():
        if clave == "foto":
            continue
        for f in nombres:
            ruta = os.path.join(carpeta, f)
            if not _es_texto(ruta):
                continue
            texto = _texto(ruta)
            if texto is None or exacto.search(texto):
                continue
            if not texto.strip():
                out.append(f"`{f}`: es una imagen sin texto; comprobar a "
                           f"ojo que es de {pn}")
                continue
            otros = re.findall(r"(?<![\w-])" + re.escape(pn)
                               + r"-[\w-]+", texto, re.I)
            out.append(f"`{f}`: no nombra {pn}"
                       + (f", sino {otros[0]}" if otros else ""))
    return out


def _es_texto(ruta: str) -> bool:
    with open(ruta, "rb") as fh:
        ini = fh.read(512)
    return ini.startswith(b"%PDF") or b"ISO-10303-21" in ini


# ----- datos a confirmar ------------------------------------------------
MONTAJE = {"wall": "de panel (pared de la caja)",
           "surface": "fijo, de superficie (caja propia)",
           "din": "riel DIN", "plate": "atornillado a la plancha"}


def _montaje(j: dict) -> str:
    m = (j.get("footprint") or {}).get("mount") or j.get("mount") or ""
    if not m and str(j.get("part_number", "")).upper().startswith("PNL-"):
        m = "wall"
    return MONTAJE.get(m, "aéreo (en un cable)")


def _lista(v, n=6) -> str:
    v = [str(x) for x in (v or []) if str(x).strip()]
    if not v:
        return "—"
    return " ".join(v[:n]) + (f" … ({len(v)})" if len(v) > n else "")


def a_confirmar(tipo: str, j: dict) -> list:
    """[(dato, valor de hoy)] de lo que hay que confirmar con el datasheet.
    Todo lo que no salió de un documento del fabricante se pide."""
    params = j.get("params") or {}
    conf = str(params.get("Confianza PN", "") or "").strip()
    pn = j.get("part_number") or j.get("key") or ""
    out = []
    if conf != "alta":
        out.append(("Número de parte real del fabricante",
                    f"{pn} (confianza: {conf or 'sin dato'})"))
    out.append(("Fabricante", j.get("manufacturer") or "—"))
    out.append(("Descripción", j.get("description") or j.get("name") or "—"))
    if tipo.startswith("conector"):
        out += [
            ("Montaje", _montaje(j)),
            ("Género", {"male": "macho (pines)", "female": "hembra "
                        "(alojamientos)", "hermaphrodite": "hermafrodita"}
             .get(j.get("gender", ""), "sin dato (se deduce del número)")),
            ("Forma y codificación", " · ".join(x for x in (
                {"circular": "circular", "rect": "rectangular"}.get(
                    j.get("shape", ""), ""), j.get("coding", "")) if x)
             or "sin dato"),
            ("Interfaz (con qué se enchufa)", j.get("interface") or "—"),
            ("Pines", _lista(j.get("pins"), 12)),
            ("Contactos que usa", _lista(
                j.get("compatible_terminals") or ([j["terminal"]]
                                                  if j.get("terminal")
                                                  else []))),
        ]
        if params.get("Montaje"):
            out.append(("Nota de montaje", params["Montaje"]))
    elif tipo == "cable":
        out += [
            ("Conductores y colores", _lista(j.get("conductor_colors"), 12)),
            ("Calibre (AWG)", str(j.get("gauge") or "—")),
            ("Diámetro exterior (mm)", str(j.get("od_mm") or "sin dato")),
            ("Pantalla", j.get("shield") or "sin pantalla / sin dato"),
            ("Trenzado", {2: "pares", 3: "tríos", 4: "cuádruple"}.get(
                j.get("twist") or 0, "sin trenzar / sin dato")),
        ]
    elif tipo == "terminal":
        rng = "–".join(x for x in (str(j.get("awg_from") or ""),
                                    str(j.get("awg_to") or "")) if x)
        out += [("Tipo", j.get("term_type") or "sin dato"),
                ("Rango de calibre (AWG)", rng or "sin dato"),
                ("Largo de pelado (mm)", str(j.get("strip_mm") or "sin dato"))]
    elif tipo == "equipo_tablero":
        out += [("Montaje", _montaje(j)),
                ("Bornes", _lista(j.get("pins"), 12))]
    return out


def _respuestas(ruta: str) -> dict:
    """Respuestas ya escritas en CONFIRMAR.md: {(lib, pn, dato): texto}."""
    out = {}
    if not os.path.exists(ruta):
        return out
    lib = pn = ""
    with open(ruta, encoding="utf-8") as fh:
        for linea in fh:
            if linea.startswith("## "):
                lib = linea[3:].strip().strip("`")
            elif linea.startswith("### "):
                pn = linea[4:].strip().strip("`")
            elif linea.startswith("| ") and pn:
                celdas = [c.strip() for c in linea.strip().strip("|")
                          .split("|")]
                if len(celdas) == 3 and celdas[0] not in ("Dato", "---"):
                    if celdas[2]:
                        out[(lib, pn, celdas[0])] = celdas[2]
    return out


def escribir_confirmar(todas: list, antes: dict) -> None:
    """CONFIRMAR.md: por librería y componente, cada dato que hay que
    confirmar con el documento del fabricante, con su valor de hoy y una
    columna para la respuesta (que se conserva al volver a generarlo)."""
    ruta = os.path.join(AQUI, "CONFIRMAR.md")
    lineas = [
        "# Datos a confirmar", "",
        "Lo genera `actualizar.py` con los datos de las librerías. Cada "
        "componente lista lo que **no** salió de un documento del fabricante "
        "y hay que confirmar o corregir con su datasheet o plano. Las medidas "
        "del cuerpo van aparte, en `medidas.csv` de cada librería.", "",
        "Cómo responder: escribir en la columna **Respuesta** `ok` si el "
        "valor de hoy es correcto, o el valor correcto y de dónde sale "
        "(p. ej. `TE 1-1418479-1 · datasheet rev C, p. 3`). Lo escrito en "
        "esa columna se conserva cuando se vuelve a correr el script. Una "
        "respuesta vacía es «todavía sin confirmar».", "",
        "El número de parte se pide en todos los que no tienen confianza "
        "«alta»: los «genérico» son identificadores armados con la norma o "
        "la serie (p. ej. CEE-63A-5P-6h-SOCKET), no números de un "
        "fabricante.", ""]
    resumen = []
    cuerpo = []
    for nombre, filas in todas:
        if not filas:
            continue
        pend = 0
        bloque = [f"## `{nombre}`", ""]
        for f in filas:
            j = f.get("_json")
            if not j:
                continue
            pn = f["numero_de_parte"]
            bloque += [f"### `{pn}`", "", "| Dato | Hoy | Respuesta |",
                       "|---|---|---|"]
            for dato, hoy in a_confirmar(f["tipo"], j):
                r = antes.get((nombre, pn, dato), "")
                if not r:
                    pend += 1
                hoy = str(hoy).replace("|", "/")
                bloque.append(f"| {dato} | {hoy} | {r} |")
            bloque.append("")
        resumen.append(f"| `{nombre}` | {len(filas)} | {pend} |")
        cuerpo += bloque
    lineas += ["| Librería | Componentes | Datos sin confirmar |",
               "|---|---:|---:|"] + resumen + [""] + cuerpo
    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lineas))


CONTROL = "<!-- valores al generar (no tocar): "


def _celda(v) -> str:
    return str(v or "").replace("|", "/").strip()


def leer_md(ruta: str) -> tuple[dict, dict]:
    """Lo que se escribió a mano en el .md desde que se generó: ({columna:
    valor}, {dato a confirmar: respuesta}). Se compara con los valores que
    tenía al generarse, guardados en su última línea."""
    try:
        with open(ruta, encoding="utf-8") as fh:
            texto = fh.read()
    except OSError:
        return {}, {}
    if CONTROL not in texto:
        return {}, {}
    cuerpo, _, cola = texto.rpartition(CONTROL)
    try:
        antes = json.loads(cola.rsplit("-->", 1)[0])
    except ValueError:
        return {}, {}
    out = {"medidas": {}, "respuestas": {}}
    parte = ""
    for linea in cuerpo.splitlines():
        if linea.startswith("## "):
            parte = ("medidas" if linea.startswith("## Medidas") else
                     "respuestas" if linea.startswith("## Datos a conf")
                     else "")
        elif parte and linea.startswith("|"):
            c = [x.strip() for x in linea.strip().strip("|").split("|")]
            if len(c) != 3:
                continue
            clave, valor = ((c[0].strip("`"), c[1]) if parte == "medidas"
                            else (c[0], c[2]))
            if clave in antes[parte] and valor != antes[parte][clave]:
                out[parte][clave] = valor
    return out["medidas"], out["respuestas"]


def escribir_pendiente(destino: str, fila: dict, tipo: str,
                       respuestas: dict) -> list:
    """<número de parte>.md del componente; devuelve lo que falta
    (obligatorio). ``respuestas`` es {dato: texto} de CONFIRMAR.md."""
    pn = fila["numero_de_parte"]
    tiene = archivos_en(destino)
    familia = (fila.get("_json") or {}).get("family", "")
    compartido = {}
    if familia:
        compartido = archivos_en(os.path.join(os.path.dirname(destino),
                                              carpeta_de(familia)))
    faltan = []
    lineas = [f"# {pn}", "",
              "Se puede llenar aquí mismo: la columna **Valor** de las "
              "medidas y la columna **Respuesta** de los datos a confirmar. "
              "Después correr `python3 datos/actualizar.py`, que lo pasa a "
              "`medidas.csv` y a `CONFIRMAR.md`. Lo demás se regenera.", "",
              f"- Fabricante: {fila.get('fabricante') or '—'}",
              f"- Descripción: {fila.get('descripcion') or '—'}",
              f"- Tipo: {tipo.replace('_', ' ')}"]
    for texto, url in enlaces(fila.get("_json") or {}):
        lineas.append(f"- Bajar de: [{texto}]({url})")
    if familia:
        lineas.append(f"- Serie `{familia}`: un solo plano sirve para toda "
                      f"la serie; dejarlo en `../{carpeta_de(familia)}/`")
    lineas += ["", "## Archivos (dejarlos en esta carpeta, con cualquier nombre)",
              ""]
    avisos = avisos_archivos(destino, pn)
    for clave, (desc, exts) in ARCHIVOS.items():
        obl = clave in OBLIGATORIOS.get(tipo, ())
        ok = clave in tiene
        # el plano suele venir dentro del PDF que el fabricante llama
        # «datasheet»: con las medidas anotadas, cualquier PDF sirve
        hay = {**compartido, **tiene}
        if obl and clave not in hay and not (clave == "plano"
                                             and "datasheet" in hay):
            faltan.append(clave)
        marca = "x" if ok else " "
        nombre = "`, `".join(tiene.get(clave) or [f"{clave}{exts[0]}"])
        lineas.append(f"- [{marca}] `{nombre}` — {desc}"
                      + ("" if obl else " (opcional)"))
    if avisos:
        lineas += ["", "**Revisar, pueden ser de otra pieza:**", ""]
        lineas += [f"- {a}" for a in avisos]
    antes = {"medidas": {}, "respuestas": {}}
    lineas += ["", "## Medidas", "", "| Dato | Valor | Qué es |",
               "|---|---|---|"]
    for col, desc, obl in MEDIDAS[tipo]:
        valor = _celda(fila.get(col))
        if obl and not valor:
            faltan.append(col)
        antes["medidas"][col] = valor
        lineas.append(f"| `{col}` | {valor} | {desc}"
                      + ("" if obl else " (opcional)") + " |")
    for col, desc in (("fuente", "Documento y revisión de donde salen"),
                      ("estado", "`Por verificar`, o `Verificado` cuando "
                       "las medidas se revisaron contra el plano")):
        valor = _celda(fila.get(col)) or (
            "Por verificar" if col == "estado" else "")
        antes["medidas"][col] = valor
        lineas.append(f"| `{col}` | {valor} | {desc} |")
    if fila.get("_json"):
        lineas += ["", "## Datos a confirmar", "",
                   "`ok` si el valor de hoy es correcto, o el valor correcto "
                   "y de dónde sale.", "",
                   "| Dato | Hoy | Respuesta |", "|---|---|---|"]
        for dato, hoy in a_confirmar(tipo, fila["_json"]):
            r = _celda(respuestas.get(dato, ""))
            antes["respuestas"][dato] = r
            lineas.append(f"| {dato} | {_celda(hoy)} | {r} |")
    lineas += ["", CONTROL + json.dumps(antes, ensure_ascii=False) + " -->",
               ""]
    with open(os.path.join(destino, f"{fila['carpeta']}.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lineas))
    # antes todos se llamaban igual y se confundían al abrir varios
    viejo = os.path.join(destino, "PENDIENTE.md")
    if os.path.exists(viejo):
        os.remove(viejo)
    for a in avisos:
        print(f"  {pn}: {a}")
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


def actualizar(nombre, carpeta, respuestas):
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
        puestas, contestadas = leer_md(
            os.path.join(destino, f"{f['carpeta']}.md"))
        f.update(puestas)
        for dato, r in contestadas.items():
            respuestas[(nombre, f["numero_de_parte"], dato)] = r
        fit = (f.get("_json") or {}).get("cable_fit") or {}
        for col, clave in AJUSTE.items():
            if col in medidas and not f.get(col) and fit.get(clave):
                f[col] = f"{fit[clave]:g}"
        tiene = archivos_en(destino)
        for clave in ARCHIVOS:
            f[clave] = " | ".join(tiene.get(clave, []))
        f["estado"] = f.get("estado") or "Por verificar"
        propias = {d: r for (lib, pn, d), r in respuestas.items()
                   if (lib, pn) == (nombre, f["numero_de_parte"])}
        if not escribir_pendiente(destino, f, f["tipo"], propias):
            completos += 1
    with open(planilla, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, columnas, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)
    escribir_series(base, filas)
    exportados = exportar_cuerpos(carpeta, filas)
    if exportados:
        print(f"  {exportados} componentes con el cuerpo actualizado")
    return len(filas), completos, filas


def escribir_series(base: str, filas: list) -> None:
    """Carpeta de cada serie que comparte un plano y no es de un componente
    en particular, con la lista de los que cubre."""
    propias = {f["carpeta"] for f in filas}
    series = {}
    for f in filas:
        fam = (f.get("_json") or {}).get("family", "")
        if fam and carpeta_de(fam) not in propias:
            series.setdefault(fam, []).append(f["numero_de_parte"])
    for fam, pns in series.items():
        d = os.path.join(base, carpeta_de(fam))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{carpeta_de(fam)}.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("\n".join(
                [f"# Serie {fam}", "", "Dejar aquí el plano de la serie: "
                 "vale para todos estos números de parte.", ""]
                + [f"- `{pn}`" for pn in pns] + [""]))


TE_DOC = ("https://www.te.com/commerce/DocumentDelivery/DDEController"
          "?Action=srchrtrv&DocNm={}&DocType={}&DocLang=English"
          "&DocFormat={}&PartCntxt={}")


def enlaces(j: dict) -> list:
    """[(texto, dirección)] de dónde se bajan el plano y el STEP. TE los
    sirve por número de parte; los demás, desde la página del producto."""
    pn = j.get("part_number", "")
    out = []
    if j.get("url"):
        out.append(("página", j["url"]))
    if j.get("manufacturer") not in ("TE Connectivity", "TE / Deutsch"):
        return out
    out.append(("página", f"https://www.te.com/en/product-{pn}.html"))
    m = re.match(r"(DTM?0[46])-(\d+)([PS])([A-D]?)", pn)
    if m and not pn.endswith("-L012"):
        # las llaves A a D comparten plano: DT06-08SX-XXXX
        serie = f"{m[1]}-{m[2]}{m[3]}{'X' if m[4] else ''}-XXXX"
        out.append(("plano", TE_DOC.format(serie, "Customer+Drawing",
                                           "pdf", pn)))
    out.append(("STEP", TE_DOC.format(f"CVM_{pn}", "Customer+View+Model",
                                      "3d_stp.zip", pn)))
    return out


# librerías que van primero en POR_SUBIR.md
PRIORIDAD = ("lib_deutsch", "lib_te", "lib_phoenix", "lib_binder")


def escribir_por_subir(todas: list) -> None:
    """POR_SUBIR.md: qué plano falta, en qué carpeta va y de dónde se baja.
    Los que comparten plano aparecen una sola vez."""
    lineas = ["# Planos y modelos por subir", "",
              "Lo genera `actualizar.py`. Cada fila es una carpeta donde "
              "falta el plano (PDF) o el modelo 3D (STEP); el nombre del "
              "archivo no importa. Donde un plano cubre varios números de "
              "parte, se sube una sola vez.", "",
              "Los enlaces se abren en el navegador. Si el de plano o STEP "
              "de TE no abre, los dos están en la página del producto. El "
              "zip del STEP se puede dejar extraído en una subcarpeta.", ""]
    orden = {n: i for i, n in enumerate(PRIORIDAD)}
    for nombre, filas in sorted(todas, key=lambda x: (
            orden.get(x[0], len(orden)), x[0])):
        base = os.path.join(AQUI, nombre)
        propias = {f["carpeta"] for f in filas}
        grupos = {}
        for f in filas:
            j = f.get("_json")
            if not j or not (f["tipo"].startswith("conector")
                             or f["tipo"] == "backshell"):
                continue
            c = carpeta_de(j.get("family") or f["numero_de_parte"])
            g = grupos.setdefault(c, {"n": 0, "url": [], "desc": ""})
            g["n"] += 1
            if c == f["carpeta"] or (c not in propias and not g["desc"]):
                g["url"] = enlaces(j)
                g["desc"] = f.get("descripcion", "")
        tabla = []
        for c, g in grupos.items():
            hay = archivos_en(os.path.join(base, c))
            plano = "plano" in hay or "datasheet" in hay
            if plano and "modelo" in hay:
                continue
            pagina = " · ".join(f"[{t}]({u})" for t, u in g["url"])
            tabla.append(f"| [{c}]({nombre}/{c}/) | {_celda(g['desc'])} | "
                         f"{g['n']} | {'sí' if plano else '**falta**'} | "
                         f"{'sí' if 'modelo' in hay else 'falta'} | "
                         f"{pagina} |")
        if tabla:
            lineas += [f"## `{nombre}` ({len(tabla)})", "",
                       "| Carpeta | Pieza | Cubre | Plano | STEP | Bajar de |",
                       "|---|---|---:|---|---|---|"] + tabla + [""]
    with open(os.path.join(AQUI, "POR_SUBIR.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lineas))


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
               "su tipo (ver el .md de la carpeta de cada componente).", ""]
    with open(os.path.join(AQUI, "AVANCE.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lineas))


if __name__ == "__main__":
    filas = []
    todas = []
    respuestas = _respuestas(os.path.join(AQUI, "CONFIRMAR.md"))
    for nombre, carpeta in librerias():
        n, ok, partes_lib = actualizar(nombre, carpeta, respuestas)
        filas.append((nombre, n, ok))
        todas.append((nombre, partes_lib))
        print(f"{nombre}: {n} componentes, {ok} completos")
    resumen(filas)
    escribir_confirmar(todas, respuestas)
    escribir_por_subir(todas)
    print("CONFIRMAR.md actualizado")
