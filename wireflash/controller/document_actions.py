"""Documento de la ventana principal: nuevo, abrir y guardar.

Proyectos (carpeta o archivo) y ensamblajes sueltos, datos del proyecto,
marca de cambios sin guardar, autoguardado y la copia de recuperación
que se ofrece tras un cierre inesperado.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QFileDialog, QMessageBox
from ..view import theme
from ..model import fields
from ..view.fields_table import save_global_templates
from ..view.project_dialogs import FieldTemplatesDialog, ProjectInfoDialog
from ..model.library import recovery_file_path, set_project_dir
from ..model import ASSEMBLY_EXT, Harness, Project, PROJECT_EXT
from .modes import Mode


class DocumentActionsMixin:
    """Archivo, autoguardado y recuperación de MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    # ----- archivo ----------------------------------------------------
    def new_file(self):
        self.project = Project(QCoreApplication.translate("MainWindow", "Untitled project"))
        self.project.add_assembly(Harness(QCoreApplication.translate("MainWindow", "Assembly 1")))
        self._active = 0
        self.harness = self.project.assemblies[0]
        self.current_path = None
        set_project_dir("")
        self._load_all_libraries()   # descarta la tabla por-proyecto anterior
        self._refresh_assembly_list()
        self._reload_scene()
        self._enter_start_mode()
        self._mark_clean()
        self._clear_recovery()

    def _enter_start_mode(self) -> None:
        """Se empieza por el esquema del sistema. Un proyecto sin sistema
        pero con ensamblajes ya dibujados (de antes) abre en el diagrama."""
        legacy = self.project.system.is_empty() and any(
            a.connectors or a.cables for a in self.project.assemblies)
        self.set_mode(Mode.DIAGRAM if legacy else Mode.SYSTEM)

    def open_file(self):
        flt = (QCoreApplication.translate("MainWindow", "Project") + f" ({'*' + PROJECT_EXT});;"
               + QCoreApplication.translate("MainWindow", "Assembly") + f" ({'*' + ASSEMBLY_EXT});;"
               + QCoreApplication.translate("MainWindow", "Project / Harness JSON (*.json)") + ";;"
               + QCoreApplication.translate("MainWindow", "All (*)"))
        path, _ = QFileDialog.getOpenFileName(
            self, QCoreApplication.translate("MainWindow", "Open project or assembly"), "", flt)
        if not path:
            return
        try:
            ext = os.path.splitext(path)[1].lower()
            if ext == PROJECT_EXT:
                self.project = Project.load_project(path)
            elif ext == ASSEMBLY_EXT:
                # abrir un ensamblaje suelto como proyecto de un solo ensamblaje
                h = Harness.load(path)
                h.filename = os.path.basename(path)
                self.project = Project(h.name or QCoreApplication.translate("MainWindow", "Project"))
                self.project.assemblies = [h]
            else:
                # compatibilidad: JSON antiguo (proyecto o arnés embebido)
                self.project = Project.load(path)
            self._active = 0
            self.harness = self.project.assemblies[0]
            self.current_path = path
            set_project_dir(os.path.dirname(path))
            self._load_all_libraries()   # aplica la tabla por-proyecto si existe
            # los archivos no duplican el catálogo: se rellena de la librería
            missing = self._hydrate_assemblies(self.project.assemblies)
            self._refresh_assembly_list()
            self._reload_scene()
            self._enter_start_mode()
            self._mark_clean()
            self._clear_recovery()
            if missing:
                faltan = ", ".join(sorted(missing)[:6])
                extra = "…" if len(missing) > 6 else ""
                self.statusBar().showMessage(
                    QCoreApplication.translate("MainWindow", "No library for {0} part number(s): {1}{2} — "
                            "import the library and press F5")
                    .format(len(missing), faltan, extra), 9000)
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not open:\n{0}").format(exc))

    def _save_to(self, path: str) -> None:
        """Guarda según la extensión: formato carpeta (PROJECT_EXT) o JSON."""
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            self.project.save_project(path)
        else:
            self.project.save(path)

    def save_file(self):
        if self.current_path:
            self._save_to(self.current_path)
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Saved to {0}").format(self.current_path), 4000)
            self._mark_clean()
            self._clear_recovery()
            self.refresh_reports()
        else:
            self.save_file_as()

    def save_file_as(self):
        if (not self.project.name
                or self.project.name == QCoreApplication.translate("MainWindow", "Untitled project")):
            suggested = QCoreApplication.translate("MainWindow", "Project")
        else:
            suggested = self.project.name
        path, _ = QFileDialog.getSaveFileName(
            self,
            QCoreApplication.translate("MainWindow", "Save project (a folder with its name will be created)"),
            f"{suggested}{PROJECT_EXT}",
            QCoreApplication.translate("MainWindow", "Project") + f" ({'*' + PROJECT_EXT});;"
            + QCoreApplication.translate("MainWindow", "Project JSON (*.json)"))
        if not path:
            return
        # extensión por defecto si el usuario no la escribió
        if not os.path.splitext(path)[1]:
            path += PROJECT_EXT
        # si el proyecto sigue sin nombre propio, toma el del archivo
        if (not self.project.name
                or self.project.name == QCoreApplication.translate("MainWindow", "Untitled project")):
            self.project.name = os.path.splitext(os.path.basename(path))[0]
        # formato carpeta: inicializa una carpeta con el nombre del proyecto
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            base = os.path.splitext(os.path.basename(path))[0]
            folder = os.path.dirname(path)
            if os.path.basename(folder) != base:
                folder = os.path.join(folder, base)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, base + PROJECT_EXT)
        try:
            self._save_to(path)
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not save:\n{0}").format(exc))
            return
        self.current_path = path
        set_project_dir(os.path.dirname(path))
        self._mark_clean()
        self._clear_recovery()
        if os.path.splitext(path)[1].lower() == PROJECT_EXT:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Project saved in folder: {0}")
                .format(os.path.dirname(path)), 6000)
        else:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Saved to {0}").format(path), 4000)
        self.refresh_reports()

    def save_current_assembly(self):
        """Guarda SOLO el ensamblaje activo en su propio archivo."""
        default = f"{self.harness.name}{ASSEMBLY_EXT}"
        path, _ = QFileDialog.getSaveFileName(
            self, QCoreApplication.translate("MainWindow", "Save assembly"), default,
            QCoreApplication.translate("MainWindow", "Assembly") + f" ({'*' + ASSEMBLY_EXT});;JSON (*.json)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ASSEMBLY_EXT
        try:
            self.harness.save(path)
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not save:\n{0}").format(exc))
            return
        self.harness.filename = os.path.basename(path)
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Assembly saved: {0}").format(path), 4000)

    # ----- autoguardado / recuperación ante cuelgues -----------------
    def _mark_dirty(self) -> None:
        self._dirty = True

    def _mark_clean(self) -> None:
        self._dirty = False

    def _configure_autosave(self) -> None:
        """(Re)inicia el temporizador de autoguardado según la configuración."""
        self._autosave_timer.stop()
        if theme.saved_autosave_enabled():
            self._autosave_timer.start(theme.saved_autosave_minutes() * 60_000)

    def _autosave_tick(self) -> None:
        if self._dirty:
            self._write_recovery()

    def _write_recovery(self) -> None:
        """Escribe una copia autocontenida del proyecto para recuperación."""
        import json
        from datetime import datetime
        try:
            data = {
                "kind": "recovery",
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "original_path": self.current_path or "",
                "active": self._active,
                "project": self.project.to_dict(),
            }
            with open(recovery_file_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            self.statusBar().showMessage(QCoreApplication.translate("MainWindow", "Recovery copy saved"), 2000)
        except Exception:
            pass   # el autoguardado nunca debe interrumpir el trabajo

    def _clear_recovery(self) -> None:
        try:
            p = recovery_file_path()
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

    def _maybe_offer_recovery(self) -> None:
        """Al arrancar: si quedó una copia de recuperación (cierre no limpio),
        ofrece restaurarla."""
        import json
        p = recovery_file_path()
        if not os.path.exists(p):
            return
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            self._clear_recovery()
            return
        when = data.get("saved_at", "")
        orig = data.get("original_path", "")
        detail = QCoreApplication.translate("MainWindow", "\nSaved: {0}").format(when) if when else ""
        if orig:
            detail += QCoreApplication.translate("MainWindow", "\nProject: {0}").format(orig)
        ret = QMessageBox.question(
            self, QCoreApplication.translate("MainWindow", "Recover progress"),
            QCoreApplication.translate("MainWindow", "An autosave copy from a previous session that did not "
                    "close correctly was found.") + detail +
            QCoreApplication.translate("MainWindow", "\n\nDo you want to recover that progress?"),
            QMessageBox.Yes | QMessageBox.No)
        if ret != QMessageBox.Yes:
            self._clear_recovery()
            return
        try:
            self.project = Project.from_dict(data.get("project", {}))
            self._active = max(0, min(int(data.get("active", 0)),
                                      len(self.project.assemblies) - 1))
            self.harness = self.project.assemblies[self._active]
            self.current_path = orig or None
            set_project_dir(os.path.dirname(orig) if orig else "")
            self._load_all_libraries()
            self._refresh_assembly_list()
            self._reload_scene()
            self._update_project_label()
            self._dirty = True   # recuperado, pero aún sin guardar en su archivo
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Progress recovered (not saved yet)"), 6000)
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not recover:\n{0}").format(exc))
            self._clear_recovery()

    def edit_project_info(self):
        dlg = ProjectInfoDialog(self.project, self)
        if dlg.exec():
            self._mark_dirty()
            # las notas con ${VARIABLE} cambian de texto (y de tamaño)
            for it in self.scene.items():
                if hasattr(it, "textnote"):
                    it.refresh()
            self._apply_page_to_scene()
            self.refresh_reports()

    def edit_field_templates(self):
        """Campos generales de componentes del proyecto (estilo KiCad):
        aparecen vacíos en TODOS los conectores/cables colocados."""
        dlg = FieldTemplatesDialog(list(self.project.field_templates), self,
                                   global_fields=fields.global_templates())
        if not dlg.exec():
            return
        self.project.field_templates = dlg.result_fields()
        save_global_templates(dlg.result_global())
        # migra los valores (params) y las columnas/etiquetas de los cajetines
        # de los campos renombrados, en TODO el proyecto (sin pisar valores)
        renames = {**dlg.renames, **dlg.global_renames}
        for old, new in renames.items():
            for h in self.project.assemblies:
                fields.rename(list(h.connectors) + list(h.cables), old, new)
                for note in h.notes:
                    note.fields = [new if k == old else k for k in note.fields]
                    if old in note.labels:
                        note.labels[new] = note.labels.pop(old)
        # los globales también en las piezas de tus librerías (las de
        # fábrica no se tocan); otros proyectos lo harán al abrirse con
        # «Actualizar desde librerías»
        if dlg.global_renames:
            from ..model.library import ComponentLibrary
            factory = ComponentLibrary.builtin_names()
            for lib in self.libraries:
                if lib.name in factory or not lib.directory:
                    continue
                for _kind, part in fields.library_parts(lib):
                    # sum y no any: se aplican todos los renombres
                    if sum(fields.rename([part], o, n)
                           for o, n in dlg.global_renames.items()):
                        lib.save_component(part)
        self._mark_dirty()
        self.scene.update()          # los cajetines releen sus columnas
        self.refresh_reports()
        self.show_properties(None)   # fuerza re-selección para ver los campos

    def open_fields_table(self) -> None:
        """Tabla de campos (como la de KiCad): los campos de usuario de todo
        el proyecto o de una librería, editables como una planilla."""
        from ..model.library import ComponentLibrary
        from ..view.fields_table import FieldsTableDialog
        dlg = FieldsTableDialog(self.project, self.libraries,
                                ComponentLibrary.builtin_names(), self)
        dlg.applied.connect(self._fields_applied)
        dlg.exec()
        # los campos de las librerías entran en la búsqueda de los paneles
        self._refresh_library_views()

    def _fields_applied(self) -> None:
        self._mark_dirty()
        self._schedule_snapshot()
        self.scene.update()
        self.refresh_reports()
        self.show_properties(None)
