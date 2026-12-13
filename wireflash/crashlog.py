"""Registro local del programa y de sus cierres inesperados.

En la carpeta de registros quedan:

- ``wireflash.log``: arranque, modo, menús y mensajes de la barra de estado,
  avisos de Qt y errores de Python (rota a 1 MB, tres anteriores);
- ``cierre-<fecha>.txt``: un informe por cada vez que el programa se cayó o
  dejó de responder, con la pila de Python y lo último del registro.

Nada se envía a ninguna parte. Una caída dentro de Qt no pasa por ninguna
excepción de Python: la pila la escribe faulthandler en el archivo de la
sesión, y el informe se arma en el arranque siguiente."""

from __future__ import annotations

import faulthandler
import glob
import logging
import os
import platform
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import (QLockFile, QStandardPaths, QTimer, QtMsgType,
                            qInstallMessageHandler, qVersion)

from . import __version__

log = logging.getLogger("wireflash")

LOG_NAME = "wireflash.log"
HANG_SECONDS = 10       # sin responder este tiempo: se anota dónde está
_TAIL_BYTES = 20000     # cuánto del registro se copia al informe
_KEEP_REPORTS = 10
# lo que escribe faulthandler al caerse o al vencer el tiempo
_MARKS = ("Fatal Python error", "Windows fatal exception", "Timeout (")


def log_dir() -> str:
    base = QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
    return os.path.join(base, "logs")


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _tail(path: str) -> str:
    text = _read(path)[-_TAIL_BYTES:]
    return text.partition("\n")[2] if len(text) == _TAIL_BYTES else text


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


class CrashLog:
    """Registro de una sesión: ``start()`` al abrir, ``stop()`` al salir."""

    def __init__(self, folder: str = "") -> None:
        self.folder = folder or log_dir()
        self.reports: list[str] = []     # informes de sesiones anteriores
        self._handler = None
        self._file = None
        self._lock = None
        self._timer = None
        self._last_msg = ""
        self._hooks = None

    # ----- arranque y salida --------------------------------------------
    def start(self) -> None:
        os.makedirs(self.folder, exist_ok=True)
        self._collect()
        self._handler = RotatingFileHandler(
            os.path.join(self.folder, LOG_NAME), maxBytes=1_000_000,
            backupCount=3, encoding="utf-8")
        self._handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(process)d] %(levelname)s %(message)s"))
        log.addHandler(self._handler)
        log.setLevel(logging.INFO)
        head = (f"WireFlash {__version__} · Python "
                f"{platform.python_version()} · Qt {qVersion()} · "
                f"{platform.platform()}")
        log.info("--- %s", head)

        stem = os.path.join(self.folder, f"sesion-{os.getpid()}")
        self._lock = QLockFile(stem + ".lock")
        self._lock.setStaleLockTime(0)
        self._lock.tryLock(0)
        self._file = open(stem + ".txt", "w", encoding="utf-8", buffering=1)
        self._file.write(f"{head}\nInicio: {time.strftime('%F %T')}\n\n")
        faulthandler.enable(self._file, all_threads=True)

        self._hooks = (sys.excepthook, threading.excepthook)
        sys.excepthook = self._on_exception
        threading.excepthook = lambda a: self._on_exception(
            a.exc_type, a.exc_value, a.exc_traceback)
        qInstallMessageHandler(self._on_qt)

    def stop(self) -> None:
        if self._file is None:
            return
        if self._timer is not None:
            self._timer.stop()
        faulthandler.cancel_dump_traceback_later()
        faulthandler.disable()
        qInstallMessageHandler(None)
        sys.excepthook, threading.excepthook = self._hooks
        log.info("Cierre normal")
        path = self._file.name
        self._file.close()
        self._file = None
        # si en algún momento dejó de responder, el informe se conserva
        if any(m in _read(path) for m in _MARKS):
            self._report(path)
        _remove(path)
        self._lock.unlock()
        log.removeHandler(self._handler)
        self._handler.close()

    # ----- sesiones anteriores ------------------------------------------
    def _collect(self) -> None:
        """Arma el informe de las sesiones que no terminaron bien."""
        for path in sorted(glob.glob(os.path.join(self.folder,
                                                  "sesion-*.txt"))):
            lock = QLockFile(path[:-4] + ".lock")
            lock.setStaleLockTime(0)
            if not lock.tryLock(0):
                continue                 # otra ventana que sigue abierta
            # sin marca: lo terminó el sistema o el usuario, no se cayó
            if any(m in _read(path) for m in _MARKS):
                self.reports.append(self._report(path))
            _remove(path)
            lock.unlock()
        for old in sorted(glob.glob(os.path.join(
                self.folder, "cierre-*.txt")))[:-_KEEP_REPORTS]:
            _remove(old)

    def _report(self, session: str) -> str:
        when = time.strftime("%Y%m%d-%H%M%S",
                             time.localtime(os.path.getmtime(session)))
        pid = os.path.basename(session)[len("sesion-"):-4]
        out = os.path.join(self.folder, f"cierre-{when}-{pid}.txt")
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(_read(session))
            fh.write("\n\n===== Lo último del registro =====\n")
            fh.write(_tail(os.path.join(self.folder, LOG_NAME)))
        return out

    # ----- qué se anota --------------------------------------------------
    def watch(self, window) -> None:
        """Anota lo que pasa en la ventana y vigila que responda."""
        window.statusBar().messageChanged.connect(self._on_status)
        self._timer = QTimer(window)
        self._timer.timeout.connect(self._alive)
        self._timer.start(2000)
        self._alive()

    def _alive(self) -> None:
        if self._file is not None:
            faulthandler.dump_traceback_later(HANG_SECONDS, file=self._file)

    def _on_status(self, text: str) -> None:
        # mientras se arrastra, el mismo mensaje llega muchas veces
        if text and text != self._last_msg:
            self._last_msg = text
            log.info("%s", text)

    def _on_exception(self, kind, value, tb) -> None:
        log.error("Error no controlado", exc_info=(kind, value, tb))
        if sys.__stderr__ is not None:
            sys.__excepthook__(kind, value, tb)

    def _on_qt(self, kind, context, text) -> None:
        level = {QtMsgType.QtDebugMsg: logging.DEBUG,
                 QtMsgType.QtInfoMsg: logging.INFO,
                 QtMsgType.QtWarningMsg: logging.WARNING}.get(
                     kind, logging.ERROR)
        log.log(level, "Qt: %s", text)
        if sys.__stderr__ is not None:
            print(text, file=sys.__stderr__)


__all__ = ["CrashLog", "LOG_NAME", "log", "log_dir"]
