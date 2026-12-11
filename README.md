# WireFlash

Editor local y **100% offline** de **arneses de cableado** (wiring harness):
lienzo gráfico, librerías de conectores/cables/terminales, netlist, reportes
(BOM y tabla de corte) y exportación a **PDF** con plantilla de hoja y cajetín.
Construido con Python + PySide6 (Qt).

## Funcionalidades

- **Editor gráfico** drag-and-drop: conectores y cables (estilo WireViz, el cable
  es un componente de paso), zoom/paneo, snap a rejilla.
- **Librerías estilo KiCad**: cada subcarpeta de `librerias/` es una librería
  compartible (conectores, cables, **terminales**). Edición con sincronización en
  vivo hacia las instancias colocadas.
- **Terminales** por conector y por pin (elegidos de la librería); marca visual en
  el lienzo del pin con terminal asignado.
- **Proyectos con varios ensamblajes**: un proyecto agrupa varios cables armados;
  **librería de ensamblajes** reutilizables entre proyectos.
- **Reportes en vivo**: BOM, tabla de corte y netlist; exportables a CSV.
- **Exportar PDF** (BOM + diagrama) por proyecto o por ensamblaje, en A4/A3/A2/A1
  vertical u horizontal, con **plantilla de hoja** (marco + cajetín) genérica o
  importada desde **SVG**.
- **Cinco modos** sobre el mismo proyecto, de arriba hacia abajo:
  **Sistema** (F4, esquema de cajas, equipos y cables; aquí se abre la
  aplicación), **Instalación** (F5, la plancha de cada caja con cableado por
  pasos), **Diagrama** (F6, el ensamblaje de cada cable), **Armado** (F7, una
  hoja de fabricación por cable) y **Crimpado** (F8, una hoja por red con
  imágenes de terminales). *Actualizar desde librerías* pasa a Ctrl+F5.
- **Librería visual** (panel a la derecha): listas para elegir **tipo**
  (conectores, cables, gabinetes, equipos de tablero, terminales),
  **librería** y **categoría**, buscador y una grilla de miniaturas: la cara
  y el perfil de cada conector, el corte del cable con los colores de sus
  conductores, el dibujo del gabinete con sus salidas. Debajo, la ficha de la
  pieza elegida. Se arrastra al lienzo o se coloca con doble clic; clic
  derecho para editar, duplicar o quitar, y *+ Nuevo…* crea una pieza del
  tipo elegido. El tipo cambia solo con el modo (Instalación muestra los
  equipos de tablero). El árbol de antes sigue en *Ver ▸ Paneles ▸ Árbol de
  componentes*.
- **Barras y menús por modo**: las herramientas de Sistema e Instalación con
  icono y nombre; el menú *Colocar* muestra las del modo en que se está, y
  las del diagrama (empalme, texto, cajetín, girar) solo se activan en el
  Diagrama. *Ver ▸ Paneles* muestra u oculta cada panel. En Sistema e
  Instalación los paneles del diagrama se retiran para dejar más lienzo.
- **Multiidioma** (inglés / español) con Qt Linguist.
- **Temas** claro/oscuro y más.

## Modo Sistema (punto de partida)

La aplicación abre en **Sistema** (F4), y del esquema se genera el resto:
cajas (gabinete NEMA o IP, caja de paso o una plancha dentro de una máquina)
y equipos de campo unidos por cables que salen por **puertos**
(prensaestopas PG / métrico / NPT, conector pasamuros o conector del
equipo, p. ej. Deutsch).

- **Cables**: se arrastran desde cualquier puerto (o clic en el puerto y
  clic en el otro extremo). Al soltar sobre otro puerto se unen; sobre un
  bloque, se le agrega un puerto en el lado más cercano; en el vacío, el
  cable queda **al aire** en un *extremo de cable* (X-1, X-2…) con el
  conector auxiliar, para elegir su conector después. Un extremo de cable
  termina un solo cable: si le llega un segundo, se vuelve una **unión en
  línea** (UL-1…), los dos conectores de los cables enchufados de frente.
  Un prensaestopas lleva un solo
  cable: si ya tiene uno, la caja recibe otro igual.
