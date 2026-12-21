# WireFlash

Diseño de **sistemas de cableado**, **gabinetes** y **arneses** en una sola
herramienta de escritorio, **100 % offline**. Del esquema del sistema salen
las planchas de cada gabinete y el ensamblaje de cada cable, con sus hojas de
fabricación, lista de materiales y exportación a PDF.

Hecho en Python con PySide6 (Qt 6). Funciona en Linux y Windows.

---

## Instalación

### Opción 1: ejecutable listo (recomendado)

Descarga el archivo de la última versión en la página **Releases** del
repositorio:

| Sistema | Archivo | Cómo se usa |
|---|---|---|
| Linux | `WireFlash-x86_64.AppImage` | `chmod +x WireFlash-x86_64.AppImage` y ejecutarlo |
| Windows | `WireFlash.exe` | doble clic; no necesita instalación |

Los dos son un solo archivo portable. Las librerías y proyectos propios se
guardan junto al ejecutable; si esa carpeta no se puede escribir (por
ejemplo, el AppImage en una carpeta de solo lectura), en
`~/.local/share/WireFlash/`.

### Opción 2: desde el código

Requisitos: **Python 3.10 o superior** y `git`.

```bash
git clone git@github.com:sadsandman/WireFlash.git
cd WireFlash
./run.sh
```

`run.sh` crea el entorno `.venv` e instala PySide6 la primera vez; después
solo abre el programa. A mano:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

En Windows:

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

> En Ubuntu/Debian, si Qt no arranca por falta de una biblioteca de X11:
> `sudo apt install libxcb-cursor0`.

### Compilar el ejecutable

| Sistema | Comando | Resultado |
|---|---|---|
| Linux | `./build-appimage.sh` | `WireFlash-x86_64.AppImage` |
| Windows | `build.bat` | `dist\WireFlash.exe` |

Cada uno se compila en su propio sistema operativo. El AppImage descarga
`appimagetool` la primera vez. Al subir un tag `v*` a GitHub, el flujo
`.github/workflows/release.yml` compila los dos y los adjunta al release.

---

## Vistas

El mismo proyecto se trabaja en cinco vistas, de lo general a lo particular.
Se cambia con la barra de arriba o con las teclas de función.

| Vista | Tecla | Para qué |
|---|---|---|
| **Sistema** | F4 | Esquema de gabinetes, cajas de paso y equipos de campo unidos por cables. Es donde abre el programa. |
| **Instalación** | F5 | La plancha de cada gabinete a escala: rieles DIN, canaletas, equipos, hilos y manual de armado paso a paso. |
| **Diagrama** | F6 | El ensamblaje de cada arnés: conectores con la cara y el número de cada pin, cables, empalmes, terminales y cajetín. |
| **Armado** | F7 | Una hoja de fabricación por arnés. |
| **Crimpado** | F8 | Una hoja por red, con la imagen de cada terminal. |

**Generar** (barra del Sistema, o al salir de él) crea y actualiza las
planchas y los ensamblajes a partir del esquema, y conserva lo editado a mano
en cada uno. Doble clic en un gabinete abre su plancha; doble clic en un
cable, su ensamblaje.

### Paneles

Se muestran u ocultan en **Ver ▸ Paneles**.

| Panel | Contenido |
|---|---|
| **Librería** | Grilla de piezas por tipo, librería y categoría, con buscador. Cada conector se nombra por lo que es (p. ej. *Deutsch DTM 4P Male*). Se arrastra al lienzo o se coloca con doble clic. |
| **Árbol de componentes** | Las mismas piezas en árbol. |
| **Propiedades** | Los datos de lo seleccionado, incluidos los campos de usuario. |
| **Reportes** | Lista de materiales, tabla de corte y netlist, en vivo. |
| **Vista previa PDF** | La hoja tal como se exportará. |
| **Proyecto** | Los ensamblajes y planchas del proyecto. |

### Menús

| Menú | Contenido |
|---|---|
| **Archivo** | Proyecto, información y variables de texto, hoja, exportar (PDF, SVG, CSV). |
| **Editar** | Deshacer, portapapeles, duplicar, mover, rotar, espejo y alinear. |
| **Colocar** | Lo que se agrega en la vista actual (cajetín, texto, empalme; o las herramientas de Sistema e Instalación). |
| **Ensamblaje** | Nuevo, renombrar, duplicar, revisiones y librería de ensamblajes. |
| **Inspeccionar** | Verificador de reglas (DRC). |
| **Herramientas** | Tabla de campos, campos de componentes, actualizar desde librerías. |
| **Librería** | Gestor de librerías y creación de piezas, gabinetes y equipos. |
| **Ver**, **Preferencias**, **Ayuda** | Vistas y zoom; tema, idioma y escala; paleta de comandos y atajos. |

