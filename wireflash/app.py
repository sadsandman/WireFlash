"""Arranque de la aplicacion Qt."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .controller.mainwindow import MainWindow
from .crashlog import CrashLog, log
from .i18n import install_translators
from .view.theme import THEMES, saved_theme


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("WireFlash")
    app.setOrganizationName("WireFlash")
    crash = CrashLog()
    try:
        crash.start()
    except OSError as e:          # sin carpeta de registros también se trabaja
        print(f"Registro desactivado: {e}", file=sys.__stderr__)
        crash = None
    install_translators(app)
    app.setStyleSheet(THEMES[saved_theme()]["qss"])
    win = MainWindow()
    win.show()
    if crash is not None:
        crash.watch(win)
        if crash.reports:
            log.info("La sesión anterior se cerró sola: %s",
                     crash.reports[-1])
            win.notify_crash()
    ret = app.exec()
    if crash is not None:
        crash.stop()
    return ret


if __name__ == "__main__":
    sys.exit(main())