- **Desde la librería**: un conector soltado sobre un puerto lo cambia (y
  propone su pareja para el cable); sobre un bloque, le agrega un puerto con
  ese conector; en el vacío, crea un equipo con él. Un cable soltado sobre
  un cable del sistema define su tipo.
- Los bloques se mueven arrastrándolos por el cuerpo.

- **Conector auxiliar `AUX-CONN`** (librería *Genéricos*): todo puerto de
  conector nuevo empieza con él, para bosquejar el sistema sin elegir piezas
  todavía. En el ensamblaje toma tantos pines como conductores tenga el
  cable. El DRC lo marca como **error** (regla *placeholder*), en el sistema
  y en el ensamblaje, hasta que se reemplaza por el conector real.
- **Un ensamblaje por arnés**: los cables que llegan al mismo conector son
  una sola pieza y van en la misma hoja (p. ej. *W1+W4 UL-1:A*: el conector
  de UL-1:A con los dos cables). Los conductores del segundo cable toman los
  pines libres del conector. Una unión en línea separa arneses (A y B son
  conectores distintos), igual que un prensaestopas. Los proyectos de antes,
  con una hoja por cable, se juntan al generar sin perder lo hecho a mano en
  cada hoja, y si un cable deja el conector vuelve a su propia hoja.
- **Todo a escala dentro del gabinete**: Instalación dibuja el interior del
  gabinete con su medida exterior de la librería y la plancha centrada; la
  pared queda a la distancia real. Los prensaestopas y conectores de panel
  van **en la pared**, en su lado y posición del Sistema, con su medida (la
  rosca del prensaestopas, la brida del conector) y el conector del cable
  enchufado afuera. Un cable jalado entra por su salida.
- **Conectores de panel**: un puerto de conector en un gabinete es un
  conector de panel (pasamuros). Al generar, su parte trasera se pone en la
  pared, a escala y sin ocupar plancha, con sus pines listos para cablear con
  *Hilo*. Sigue al puerto del Sistema (se mueve allá); si cambia de conector
  se actualiza y si se borra sale de la pared. El DRC no lo cuenta como
  fuera de la plancha ni encimado.
- **Definirlos desde Instalación**: un conector de panel de la librería
  soltado en la pared (o en el hueco entre la plancha y la pared) se agrega
  como salida del gabinete también en el Sistema, en la pared más cercana y
  en un lugar libre, con su pareja propuesta para el cable.
- **Generar planchas y ensamblajes**: botón de la barra del Sistema, y
  automático al salir del modo. Crea la plancha de cada caja y el ensamblaje
  de cada arnés, y **actualiza** los que cambiaron en el sistema: tipo de
  cable y conductores, largo, conector de cada extremo (se reemplaza en su
  lugar y los hilos siguen enganchados) y nombre del puerto. Lo que se cambió
  solo en el ensamblaje (posiciones, terminales, hilos quitados a mano) se
  conserva.
- Doble clic en una **caja** abre su plancha en Instalación; doble clic en un
  **cable**, su ensamblaje en el Diagrama. Al jalar en la caja un cable del
  sistema, entra por el borde del lado de su prensaestopas.
- Un ensamblaje que no sale de ningún cable del sistema aparece en el DRC
  como información (*sys-asm-orphan*).
- Los proyectos de antes, sin sistema, abren en el Diagrama.

## Conectores de panel

La librería **Conectores de panel** trae, genéricos, las versiones de panel
que se enchufan con los conectores de cable de las otras librerías: bases
CEE (IEC 60309) empotrables, receptáculos Deutsch DT con brida, M12 y 7/8"
de montaje frontal, heavy duty con módulo RJ45, RJ45 y USB IP67 pasamuros.
Cada uno declara su pareja, que se propone sola para el cable, y trae una
huella de pared aproximada (brida y fondo en mm, *por verificar*). Los números
de parte son genéricos (`PNL-…`): para el pedido, se reemplazan por los del
fabricante que se use.

## Gabinetes en la librería

Los gabinetes son piezas de librería, como los conectores. Los de fábrica
están en la librería **Gabinetes**, cada uno con su dibujo: NEMA, cajas de
paso, IEC, policarbonato con tapa transparente, acero inoxidable y armarios
de piso (medidas genéricas de referencia); los
propios se guardan en una librería tuya (*Librería ▸ Nuevo gabinete (SVG de
Inkscape)…* o clic derecho en tu librería ▸ *Nuevo gabinete aquí…*).