---

## Funciones principales

- **Librerías tipo KiCad.** Cada carpeta es una librería compartible:
  conectores, cables, terminales, backshells, gabinetes y equipos de campo.
  Trae librerías de fábrica (Deutsch, Amphenol, Binder, Phoenix Contact,
  Molex, JST, TE, Harting, Neutrik, Aptiv, Anderson, D-Sub, M8/M12/7/8",
  CEE) y se pueden crear propias. *Herramientas ▸ Actualizar desde
  librerías* (Ctrl+F5) pasa los cambios a lo ya colocado.
- **Cara de contacto numerada.** En el Diagrama, los conectores con
  numeración verificada se dibujan por su lado de contacto con el número o
  letra de cada pin; los demás muestran su imagen.
- **Terminales y backshells** compatibles por pieza, elegidos en un selector
  visual con buscador. El DRC avisa si un terminal no corresponde al calibre
  o al borne.
- **Campos de usuario.** Precio, proveedor o cualquier dato propio:
  globales (todos los proyectos) o del proyecto, en *Herramientas ▸ Campos
  de componentes*. La **tabla de campos** los edita en masa como una
  planilla (pegar desde Excel, agrupar por número de parte) y salen como
  columnas en la lista de materiales.
- **Variables de texto.** `${PROJECT}`, `${ASSEMBLY}`, `${DATE}`, las
  propias del proyecto y `${X1:Precio}` en notas, cajetines y campos.
- **Búsqueda por campo.** `Precio<10`, `Proveedor=ACME`, `Precio?` (con
  valor), `!Precio` (vacío), combinables con palabras.
- **DRC** al estilo de KiCad, con severidad por regla, exclusiones e
  informe.
- **Exportación** a PDF y SVG (diagrama, hojas, manual de instalación,
  proyecto completo) con plantilla de hoja propia, y a CSV (listas de
  materiales, tabla de corte, netlist).
- **Español e inglés**, temas claro y oscuro.

## Atajos

| Tecla | Acción |
|---|---|
| Ctrl+Mayús+A | Paleta de comandos |
| Ctrl+F1 | Lista de atajos |
| M / G | Mover lo seleccionado |
| R | Rotar |
| X / Y | Espejo horizontal / vertical |
| Ctrl+D | Duplicar la selección |
| Flechas (Mayús = ×10) | Desplazar un paso de rejilla |
| Inicio · F1 · F2 · Espacio | Ajustar · acercar · alejar · ajustar la hoja |
| Ctrl+L | Alinear por los pines conectados |
| Ctrl+B · Ctrl+T · Ctrl+J | Cajetín · texto · empalme |
| W · J | Hilo · puente (Instalación) |
| Ctrl+Mayús+D | DRC |
| Ctrl+P | Vista previa del PDF |
| Ctrl+F5 | Actualizar desde librerías |

---

## Plantilla de hoja SVG

Una plantilla SVG propia puede llevar estos textos, que se reemplazan al
exportar:

| Texto | Valor |
|---|---|
| `{{project}}` · `{{assembly}}` | proyecto · ensamblaje |
| `{{author}}` · `{{version}}` | autor · versión |
| `{{date}}` | fecha de exportación |
| `{{page}}` · `{{pages}}` | hoja · total de hojas |

Un `<rect id="content" …/>` invisible marca la zona donde va el contenido.
Ejemplo en `plantillas/generica.svg`.

## Estructura

| Ruta | Contenido |
|---|---|
| `wireflash/model/` | Modelo sin interfaz: arnés, sistema, instalación, librerías, reportes, DRC, campos y variables de texto. |
| `wireflash/view/` | Lienzos, piezas dibujadas, diálogos y editores. |
| `wireflash/controller/` | Ventana principal, menús, acciones y exportación PDF/SVG. |
| `wireflash/data/` | Librerías de fábrica (un JSON por pieza) y traducción compilada. |
| `i18n/` | Fuente de la traducción (`.ts`). |
| `librerias/` | Librerías propias (no viene en el repositorio: el programa la crea al primer uso). |
| `plantillas/` | Plantilla de hoja de ejemplo. |
| `docs/` | Manual gráfico del modo Instalación y lista de revisión de conectores. |
| `datos/` | Herramienta para reunir medidas de cada pieza (`actualizar.py`). |
| `packaging/`, `WireFlash.spec`, `build-appimage.sh`, `build.bat` | Empaquetado. |

