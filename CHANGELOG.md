# Cambios

Lo más nuevo primero.

## 3.1.0-alpha.1 (2026-12-22, experimental)

**Sistema**
- Separar una unión en línea desde el menú contextual: vuelven a quedar dos
  extremos de cable, sin deshacer todo lo que vino después.
- Un conector de extremo puede llevar varios cables (un Deutsch o un M12
  con dos cables por detrás): el cable nuevo sale del mismo conector y los
  dos forman un solo arnés. Arrastrar de un conector de extremo a otro
  tiende un cable entre ambos; la unión en línea se hace soltando el
  bloque de un extremo sobre otro.
- *Conectores compatibles* en el clic derecho: abre el selector visual con
  sólo los modelos de la misma interfaz y género (con su rango de cable),
  para elegir el que corresponde (por ejemplo, el de cable más grueso).
- El extremo de un cable muestra debajo de su nombre el modelo de su
  conector.
- *Conectores que se enchufan* en el clic derecho: el selector visual con
  las contrapartes del conector. En un extremo de cable, la elegida queda
  enchufada como unión en línea, lista para tender el cable siguiente; en
  un equipo, pasa a ser el conector del cable que le llega.
- En el selector de conectores, cada miniatura muestra su número de parte
  y su rango de cable (los de una misma familia se ven iguales), y el
  conector actual va marcado con ✓.
- El clic derecho sobre el conector de un bloque abre el menú de ese
  bloque (su conector y los compatibles), aunque el cable quede encima.
- Arrastrar un cable dobla su recorrido; con Mayús se mueve junto con sus
  extremos al aire. *Recorrido automático* quita el doblez.
- Deshacer funciona también después de pasar por el Diagrama.
- Los conectores que agrega el ensamblaje generado ya no quedan fuera de la
  hoja.

**Instalación**
- Los quiebres de hilos y de conductores de cable quedan en ángulo recto: el
  doble clic los pone sobre la línea, al moverlos se agregan los codos
  necesarios y al soltarlos se borran las esquinas alineadas.

**Diagrama y librerías**
- Favoritos: la estrella arriba a la izquierda de cada miniatura marca o
  desmarca con un clic. Los favoritos salen primero en la librería y en
  los selectores visuales (conectores, cables, backshells), en todas las
  vistas y proyectos.
- X e Y también voltean los cables: X cambia sus lados izquierdo y
  derecho, Y pone el conductor 1 abajo. Las conexiones no cambian.
- Cara de contacto con el número de cada pin para M12 B, D y X, M8 y 7/8",
  tomada de los planos de Binder y FineCables.
- Los conectores sin cara comprobada ni foto muestran su dibujo de lado.
- Los M8 de 3 polos se numeran 1, 3 y 4, como en el plano del fabricante.
  Los proyectos que ya los usan conservan sus pines hasta *Actualizar desde
  librerías*.

**Fluidez**
- El panel de librería guarda las miniaturas ya dibujadas y completa las
  que faltan sin trabar el programa: desde el código, el arranque pasa de
  0,9 s a 0,5 s, abrir un proyecto de 0,7 s a 0,2 s, y cambiar de vista ya
  no se traba (de 0,6 s a 0,1 s).
- Sistema guarda el dibujo de cada bloque y el contorno de sus textos:
  redibujar cuesta menos de la mitad.

**Estabilidad y empaquetado**
- Corregida una caída al hacer clic o redibujar en Sistema.
- La AppImage pasa de 317 MB a 83 MB y arranca en 0,7 s en vez de 3,4 s:
  lleva solo los módulos de Qt que se usan y ya no se descomprime en cada
  arranque.
- La compilación de la AppImage en GitHub ya no falla al armar el ícono.

## 3.0.0 (2026-12-20)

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

## 2.1.0 (2026-07-01)
- Vista previa del PDF en un panel, con páginas y guardado directo.
- Autoguardado y recuperación tras un cierre inesperado.
- Tamaño de letra de la lista de materiales en el PDF y plantilla de hoja
  genérica mejorada.

## 2.0.0 (2026-06-30)
- Tabla de librerías con apodo (global y por proyecto), *Actualizar desde
  librerías* y empaquetado de imágenes en el proyecto.
- Exportación a PDF por ensamblaje o proyecto con vista previa.
- Pines resincronizados al cambiar el conector y limpieza de hilos sueltos.

## Sin número (2026-06-28)
- Reorganización en modelo, vista y controlador; barra de herramientas,
  deshacer y rehacer, cajetín de ensamblaje, parámetros de componente,
  atajos de selección y mejoras de impresión.
- Elegir la carpeta donde se guarda una librería.

## 1.1.0 (2026-06-26)
- Preferencias con escala de gráficos, gestor de librerías, ícono de la
  aplicación, marco de hoja con tamaño y orientación, copiar y cortar.

## Primera versión (2026-06-25)
- Editor de arneses con conectores, cables y librerías, reportes y
  empaquetado para Windows y Linux.