- **Medidas**: exterior (ancho, alto, profundidad) y de la plancha de montaje.
  La plancha da el tamaño de la plancha en Instalación.
- **Dibujo**: un SVG hecho en Inkscape. Al importarlo se leen:
  - la **página** = medida exterior del gabinete (*Documento ▸ Ajustar página
    al dibujo*, unidades en mm);
  - un rectángulo con etiqueta `plancha` = plancha de montaje;
  - círculos en una capa `puertos` con etiquetas como `PG1 PG13.5` o
    `X1 DT04-4P` = salidas de cable (prensaestopas o pasamuros). El lado y la
    posición salen del borde más cercano.

  El dibujo se guarda en `images/` de la librería sin la capa de puertos, y
  así se ve el gabinete en el esquema del Sistema.
- **Salidas de cable**: en el editor se agregan con un clic en el borde del
  dibujo y se mueven arrastrándolas; en la tabla se cambia nombre, tipo,
  pieza, lado y posición en mm.
- En el Sistema, un gabinete soltado desde la librería en el vacío crea una
  caja con sus salidas en su lugar; soltado sobre una caja (o elegido en su
  panel) le cambia el tipo: las salidas con el mismo nombre conservan sus
  cables.
- Una librería puede ordenar sus piezas en subcarpetas (`enclosures/`,
  `connectors/`…); se leen todas.

## Modo Instalación (caja NEMA / tablero)

Representa la plancha de montaje en milímetros reales y genera un **manual de
fabricación paso a paso**, como los de un gabinete de control:

1. **Plancha**: *Nueva plancha* (tamaño, color, imagen de fondo opcional) y
   rieles **DIN 35 mm** o **canaletas**.
2. **Equipos**: se arrastran desde el panel de componentes (conectores de
   librería). Cada componente puede tener una **huella física** (editor de
   componentes ▸ pestaña *Física (instalación)*): tamaño, imagen frontal,
   posición de cada borne y **puentes internos** (p. ej. entrada/salida de una
   bornera). Sin huella propia se usa una genérica. Se enganchan solos al riel
   DIN; `R` rota.
3. **Hilos**: herramienta *Hilo* (`W`): clic en un borne, quiebres en ángulo
   recto sobre la plancha (`Mayús` = libre) y clic en otro borne. La longitud
   de corte se mide sobre la ruta + holgura y se redondea al centímetro (o se
   fija a mano). Color, AWG, **terminal en cada extremo** (puntera, ojo,
   horquilla, pin, faston) y señal por hilo; si el terminal no corresponde al
   calibre se avisa al momento.
   **Puentes**: herramienta *Puente* (`J`): primer y último borne de la fila.
4. **Jalar del diagrama**: los cables de los ensamblajes se traen a la plancha
   con *Jalar a la plancha*; sus conductores se **aterrizan solos** en los
   equipos enlazados al conector del diagrama (misma referencia o campo
   *Enlace al diagrama*), por número de pin. Los extremos se pueden reasignar.
5. **Pasos**: *Agrupar por conexiones* propone un paso por cada grupo de hilos
   unidos por bornes en común (incluidos los puentes internos) y un paso por
   cable. Se pueden renombrar, ordenar, anotar y reasignar. Al elegir un paso,
   lo anterior se ve atenuado y lo nuevo a color con su longitud.
6. **DRC** (*Inspeccionar ▸ Verificador de reglas*, `Ctrl+Mayús+D`), al
   estilo de KiCad: terminal vs calibre, tipo de terminal vs borne (tornillo,
   resorte, perno, lengüeta), perno, entradas por borne, terminales dobles y
   triples, compatibilidad con el conector del diagrama, equipos fuera o
   solapados y elementos sin paso. Clic para ir al problema, exclusiones,
   severidad por regla e informe `.rpt`.
7. **Exportar ▸ Manual de instalación** (PDF, SVG o vista previa): hoja general
   con la lista de materiales y una hoja por paso con su figura y tabla.

Librerías de fábrica separadas: **Estándar** (arnés), **Gabinete** (equipos
genéricos de riel DIN: borneras de 1, 2 y 3 pisos, PE, resorte, interruptor,
fuente, relé, barra de tierra) y **Terminales** (punteras simples, dobles y
triples, ojos, horquillas, pines y faston). Los equipos propios se crean como
componentes de una librería.