## Cambios

Lo más nuevo primero.

### 3.0.0 (2026-12-20)

**Vistas nuevas**
- **Sistema** (F4): esquema de gabinetes, cajas de paso y equipos de campo
  unidos por cables; prensaestopas por rosca, conectores pasamuros, extremos
  de cable al aire y uniones en línea. Desde aquí se generan las planchas y
  los ensamblajes, y se actualizan sin perder lo editado a mano.
- **Instalación** (F5): plancha del gabinete a escala 1:1 con rieles DIN,
  canaletas, equipos con huella física, hilos con terminal en cada extremo,
  puentes, enrutado automático y pasos de armado; manual de instalación en
  PDF/SVG.
- **Armado** (F7) y **Crimpado** (F8): hojas de fabricación por arnés y por
  red.

**Librerías**
- Conectores comerciales por fabricante (Deutsch, Amphenol, Binder, Phoenix
  Contact, Molex, JST, TE, Harting, Neutrik, Aptiv, Anderson, D-Sub,
  M8/M12/7/8", CEE), conectores de panel y de cable por separado, y
  compatibilidad por interfaz y género.
- Gabinetes y equipos de campo como piezas de librería (desde un SVG de
  Inkscape o una imagen), cables apantallados y trenzados, terminales y
  backshells compatibles con selector visual.
- Conectores dibujados con las medidas del plano del fabricante y, en el
  Diagrama, su cara de contacto con el número de cada pin.
- Se nombran por su tipo (*M12 5P Male A*, *Deutsch DTM 4P Male*) en el
  panel, el árbol y el selector.
- Sin SKU: solo existe el número de parte.

**Datos y reportes**
- Campos de usuario como en KiCad (globales y del proyecto), tabla de campos
  para editarlos en masa y columnas en la lista de materiales.
- Variables de texto (`${PROJECT}`, `${X1:Precio}`…) y búsqueda por campo
  (`Precio<10`, `Proveedor=ACME`).
- Revisiones A/B/C, largo de pelado por terminal y configuraciones de
  plancha y de ensamblaje.
- Exportar a PDF y SVG lo de cada vista.

**Uso**
- Paleta de comandos y atajos tipo KiCad (mover, rotar, duplicar, ajustar,
  zoom), barras por vista y menú reorganizado con *Herramientas*.
- DRC al estilo de KiCad: severidades, exclusiones con comentario e informe.
- Español e inglés, registro local de cierres inesperados.

**Interno**
- Código separado por responsabilidad (modelo, vistas y controlador en
  módulos pequeños).

### 2.1.0 (2026-07-01)
- Vista previa del PDF en un panel, con páginas y guardado directo.
- Autoguardado y recuperación tras un cierre inesperado.
- Tamaño de letra de la lista de materiales en el PDF y plantilla de hoja
  genérica mejorada.

### 2.0.0 (2026-06-30)
- Tabla de librerías con apodo (global y por proyecto), *Actualizar desde
  librerías* y empaquetado de imágenes en el proyecto.
- Exportación a PDF por ensamblaje o proyecto con vista previa.
- Pines resincronizados al cambiar el conector y limpieza de hilos sueltos.

### Sin número (2026-06-28)
- Reorganización en modelo, vista y controlador; barra de herramientas,
  deshacer y rehacer, cajetín de ensamblaje, parámetros de componente,
  atajos de selección y mejoras de impresión.
- Elegir la carpeta donde se guarda una librería.

### 1.1.0 (2026-06-26)
- Preferencias con escala de gráficos, gestor de librerías, ícono de la
  aplicación, marco de hoja con tamaño y orientación, copiar y cortar.

### Primera versión (2026-06-25)
- Editor de arneses con conectores, cables y librerías, reportes y
  empaquetado para Windows y Linux.

## Licencias de terceros

WireFlash usa **Qt for Python (PySide6)**, distribuido bajo LGPL v3.
