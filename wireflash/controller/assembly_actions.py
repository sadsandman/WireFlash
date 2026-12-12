"""Ensamblajes del proyecto en la ventana principal.

La lista del panel Proyecto, cambiar de ensamblaje y crear, renombrar,
duplicar, quitar, guardar en la librería de ensamblajes o traer uno desde
ella. También las revisiones A/B/C del ensamblaje activo.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QInputDialog, QListWidgetItem, QMenu, QMessageBox
from ..model.library import assembly_path_for, discover_assemblies
from ..model import Harness
from ..model.configs import display_name
from ..model.revisions import current as revision_current
from ..view.revisionsdialog import RevisionsDialog


class AssemblyActionsMixin:
    """Ensamblajes del proyecto en MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    def _update_project_label(self):
        if hasattr(self, "project_label"):
            extra = []
            if self.project.version:
                extra.append(f"v{self.project.version}")
            if self.project.author:
                extra.append(self.project.author)
            suffix = f"  ({' · '.join(extra)})" if extra else ""
            self.project_label.setText(f"{self.project.name}{suffix}")

    def _refresh_assembly_list(self):
        self._switching = True
        self.assembly_list.clear()
        for i, h in enumerate(self.project.assemblies):
            label = f"{h.name}  ({len(h.connectors)}c · {len(h.wires)}h)"
            self.assembly_list.addItem(QListWidgetItem(label))
        self.assembly_list.setCurrentRow(self._active)
        self._switching = False

    def _on_assembly_row(self, row: int):
        if self._switching or row < 0 or row == self._active:
            return
        self._switch_assembly(row)

    def _switch_assembly(self, index: int):
        if index < 0 or index >= len(self.project.assemblies):
            return
        self._active = index
        self.harness = self.project.assemblies[index]
        self._reload_scene()
        if getattr(self, "_drc_marks", None):
            self._push_drc_arrows()

    def _assembly_context_menu(self, pos):
        item = self.assembly_list.itemAt(pos)
        if item is None:
            return
        row = self.assembly_list.row(item)
        menu = QMenu(self)
        a_ren = menu.addAction(QCoreApplication.translate("MainWindow", "Rename assembly…"))
        a_dup = menu.addAction(QCoreApplication.translate("MainWindow", "Duplicate assembly"))
        a_libsave = menu.addAction(QCoreApplication.translate("MainWindow", "Save to assembly library…"))
        menu.addSeparator()
        a_del = menu.addAction(QCoreApplication.translate("MainWindow", "Remove from project"))
        act = menu.exec(self.assembly_list.viewport().mapToGlobal(pos))
        if act == a_ren:
            self.rename_assembly(row)
        elif act == a_dup:
            self.duplicate_assembly(row)
        elif act == a_libsave:
            self.save_assembly_to_library(row)
        elif act == a_del:
            self.remove_assembly(row)

    # ----- gestión de ensamblajes ------------------------------------
    def add_assembly(self):
        name = self.project.unique_name(QCoreApplication.translate("MainWindow", "Assembly"))
        h = self.project.add_assembly(Harness(name))
        self._active = len(self.project.assemblies) - 1
        self.harness = h
        self._refresh_assembly_list()
        self._reload_scene()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Assembly “{0}” added.").format(name), 4000)

    def rename_assembly(self, row: int):
        h = self.project.assemblies[row]
        name, ok = QInputDialog.getText(
            self, QCoreApplication.translate("MainWindow", "Rename assembly"), QCoreApplication.translate("MainWindow", "Name:"), text=h.name)
        if ok and name.strip():
            h.name = name.strip()
            self._refresh_assembly_list()
            self.refresh_reports()

    def duplicate_assembly(self, row: int):
        import copy
        clone = copy.deepcopy(self.project.assemblies[row])
        clone.name = self.project.unique_name(
            QCoreApplication.translate("MainWindow", "{0} copy").format(clone.name))
        self.project.assemblies.insert(row + 1, clone)
        self._active = row + 1
        self.harness = clone
        self._refresh_assembly_list()
        self._reload_scene()

    def remove_assembly(self, row: int):
        if len(self.project.assemblies) <= 1:
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Not allowed"),
                QCoreApplication.translate("MainWindow", "The project must have at least one assembly."))
            return
        h = self.project.assemblies[row]
        if QMessageBox.question(
                self, QCoreApplication.translate("MainWindow", "Remove assembly"),
                QCoreApplication.translate("MainWindow", "Remove “{0}” from the project?\n(This does not "
                        "delete the copy saved in the assembly library.)")
                .format(h.name)) != QMessageBox.Yes:
            return
        self.project.assemblies.pop(row)
        self._active = max(0, min(self._active, len(self.project.assemblies) - 1))
        self.harness = self.project.assemblies[self._active]
        self._refresh_assembly_list()
        self._reload_scene()

    def save_assembly_to_library(self, row: int):
        h = self.project.assemblies[row]
        name, ok = QInputDialog.getText(
            self, QCoreApplication.translate("MainWindow", "Save to assembly library"),
            QCoreApplication.translate("MainWindow", "Name of the assembly in the library:"), text=h.name)
        if not ok or not name.strip():
            return
        import copy
        to_save = copy.deepcopy(h)
        to_save.name = name.strip()
        path = assembly_path_for(name.strip())
        if os.path.exists(path) and QMessageBox.question(
                self, QCoreApplication.translate("MainWindow", "Already exists"),
                QCoreApplication.translate("MainWindow", "There is already an assembly “{0}” in the library. "
                        "Replace it?").format(name.strip())) != QMessageBox.Yes:
            return
        to_save.save(path)
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Assembly saved to the library: {0}").format(
                os.path.basename(path)), 5000)

    def add_assembly_from_library(self):
        items = discover_assemblies()
        if not items:
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Empty library"),
                QCoreApplication.translate("MainWindow", "There are no saved assemblies yet.\nSave one with "
                        "right click ▸ “Save to assembly library”."))
            return
        names = [n for n, _ in items]
        name, ok = QInputDialog.getItem(
            self, QCoreApplication.translate("MainWindow", "Add assembly from library"),
            QCoreApplication.translate("MainWindow", "Assembly:"), names, 0, False)
        if not ok or not name:
            return
        path = dict(items)[name]
        try:
            h = Harness.load(path)            # copia independiente en el proyecto
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not load:\n{0}").format(exc))
            return
        h.name = self.project.unique_name(h.name or name)
        self._hydrate_assemblies([h])    # el archivo viene sin catálogo
        self.project.add_assembly(h)
        self._active = len(self.project.assemblies) - 1
        self.harness = h
        self._refresh_assembly_list()
        self._reload_scene()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Assembly “{0}” inserted.").format(h.name), 4000)

    def edit_revisions(self) -> None:
        """Revisiones A/B/C del ensamblaje activo (salen en el cajetín)."""
        dlg = RevisionsDialog(self.harness, display_name(self.harness),
                              self.project.author, self)
        if not dlg.exec():
            return
        self._apply_page_to_scene()
        self.scene.update()
        self._commit_snapshot()
        self._mark_dirty()
        rev = revision_current(self.harness)
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Current revision: {0}").format(rev) if rev
            else QCoreApplication.translate("MainWindow", "No revisions"), 4000)