**Eje del riel DIN**: en la huella del equipo (editor de huella, junto a
*Montaje*) se indica a qué distancia del borde de arriba va el eje del riel.
Muchos equipos no van centrados en el riel (las fuentes de 24 V, por
ejemplo); con ese dato encajan en el riel a su altura real y el DRC los
reconoce montados. En 0 va centrado. El editor muestra la franja de 35 mm del
riel sobre el dibujo.

Manual gráfico de uso: [`docs/Manual_Modo_Instalacion.pdf`](docs/Manual_Modo_Instalacion.pdf).

## Ejecutar (desarrollo)

```bash
./run.sh            # crea .venv e instala PySide6 la primera vez
# o manualmente:
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

## Empaquetar

### Windows (.exe)

```bat
build.bat
```
Genera `dist\WireFlash.exe`: **un solo archivo** portable. Cópialo a cualquier PC
con Windows; las carpetas de datos se crean junto al `.exe` al primer uso.

### Linux (AppImage)

```bash
./build-appimage.sh
```
Genera `WireFlash-x86_64.AppImage`: un solo archivo portable. Requiere conexión la
primera vez (descarga `appimagetool`). Como el AppImage se monta en solo lectura,
las librerías/proyectos del usuario se guardan en `~/.local/share/WireFlash/`.

> PyInstaller compila para el SO en el que se ejecuta: el `.exe` se construye en
> Windows y el AppImage en Linux.

## Plantilla de hoja SVG (PDF)

La plantilla SVG admite estos *placeholders* de texto, que el programa
**sobrescribe** con los datos del proyecto al exportar:

| Placeholder | Valor |
|---|---|
| `{{project}}`  | nombre del proyecto |
| `{{assembly}}` | nombre del ensamblaje |
| `{{author}}`   | autor del proyecto |
| `{{version}}`  | versión del proyecto |
| `{{date}}`     | fecha de exportación |
| `{{page}}` / `{{pages}}` | nº de hoja / total |

Un `<rect id="content" .../>` (invisible) define la zona donde se dibuja el BOM o
el diagrama. Ejemplo completo en `plantillas/generica.svg`.

## Estructura

| Ruta | Rol |
|---|---|
| `wireflash/model/` | modelo: `harness.py` (proyecto, ensamblajes, netlist), `system.py` (modo Sistema), `install.py` (planchas del modo Instalación), `terminals.py` y `drc.py` (terminales y verificador de reglas), `library.py`, `reports.py`, `templates.py` |
| `wireflash/view/` | lienzo del diagrama (`scene.py`, `items.py`, `canvas.py`), modos Armado/Crimpado (`buildsheet.py`, `crimpsheet.py`), modo Sistema (`systemmode.py`), modo Instalación (`installmode.py`, `installscene.py`, `installdraw.py`), diálogos y editor de huella (`dialogs.py`, `footprint_editor.py`), DRC (`drcdialog.py`), `theme.py`, `icons.py` |
| `wireflash/controller/` | `mainwindow.py` (ventana, menús, modos) y `pdf_export.py` (PDF/SVG y manual de instalación) |
| `wireflash/i18n.py`, `i18n/wireflash_es.ts` | idiomas (fuente `.ts`; compilado en `wireflash/data/i18n/`) |
| `wireflash/data/components/`, `lib_cables/`, `lib_terminales/`, `lib_tablero/` | librerías de fábrica Genéricos, Cables, Terminales y Equipos de tablero (un JSON por componente) |
| `wireflash/data/lib_<fabricante>/` | conectores comerciales por fabricante o familia (Deutsch, Amphenol, Molex, JST, TE, Aptiv, Harting, Neutrik, Phoenix Contact, Anderson, circulares M8/M12/7/8, D-Sub, CEE); lista de revisión en `docs/Revision_conectores.csv` |
| `docs/` | manual gráfico (Sistema e Instalación) |
| `librerias/`, `plantillas/`, `ejemplo_arnes.json` | datos de ejemplo |
| `WireFlash.spec`, `build.bat`, `build-appimage.sh`, `packaging/` | empaquetado |
