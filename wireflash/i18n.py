"""Idioma de la interfaz.

El idioma fuente del código es el inglés; las traducciones compiladas (.qm)
viven en ``data/i18n/`` dentro del paquete (igual que la librería estándar),
por lo que viajan con el ejecutable sin tocar el empaquetado. La elección se
guarda con ``QSettings``; ``"system"`` sigue el idioma del sistema operativo.
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import (
    QCoreApplication, QLibraryInfo, QLocale, QSettings, QTranslator,
    QT_TRANSLATE_NOOP)

from .model import reports as _reports

_FROZEN = getattr(sys, "frozen", False)
_PKG_DIR = os.path.dirname(__file__)
_PKG_NAME = (__package__ or os.path.basename(_PKG_DIR)).split(".")[0]

if _FROZEN and hasattr(sys, "_MEIPASS"):
    _I18N_DIR = os.path.join(sys._MEIPASS, _PKG_NAME, "data", "i18n")
else:
    _I18N_DIR = os.path.join(_PKG_DIR, "data", "i18n")

# código -> nombre nativo (el inglés es el idioma fuente, sin .qm propio)
LANGUAGES = {"en": "English", "es": "Español"}
SYSTEM = "system"
DEFAULT = SYSTEM


def _settings() -> QSettings:
    return QSettings("WireFlash", "WireFlash")


def saved_language() -> str:
    code = str(_settings().value("language", DEFAULT))
    return code if code == SYSTEM or code in LANGUAGES else DEFAULT


def save_language(code: str) -> None:
    if code == SYSTEM or code in LANGUAGES:
        _settings().setValue("language", code)


# Marcadores para lupdate: etiquetas por defecto que viven en el modelo
# (harness.py, sin dependencia de Qt) y se traducen en la vista con
# QCoreApplication.translate("model", ...).
_MODEL_LABELS = (
    QT_TRANSLATE_NOOP("model", "PN"),
    QT_TRANSLATE_NOOP("model", "Description"),
    QT_TRANSLATE_NOOP("model", "Qty"),
    QT_TRANSLATE_NOOP("model", "Item"),
)

# Marcadores para lupdate: etiquetas de los reportes (BOM/corte/netlist) y del
# PDF exportado, traducidas vía el helper _tr de reports.py / pdf_export.py.
_REPORT_LABELS = (
    QT_TRANSLATE_NOOP("reports", "Backshell"),
    QT_TRANSLATE_NOOP("reports", "Backshell adapter"),
    QT_TRANSLATE_NOOP("reports", "(no PN)"),
    QT_TRANSLATE_NOOP("reports", "(cable without PN)"),
    QT_TRANSLATE_NOOP("reports", "Connector"),
    QT_TRANSLATE_NOOP("reports", "Terminal"),
    QT_TRANSLATE_NOOP("reports", "Cable"),
    QT_TRANSLATE_NOOP("reports", "Cable (to cut)"),
    QT_TRANSLATE_NOOP("reports", "Loose wire"),
    QT_TRANSLATE_NOOP("reports", "pc"),
    QT_TRANSLATE_NOOP("reports", "{0} wires AWG{1} · {2}"),
    QT_TRANSLATE_NOOP("reports", "{0} cut(s) · {1} conductors"),
    QT_TRANSLATE_NOOP("reports", "{0} piece(s)"),
    QT_TRANSLATE_NOOP("reports", "JUMPER"),
    QT_TRANSLATE_NOOP("reports", "Category"),
    # manual de instalación (pdf_export)
    QT_TRANSLATE_NOOP("reports", "Wiring without step"),
    QT_TRANSLATE_NOOP("reports", "(continued)"),
    QT_TRANSLATE_NOOP("reports", "Bill of materials"),
    QT_TRANSLATE_NOOP("reports", "Device"),
    QT_TRANSLATE_NOOP("reports", "Figure {0}: {1}"),
    QT_TRANSLATE_NOOP("reports", "Length (cm)"),
    QT_TRANSLATE_NOOP("reports", "Overview"),
    QT_TRANSLATE_NOOP("reports", "Part number"),
    QT_TRANSLATE_NOOP("reports", "Rail"),
    QT_TRANSLATE_NOOP("reports", "Wire"),
    QT_TRANSLATE_NOOP("reports", "Wiring step {0} of {1}"),
    QT_TRANSLATE_NOOP("reports", "pcs"),
    QT_TRANSLATE_NOOP("reports", "Item"),
    QT_TRANSLATE_NOOP("reports", "Description"),
    QT_TRANSLATE_NOOP("reports", "Quantity"),
    QT_TRANSLATE_NOOP("reports", "Qty"),
    QT_TRANSLATE_NOOP("reports", "Unit"),
    QT_TRANSLATE_NOOP("reports", "Signal"),
    QT_TRANSLATE_NOOP("reports", "Color"),
    QT_TRANSLATE_NOOP("reports", "Length(mm)"),
    QT_TRANSLATE_NOOP("reports", "Length (mm)"),
    QT_TRANSLATE_NOOP("reports", "Strip (mm)"),
    QT_TRANSLATE_NOOP("reports", "From"),
    QT_TRANSLATE_NOOP("reports", "To"),
    QT_TRANSLATE_NOOP("reports", "Pins"),
    QT_TRANSLATE_NOOP("reports", "Cut list"),
    QT_TRANSLATE_NOOP("reports", "Bill of materials — Purchasing (totals)"),
    QT_TRANSLATE_NOOP("reports", "Diagram"),
    QT_TRANSLATE_NOOP("reports", "System diagram"),
    QT_TRANSLATE_NOOP("reports", "Scale 1:{0}"),
    QT_TRANSLATE_NOOP("reports", "Print preview"),
    QT_TRANSLATE_NOOP("reports", "Jumper"),
    QT_TRANSLATE_NOOP("reports", "(detail)"),
)

# mensajes del lienzo del modo Instalación (helper _tr de view/installscene.py)
_INSTALLSCENE_LABELS = (
    QT_TRANSLATE_NOOP("installscene", "Wire: click a terminal, click on the "
                      "plate to add bends (Shift = free angle), click another "
                      "terminal to finish · Backspace undoes a bend · Esc "
                      "cancels"),
    QT_TRANSLATE_NOOP("installscene", "Start the wire on a terminal"),
    QT_TRANSLATE_NOOP("installscene", "Wire {0} → {1}: {2}"),
    QT_TRANSLATE_NOOP("installscene", "{0} end {1} plugged into {2} {3}"),
    QT_TRANSLATE_NOOP("installscene", "{0}: {1} plugged into {2} {3}"),
    QT_TRANSLATE_NOOP("SystemScene", "Connector inside the enclosure plugged "
                      "into a device inside the enclosure · Delete unplugs "
                      "it"),
    QT_TRANSLATE_NOOP("installscene", "Jumper: click the first terminal and then the last one of the row; every terminal in between is bridged · Esc cancels"),
    QT_TRANSLATE_NOOP("installscene", "A jumper needs at least two aligned terminals on different devices"),
    QT_TRANSLATE_NOOP("installscene", "Jumper {0}: {1} → {2}"),
    QT_TRANSLATE_NOOP("installscene", "Cancelled"),
    QT_TRANSLATE_NOOP("installscene", "Click on a terminal"),
    QT_TRANSLATE_NOOP("SystemScene", "Cable: click a port (gland or "
                      "connector) and then the port at the other end · Esc "
                      "cancels"),
    QT_TRANSLATE_NOOP("SystemScene", "Click on a port"),
    QT_TRANSLATE_NOOP("SystemScene", "Bending the cable · Shift + drag "
                      "moves it with its loose ends · right click → "
                      "Automatic route undoes the bend"),
    QT_TRANSLATE_NOOP("SystemScene", "Cable {0} · not defined"),
    QT_TRANSLATE_NOOP("SystemScene", "Now click the other end: a port, a "
                      "block (it gets a new port) or empty space (cable end "
                      "in the air) · Esc cancels"),
    QT_TRANSLATE_NOOP("presets", "Junction box 160×160 mm"),
    QT_TRANSLATE_NOOP("presets", "Junction box 250×200 mm"),
    QT_TRANSLATE_NOOP("presets", "Junction box 300×250 mm"),
    QT_TRANSLATE_NOOP("installscene", "Landing finished"),
    QT_TRANSLATE_NOOP("installscene",
                      "Drag to move the bend · double click removes it"),
    QT_TRANSLATE_NOOP("installscene", "Conductor {0} ({1}), end {2}: drag it "
                      "onto a terminal"),
    QT_TRANSLATE_NOOP("installscene", "Drop it on a terminal"),
    QT_TRANSLATE_NOOP("installscene", "{0} conductor {1} ({2}) → {3}"),
    QT_TRANSLATE_NOOP("installscene", "{0} end {1}: click the terminal for "
                      "conductor {2} ({3}) · Esc ends"),
)

# etiquetas de las hojas de armado (modo Armado y export), traducidas vía el
# helper _tr de view/buildsheet.py
_BUILDSHEET_LABELS = (
    QT_TRANSLATE_NOOP("buildsheet", "Jumpers / loose wires"),
    QT_TRANSLATE_NOOP("buildsheet", "Cable {0}"),
    QT_TRANSLATE_NOOP("buildsheet", "Backshells"),
    QT_TRANSLATE_NOOP("buildsheet", "adapter {0}"),
    QT_TRANSLATE_NOOP("buildsheet", "Color"),
    QT_TRANSLATE_NOOP("buildsheet", "From"),
    QT_TRANSLATE_NOOP("buildsheet", "Term."),
    QT_TRANSLATE_NOOP("buildsheet", "strip {0} mm"),
    QT_TRANSLATE_NOOP("buildsheet", "To"),
    QT_TRANSLATE_NOOP("buildsheet", "Signal"),
    QT_TRANSLATE_NOOP("buildsheet", "Cut from"),
    QT_TRANSLATE_NOOP("buildsheet", "Length (mm)"),
    QT_TRANSLATE_NOOP("buildsheet", "No cables to build in this assembly"),
)

# etiquetas de las hojas de crimpado (vista de crimpado y export), traducidas
# vía el helper _tr de view/crimpsheet.py
_CRIMPSHEET_LABELS = (
    QT_TRANSLATE_NOOP("crimpsheet", "Crimping — {0}"),
    QT_TRANSLATE_NOOP("crimpsheet", "SPLICES"),
    QT_TRANSLATE_NOOP("crimpsheet", "strip {0} mm"),
    QT_TRANSLATE_NOOP("crimpsheet", "(unconnected)"),
    QT_TRANSLATE_NOOP("crimpsheet", "No connections to crimp in this assembly"),
)

# mensajes y reglas del DRC (model/drc.py, sin Qt): contexto "drc"
_DRC_LABELS = (
    QT_TRANSLATE_NOOP("drc", "Terminal {0} is not in the libraries: it cannot be verified."),
    QT_TRANSLATE_NOOP("drc", "Wire {0}: terminal {1} no longer exists on the device."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} terminals/wires in a terminal that admits {2}. Use a twin ferrule or a jumper."),
    QT_TRANSLATE_NOOP("drc", "{0}: terminal {1} is for {2} wires but {3} wire(s) use it there."),
    QT_TRANSLATE_NOOP("drc", "Jumper {0}: one of its terminals no longer exists."),
    QT_TRANSLATE_NOOP("drc", "Jumper {0} joins two terminals of the same device."),
    QT_TRANSLATE_NOOP("drc", "Device {0} is outside the plate."),
    QT_TRANSLATE_NOOP("drc", "Devices {0} and {1} overlap."),
    QT_TRANSLATE_NOOP("drc", "{0} ({1}) is not a DIN rail device but sits "
                      "on a DIN rail."),
    QT_TRANSLATE_NOOP("drc", "{0} wire(s)/cable(s)/jumper(s) are not in any step of the manual."),
    QT_TRANSLATE_NOOP("drc", "Cable {0}: {1} conductor(s) not landed on the plate."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} AWG wire with terminal {2} for {3} AWG ({4})."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} AWG wire with terminal {2} for {3} AWG ({4}); {5} is interchangeable there and fits."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} AWG wire, terminal {2} admits {3} AWG."),
    QT_TRANSLATE_NOOP("drc", "{0}: terminal {1} ({2}) does not accept {3}."),
    QT_TRANSLATE_NOOP("drc", "{0}: terminal {1} is for {2} but the stud of {3} is {4}."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} wires in terminal {2}, which admits {3}."),
    QT_TRANSLATE_NOOP("drc", "{0}: terminal {1} is not in the compatible list of {2}."),
    QT_TRANSLATE_NOOP("drc", "Terminal wire range does not match the wire gauge"),
    QT_TRANSLATE_NOOP("drc", "More wires than the terminal admits (diagram)"),
    QT_TRANSLATE_NOOP("drc", "Terminal not in the connector's compatible list"),
    QT_TRANSLATE_NOOP("drc", "Terminal not found in the libraries"),
    QT_TRANSLATE_NOOP("drc", "Twin/triple terminal not shared by its wires"),
    QT_TRANSLATE_NOOP("drc", "Wire gauge outside the device terminal range"),
    QT_TRANSLATE_NOOP("drc", "Terminal type not accepted by the device terminal"),
    QT_TRANSLATE_NOOP("drc", "Ring/fork size does not match the stud"),
    QT_TRANSLATE_NOOP("drc", "Too many wires/terminals in one device terminal"),
    QT_TRANSLATE_NOOP("drc", "Wire lands on a terminal that no longer exists"),
    QT_TRANSLATE_NOOP("drc", "Jumper on a terminal that no longer exists"),
    QT_TRANSLATE_NOOP("drc", "Jumper joins two terminals of the same device"),
    QT_TRANSLATE_NOOP("drc", "Device outside the plate"),
    QT_TRANSLATE_NOOP("drc", "Overlapping devices"),
    QT_TRANSLATE_NOOP("drc", "Device that is not DIN mountable on a DIN "
                      "rail"),
    QT_TRANSLATE_NOOP("drc", "Items not in any step of the manual"),
    QT_TRANSLATE_NOOP("drc", "Cable conductors not landed on the plate"),
    QT_TRANSLATE_NOOP("drc", "System port without its mating connector"),
    QT_TRANSLATE_NOOP("drc", "Connectors at a system port do not mate"),
    QT_TRANSLATE_NOOP("drc", "Cable with more conductors than connector "
                      "pins"),
    QT_TRANSLATE_NOOP("drc", "System port without cable"),
    QT_TRANSLATE_NOOP("drc", "Same gender at both sides of a system port"),
    QT_TRANSLATE_NOOP("drc", "Cable outside the clamping range of its "
                      "gland"),
    QT_TRANSLATE_NOOP("drc", "{0}: cable {1} is {2} mm but {3} clamps "
                      "{4}–{5} mm."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} and {2} are both pins or both "
                      "sockets."),
    QT_TRANSLATE_NOOP("drc", "Port {0}:{1} has no cable."),
    QT_TRANSLATE_NOOP("drc", "{0}: the cable {1} gets {2} itself; its mating "
                      "connector is {3}."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} does not mate with {2}."),
    QT_TRANSLATE_NOOP("drc", "Cable {0} has {1} conductors but {2} at {3} "
                      "has {4} pins."),
    QT_TRANSLATE_NOOP("drc", "Auxiliary connector not replaced by a real "
                      "part"),
    QT_TRANSLATE_NOOP("drc", "System"),
    QT_TRANSLATE_NOOP("drc", "Cable connector on an enclosure wall, or panel "
                      "connector on a cable"),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} is a cable connector; the enclosure "
                      "wall takes a panel one."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} is a panel connector; it does not go "
                      "on a cable."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} is a fixed (surface-mounted) connector; "
                      "it does not go on a cable."),
    QT_TRANSLATE_NOOP("drc", "Cable or conductors that do not fit in the "
                      "connector at its end"),
    QT_TRANSLATE_NOOP("drc", "{0}: cable {1} is {2} mm{3} but {4} takes up "
                      "to {5} mm."),
    QT_TRANSLATE_NOOP("drc", "{0}: the conductors of {1} are {2} mm{3} but "
                      "the seals of {4} take up to {5} mm."),
    QT_TRANSLATE_NOOP("drc", "{0}: the conductors of {1} are {2} mm{3}; the "
                      "seals of {4} need at least {5} mm (they would not "
                      "seal)."),
    QT_TRANSLATE_NOOP("drc", " (estimated)"),
    QT_TRANSLATE_NOOP("drc", "{0}: cable {1} is {2} mm{3}; the gland of {4} "
                      "needs at least {5} mm (it would not seal)."),
    QT_TRANSLATE_NOOP("drc", "Backshell not made for its connector"),
    QT_TRANSLATE_NOOP("drc", "{0}: backshell {1} is not made for {2}."),
    QT_TRANSLATE_NOOP("drc", "{0}: {1} is an adapter; it goes on a "
                      "backshell, not on the connector."),
    QT_TRANSLATE_NOOP("drc", "{0}: adapter {1} needs a backshell that takes "
                      "it."),
    QT_TRANSLATE_NOOP("drc", "Assemblies"),
    QT_TRANSLATE_NOOP("drc", "Panels (installation)"),
    QT_TRANSLATE_NOOP("drc", "Assembly not generated from any system cable"),
    QT_TRANSLATE_NOOP("drc", "{0}: auxiliary connector {1}; replace it with "
                      "a real part."),
    QT_TRANSLATE_NOOP("drc", "Assembly {0} does not come from any cable of "
                      "the system."),
)

# referencias vivas: Qt no retiene los QTranslator instalados
_translators: list[QTranslator] = []

# los reportes (capa de modelo, sin Qt) traducen con Qt a través de esto
_reports.set_translator(QCoreApplication.translate)


def install_translators(app) -> None:
    """Carga las traducciones (de Qt y de la app) según la preferencia."""
    code = saved_language()
    locale = QLocale() if code == SYSTEM else QLocale(code)
    qt_dir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for prefix, directory in (("qtbase", qt_dir), (_PKG_NAME, _I18N_DIR)):
        tr = QTranslator(app)
        if tr.load(locale, prefix, "_", directory):
            app.installTranslator(tr)
            _translators.append(tr)
