"""Comandos sobre el lienzo del modo activo: alinear, voltear, encuadrar,
mover, girar, duplicar, elegir todo, la paleta de comandos y la lista de
atajos.

Solo se usa mezclada en MainWindow, cuyo estado usa. Los textos se
traducen en el contexto "MainWindow"."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QMenu
from ..view import canvaskeys
from .modes import Mode


class CanvasCommandsMixin:
    def align_connected_nodes(self) -> None:
        moved = self.scene.align_connected()
        if moved:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "{0} node(s) aligned by their connected pins")
                .format(moved), 4000)
        else:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Select 2+ nodes joined by wires to align them"), 4000)

    def align_edge_nodes(self, mode: str) -> None:
        n = self.scene.align_edge(mode)
        if not n:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Select at least 2 nodes to align (3 to distribute)"),
                4000)

    def show_canvas_menu(self, global_pos, scene_pos) -> None:
        """Menú contextual del lienzo (clic derecho): operaciones comunes
        sobre la selección + colocar elementos en el punto del clic."""
        sel = self.scene.selectedItems()
        movable = [it for it in sel if hasattr(it, "node_id")]
        menu = QMenu(self)

        a = menu.addAction(QCoreApplication.translate("MainWindow", "Edit…") + "\tE")
        a.triggered.connect(self.edit_selected)
        a.setEnabled(len(sel) == 1)
        menu.addSeparator()

        a = menu.addAction(QCoreApplication.translate("MainWindow", "Copy") + "\tCtrl+C")
        a.triggered.connect(self.copy_selection); a.setEnabled(bool(movable))
        a = menu.addAction(QCoreApplication.translate("MainWindow", "Cut") + "\tCtrl+X")
        a.triggered.connect(self.cut_selection); a.setEnabled(bool(movable))
        a = menu.addAction(QCoreApplication.translate("MainWindow", "Paste") + "\tCtrl+V")
        a.triggered.connect(self.paste_clipboard)
        a.setEnabled(bool(self._clipboard))
        menu.addSeparator()

        a = menu.addAction(QCoreApplication.translate("MainWindow", "Flip horizontal") + "\tX")
        a.triggered.connect(self.flip_selected_h); a.setEnabled(bool(sel))
        a = menu.addAction(QCoreApplication.translate("MainWindow", "Flip vertical") + "\tY")
        a.triggered.connect(self.flip_selected_v); a.setEnabled(bool(sel))
        al = menu.addMenu(QCoreApplication.translate("MainWindow", "Align"))
        self._fill_align_menu(al)
        al.setEnabled(len(movable) >= 2)
        menu.addSeparator()

        col = menu.addMenu(QCoreApplication.translate("MainWindow", "Place here"))
        col.addAction(QCoreApplication.translate("MainWindow", "Free text…")).triggered.connect(
            lambda: self.add_text_note(scene_pos))
        col.addAction(QCoreApplication.translate("MainWindow", "Assembly title block…")).triggered.connect(
            lambda: self.add_assembly_note(scene_pos))
        col.addAction(QCoreApplication.translate("MainWindow", "Splice (wire junction)")).triggered.connect(
            lambda: self.add_splice_node(scene_pos))
        menu.addSeparator()

        a = menu.addAction(QCoreApplication.translate("MainWindow", "Delete") + "\tDel")
        a.triggered.connect(self.scene.delete_selected)
        a.setEnabled(bool(sel))
        menu.exec(global_pos)

    # ----- comandos de los lienzos y paleta -------------------------------
    def _setup_canvas_keys(self) -> None:
        """Teclas de KiCad en los tres lienzos (mover, flechas, zoom…)."""
        show = lambda text: self.statusBar().showMessage(text, 6000)  # noqa
        self._canvas_keys = {}
        for v in (self.view, self.system_widget.view,
                  self.install_widget.view):
            self._canvas_keys[id(v)] = canvaskeys.CanvasKeys(
                v, duplicate=self.duplicate_selection, status=show)

    def _current_view(self):
        mode = self._mode()
        if mode is Mode.SYSTEM:
            return self.system_widget.view
        if mode is Mode.INSTALL:
            return self.install_widget.view
        if mode is Mode.DIAGRAM:
            return self.view
        return None

    def _canvas_call(self, fn, *args):
        v = self._current_view()
        if v is None:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Not available in this mode"), 4000)
            return None
        return fn(v, *args)

    def _keys(self):
        v = self._current_view()
        return self._canvas_keys.get(id(v)) if v is not None else None

    def canvas_move(self) -> None:
        k = self._keys()
        if k is not None:
            k.view.setFocus()
            k.move()

    def canvas_rotate(self) -> None:
        w = self._mode_widget()
        if w is not None and hasattr(w, "rotate_selected"):
            w.rotate_selected()
        elif self._current_view() is self.view:
            self.scene.rotate_selected()

    def canvas_select_all(self) -> None:
        v = self._current_view()
        if v is not None and v.scene() is not None:
            n = canvaskeys.select_all(v.scene())
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "{0} item(s) selected").format(n), 4000)

    def duplicate_selection(self) -> None:
        """Ctrl+D como en KiCad: una copia de lo elegido que sigue al mouse
        hasta el clic."""
        if self._current_view() is None or not self.copy_selection():
            return
        self.paste_clipboard()
        k = self._keys()
        if k is not None:
            k.move()

    def palette_commands(self) -> list:
        from ..view.commandpalette import action_commands, menu_commands
        cmds = menu_commands(self.menuBar())
        w = self._mode_widget()
        if w is not None and hasattr(w, "tool_actions"):
            cmds += action_commands(w.tool_actions(), self._mode().name.title())
        return cmds

    def open_command_palette(self) -> None:
        from ..view.commandpalette import CommandPalette
        CommandPalette(self.palette_commands(), self).exec()

    def open_shortcuts(self) -> None:
        from ..view.commandpalette import ShortcutsDialog
        ShortcutsDialog(self.palette_commands(), canvaskeys.CANVAS_KEYS,
                        self).exec()

    # ----- voltear / encajar (toolbar) -------------------------------
    def flip_selected_h(self) -> None:
        self.scene.flip_selected("h")

    def flip_selected_v(self) -> None:
        self.scene.flip_selected("v")

    def fit_page(self) -> None:
        self.view.request_fit()
