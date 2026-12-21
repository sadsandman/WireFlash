"""Paleta de comandos (buscar y ejecutar cualquier acción por su nombre) y
lista de atajos de teclado."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QDialog, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)


@dataclass
class Command:
    label: str
    path: str = ""                 # dónde está: «Edit ▸ Align»
    shortcut: str = ""
    run: Callable | None = None
    enabled: bool = True


def _clean(text: str) -> str:
    """Sin el & de las teclas de acceso ni los «…» del final."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&") \
        .rstrip("…").strip()


def _shortcut_text(a: QAction) -> str:
    return ", ".join(s.toString(QKeySequence.NativeText)
                     for s in a.shortcuts() if not s.isEmpty())


def menu_commands(menubar) -> list[Command]:
    """Las acciones de todos los menús, con su ruta. Los submenús se buscan
    con findChildren: ``QAction.menu()`` deja el menú en manos de Python y
    Qt lo borra al soltarlo."""
    out: list[Command] = []
    sub_of = {m.menuAction(): m for m in menubar.findChildren(QMenu)}

    def walk(menu, path: str, depth: int = 0) -> None:
        for a in menu.actions():
            if a.isSeparator():
                continue
            sub = sub_of.get(a)
            if sub is not None:
                if depth < 6:
                    walk(sub, f"{path} ▸ {_clean(a.text())}" if path
                         else _clean(a.text()), depth + 1)
                continue
            if not a.text().strip():
                continue
            out.append(Command(_clean(a.text()), path, _shortcut_text(a),
                               a.trigger, a.isEnabled() and a.isVisible()))

    for a in menubar.actions():
        sub = sub_of.get(a)
        if sub is not None:
            walk(sub, _clean(a.text()))
    return out


def action_commands(actions, path: str) -> list[Command]:
    """Acciones sueltas (las de la barra del modo)."""
    out = []
    for a in actions:
        if a is None or a.isSeparator() or not a.text().strip():
            continue
        out.append(Command(_clean(a.text()), path, _shortcut_text(a),
                           a.trigger, a.isEnabled()))
    return out


def matches(cmd: Command, words: list[str]) -> bool:
    hay = f"{cmd.label} {cmd.path} {cmd.shortcut}".lower()
    return all(w in hay for w in words)


class CommandPalette(QDialog):
    """Escribir parte del nombre, elegir con las flechas y Enter."""

    def __init__(self, commands: list[Command], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Command palette"))
        self.resize(620, 440)
        # sin repetidos (la misma acción en dos menús)
        seen = set()
        self.commands = []
        for c in commands:
            key = (c.label, c.shortcut)
            if key not in seen:
                seen.add(key)
                self.commands.append(c)
        v = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr(
            "Type a command: move, rotate, export, DRC…"))
        self.search.setClearButtonEnabled(True)
        v.addWidget(self.search)
        self.list = QListWidget()
        v.addWidget(self.list, 1)
        hint = QLabel(self.tr("↑↓ to choose · Enter to run · Esc to close"))
        hint.setStyleSheet("color:#90a4ae;")
        v.addWidget(hint)
        self.search.textChanged.connect(self._fill)
        self.search.returnPressed.connect(self._run_current)
        self.list.itemActivated.connect(lambda _it: self._run_current())
        self.search.installEventFilter(self)
        self._fill()
        self.search.setFocus()

    def _fill(self, *_) -> None:
        words = self.search.text().lower().split()
        self.list.clear()
        for c in self.commands:
            if not matches(c, words):
                continue
            text = c.label
            if c.shortcut:
                text += f"    [{c.shortcut}]"
            if c.path:
                text += f"    — {c.path}"
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, c)
            if not c.enabled:
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled)
            self.list.addItem(it)
        for r in range(self.list.count()):
            if self.list.item(r).flags() & Qt.ItemIsEnabled:
                self.list.setCurrentRow(r)
                break

    def visible_labels(self) -> list[str]:
        return [self.list.item(r).data(Qt.UserRole).label
                for r in range(self.list.count())]

    def eventFilter(self, obj, ev) -> bool:
        # las flechas en el buscador mueven la lista
        if obj is self.search and ev.type() == ev.Type.KeyPress \
                and ev.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp,
                                 Qt.Key_PageDown):
            self.list.setFocus()
            QCoreApplication.sendEvent(self.list, ev)
            self.search.setFocus()
            return True
        return super().eventFilter(obj, ev)

    def _run_current(self) -> None:
        it = self.list.currentItem()
        if it is None or not it.flags() & Qt.ItemIsEnabled:
            return
        cmd = it.data(Qt.UserRole)
        self.accept()
        if cmd.run is not None:
            cmd.run()


class ShortcutsDialog(QDialog):
    """Todas las teclas: las de los menús y las de los lienzos."""

    def __init__(self, commands: list[Command], canvas_keys, parent=None
                 ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Keyboard shortcuts"))
        self.resize(640, 520)
        v = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Search…"))
        self.search.setClearButtonEnabled(True)
        v.addWidget(self.search)
        rows = [(k, QCoreApplication.translate("CanvasKeys", t),
                 self.tr("Canvas")) for k, t in canvas_keys]
        seen = set()
        for c in commands:
            if c.shortcut and (c.shortcut, c.label) not in seen:
                seen.add((c.shortcut, c.label))
                rows.append((c.shortcut, c.label, c.path))
        self.table = QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels(
            [self.tr("Key"), self.tr("Command"), self.tr("Where")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch)
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.resizeColumnToContents(0)
        v.addWidget(self.table, 1)
        self.search.textChanged.connect(self._filter)

    def _filter(self, text: str) -> None:
        words = text.lower().split()
        for r in range(self.table.rowCount()):
            hay = " ".join(self.table.item(r, c).text()
                           for c in range(3)).lower()
            self.table.setRowHidden(r, not all(w in hay for w in words))


__all__ = ["Command", "CommandPalette", "ShortcutsDialog", "action_commands",
           "matches", "menu_commands"]
