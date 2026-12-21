"""Acciones de librerías de la ventana principal.

Cargar, crear, importar y borrar librerías; editar, duplicar y borrar
componentes y categorías; actualizar las instancias del proyecto desde las
librerías y empaquetar sus imágenes. La lógica sin Qt está en
``model/library_sync.py``.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
from ..view import theme
from ..view import installdraw
from ..view import items
from ..view.component_editor import ComponentEditorDialog
from ..model.library import (
    ComponentLibrary,
    discover_libraries,
    ensure_libraries_root,
    import_library_folder,
    package_image_into_project,
    register_libraries,
    resolve_image,
    LibraryTable,
    load_global_table,
    load_project_table,
    project_table_path,
    portable_table_path,
)
from ..model import PROJECT_EXT
from ..model import library_sync


class LibraryActionsMixin:
    """Acciones de librerías de MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    def _load_all_libraries(self) -> None:
        """Reconstruye self.libraries en este orden de PRIORIDAD de apodo:
        estándar embebida → tabla del PROYECTO → tabla GLOBAL → rutas heredadas
        del gestor → autodescubrimiento de ``librerias/``. El primer apodo gana,
        así la tabla del proyecto manda sobre el autodescubrimiento."""
        libs: list[ComponentLibrary] = ComponentLibrary.load_builtins()
        seen_dirs: set[str] = {os.path.abspath(b.directory) for b in libs
                               if b.directory}
        seen_nicks: set[str] = {b.name for b in libs}
        proj_dir = self._project_dir()

        # entradas con apodo EXPLÍCITO: proyecto (prioridad) + global
        entries: list[tuple[str, str]] = []
        if proj_dir:
            entries += load_project_table(proj_dir).resolved(proj_dir)
        entries += load_global_table().resolved(proj_dir)
        # compat: rutas heredadas sin apodo (apodo = nombre de carpeta)
        for p in self.library_paths:
            entries.append(
                (os.path.basename(os.path.abspath(p.rstrip("/\\"))), p))

        for nick, d in entries:
            if not nick or not d or not os.path.isdir(d):
                continue
            ap = os.path.abspath(d)
            if ap in seen_dirs or nick in seen_nicks:
                continue
            try:
                libs.append(ComponentLibrary.load(d, name=nick))
                seen_dirs.add(ap)
                seen_nicks.add(nick)
            except Exception:
                pass

        # autodescubrimiento de la carpeta estándar ``librerias/``
        for lib in discover_libraries():
            ap = os.path.abspath(lib.directory)
            if ap in seen_dirs or lib.name in seen_nicks:
                continue
            libs.append(lib)
            seen_dirs.add(ap)
            seen_nicks.add(lib.name)

        self.libraries = libs
        register_libraries(libs)   # mapa nickname->carpeta para resolver imágenes
        installdraw.set_terminal_lookup(self._terminal_spec)
        items.forget_parts()
        if hasattr(self, "install_widget"):
            self.install_widget.refresh_terminals()
        if hasattr(self, "part_tree"):
            self.part_tree.libraries = self.libraries
            self._refresh_library_views()

    def _refresh_library_views(self) -> None:
        """Árbol de componentes y selector visual, tras cambiar librerías."""
        # las caras de pines salen de la pieza de librería (género, pines):
        # tras editarla se recalculan
        items.forget_parts()
        if getattr(self, "scene", None) is not None:
            self.scene.update()
        self.part_tree.libraries = self.libraries
        self.part_tree.populate()
        panel = getattr(self, "library_panel", None)
        if panel is not None:
            panel.set_libraries(self.libraries)

    def add_library_with_nickname(self):
        """Agrega una librería a la tabla GLOBAL con un apodo explícito (estilo
        KiCad): la carpeta puede llamarse distinto al apodo y vivir donde sea."""
        d = QFileDialog.getExistingDirectory(
            self, QCoreApplication.translate("MainWindow", "Library folder (any location)"))
        if not d:
            return
        default = os.path.basename(d.rstrip("/\\")) or QCoreApplication.translate("MainWindow", "Library")
        nick, ok = QInputDialog.getText(
            self, QCoreApplication.translate("MainWindow", "Library nickname"),
            QCoreApplication.translate("MainWindow", "Nickname used to reference it in projects:"),
            text=default)
        if not ok or not nick.strip():
            return
        nick = nick.strip()
        table = load_global_table()
        table.add(nick, portable_table_path(d))
        table.save()
        self._load_all_libraries()
        self.scene.rebuild()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Library “{0}” added to the global table.").format(nick),
            5000)

    def save_library_table_to_project(self):
        """Escribe la tabla de librerías DENTRO de la carpeta del proyecto, con
        rutas portables (${PROJ}/${LIBS}). Así el proyecto lleva consigo a qué
        apodos resolver, aunque la otra PC tenga las carpetas en otro sitio."""
        proj_dir = self._project_dir()
        if not proj_dir:
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Library table"),
                QCoreApplication.translate("MainWindow", "First save the project as a folder ({0}).\n\nThe "
                        "per-project table is stored next to the {0} "
                        "file.").format(PROJECT_EXT))
            return
        table = LibraryTable(source_path=project_table_path(proj_dir))
        builtin_names = ComponentLibrary.builtin_names()
        for lib in self.libraries:
            if lib.name in builtin_names or not lib.directory:
                continue   # la estándar va embebida; no se tabula
            table.add(lib.name,
                      portable_table_path(lib.directory, project_dir=proj_dir))
        table.save()
        QMessageBox.information(
            self, QCoreApplication.translate("MainWindow", "Library table"),
            QCoreApplication.translate("MainWindow", "Table saved in the project ({0} library/ies):\n{1}\n\n"
                    "When opening the project on another PC, libraries will "
                    "be resolved by nickname using this table.")
            .format(len(table.entries), table.source_path))

    def load_library(self):
        d = QFileDialog.getExistingDirectory(
            self, QCoreApplication.translate("MainWindow", "External library folder"))
        if d:
            self.libraries.append(ComponentLibrary.load(d))
            register_libraries(self.libraries)   # registra nickname->carpeta
            self._refresh_library_views()
            self.scene.rebuild()                  # ya resuelve imágenes nuevas
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Library loaded: {0}").format(d), 4000)

    def new_library(self):
        name, ok = QInputDialog.getText(self, QCoreApplication.translate("MainWindow", "New library"),
                                        QCoreApplication.translate("MainWindow", "Library name:"))
        if not ok or not name.strip():
            return
        std = ensure_libraries_root()
        # elegir DÓNDE crearla (por defecto, la carpeta estándar; puede ser
        # cualquier carpeta, p.ej. una que hayas agregado en el gestor).
        parent = QFileDialog.getExistingDirectory(
            self, QCoreApplication.translate("MainWindow", "Folder where the library will be created "
                          "(default: the standard one)"), std)
        if not parent:
            return
        from ..model.library import slug
        path = os.path.join(parent, slug(name.strip()))
        os.makedirs(path, exist_ok=True)
        # si se crea FUERA de la carpeta estándar, registrar su ruta para que
        # persista entre sesiones, se cargue al arrancar y aparezca en
        # "Guardar en" del editor de componentes.
        if os.path.abspath(parent) != os.path.abspath(std):
            if path not in self.library_paths:
                self.library_paths.append(path)
                theme.save_library_paths(self.library_paths)
        self._load_all_libraries()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Library created: {0}").format(path), 6000)

    def import_library(self):
        d = QFileDialog.getExistingDirectory(
            self, QCoreApplication.translate("MainWindow", "Library folder to import (it will be copied into "
                          "librerias/)"))
        if not d:
            return
        try:
            lib = import_library_folder(d)
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not import:\n{0}").format(exc))
            return
        self.libraries.append(lib)
        register_libraries(self.libraries)   # registra nickname->carpeta
        self._refresh_library_views()
        self.scene.rebuild()                  # resuelve ya las imágenes del proyecto
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Library imported: {0} ({1} components)")
            .format(lib.name, len(lib)), 5000)

    def reveal_libraries_root(self):
        QMessageBox.information(
            self, QCoreApplication.translate("MainWindow", "Libraries folder"),
            QCoreApplication.translate("MainWindow", "Shareable libraries live in:\n\n{0}\n\nEach subfolder is "
                    "one library. Copy someone else's folder there (or use "
                    "“Import library”) and restart to see it.")
            .format(ensure_libraries_root()))

    def open_component_editor(self):
        dlg = ComponentEditorDialog(self.libraries, self)
        if dlg.exec() and dlg.saved_library is not None:
            self._refresh_library_views()
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Component saved to its JSON file."), 4000)

    def open_enclosure_editor(self, lib=None, component=None,
                              edit_library=None) -> None:
        """Gabinete nuevo (o editado): medidas, dibujo SVG y salidas."""
        from ..view.enclosure_editor import EnclosureEditorDialog
        dlg = EnclosureEditorDialog(self.libraries, self, component=component,
                                    edit_library=edit_library)
        if lib is not None and edit_library is None:
            i = dlg.lib_combo.findData(lib)
            if i >= 0:
                dlg.lib_combo.setCurrentIndex(i)
        if dlg.exec() and dlg.saved_library is not None:
            register_libraries(self.libraries)
            self._refresh_library_views()
            self.system_widget.refresh()
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Enclosure saved in “{0}”.").format(
                    dlg.saved_library.name), 5000)

    def open_device_editor(self, lib=None, component=None,
                           edit_library=None) -> None:
        """Equipo de campo nuevo (o editado): imagen a escala y sus
        conectores."""
        from ..view.device_editor import DeviceEditorDialog
        builtin = ComponentLibrary.builtin_names()
        if edit_library is None and all(x.name in builtin
                                        for x in self.libraries):
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Field device"),
                QCoreApplication.translate("MainWindow", "First create a library of yours to save it in."))
            self.new_library()
            if all(x.name in builtin for x in self.libraries):
                return
        dlg = DeviceEditorDialog(
            self.libraries, self, component=component,
            edit_library=edit_library,
            pick_connector=lambda cur, title: self.system_widget
            .ask_connector(cur, title))
        if lib is not None and edit_library is None:
            i = dlg.lib_combo.findData(lib)
            if i >= 0:
                dlg.lib_combo.setCurrentIndex(i)
        if dlg.exec() and dlg.saved_library is not None:
            register_libraries(self.libraries)
            self._refresh_library_views()
            n = self._update_field_devices()
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Field device saved in “{0}” · {1} updated in the "
                        "project.").format(dlg.saved_library.name, n), 6000)

    def _update_field_devices(self) -> int:
        """Los equipos del esquema, al día con la librería, y los dos modos
        que los dibujan."""
        from ..model.system import update_devices
        n = update_devices(self.project.system, self.system_widget.find_mates)
        self.system_widget.refresh()
        self.install_widget.sync_crimped()
        self.install_widget.scene.update()
        if n:
            self._mark_dirty()
        return n

    # ----- edicion de componentes de libreria ------------------------
    def edit_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        if comp.kind == "enclosure":
            self.open_enclosure_editor(component=comp, edit_library=lib)
            return
        if comp.kind == "fielddevice":
            self.open_device_editor(component=comp, edit_library=lib)
            return
        if comp.kind == "backshell":
            self._open_backshell(comp, lib)
            return
        old_pn = comp.part_number
        dlg = ComponentEditorDialog(self.libraries, self,
                                    component=comp, edit_library=lib)
        if dlg.exec() and dlg.saved_library is not None:
            # propaga los cambios a las instancias ya colocadas (sin re-arrastrar)
            n = self._propagate_part_to_instances(dlg.saved_component, old_pn)
            self._refresh_library_views()
            self.scene.rebuild()
            self.refresh_reports()
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Component updated in “{0}” · {1} instance(s) "
                        "synchronized.").format(lib.name, n), 5000)

    # la lógica vive en model/library_sync; estos envoltorios le pasan las
    # librerías cargadas y el ensamblaje activo
    def _apply_part_to_instance(self, inst, part) -> None:
        library_sync.apply_part(inst, part)

    def _hydrate_assemblies(self, assemblies) -> set[str]:
        return library_sync.hydrate_assemblies(assemblies, self.libraries)

    def _propagate_part_to_instances(self, part, old_pn: str) -> int:
        return library_sync.propagate_part(self.harness, part, old_pn)

    def _find_part_for(self, kind: str, library: str, part_number: str):
        return library_sync.find_part_for(self.libraries, kind, library,
                                          part_number)

    def update_from_libraries(self) -> None:
        """Re-sincroniza TODAS las instancias del proyecto con las librerias
        cargadas, emparejando por (nickname, part number). Util tras copiar el
        proyecto a otra PC: migra imagenes a relativas y refresca catalogo."""
        updated, missing = library_sync.update_assemblies(
            self.project.assemblies, self.libraries)
        # equipos de las planchas (modo Instalación): huella y bornes
        self._sync_install_project()
        updated += self.install_widget.sync_all_from_libraries()
        updated += self._update_field_devices()
        self.scene.rebuild()
        self.refresh_reports()
        msg = QCoreApplication.translate("MainWindow", "{0} instance(s) synchronized with the "
                      "libraries.").format(updated)
        if missing:
            faltan = ", ".join(sorted(missing)[:8])
            extra = "…" if len(missing) > 8 else ""
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Update from libraries"),
                QCoreApplication.translate("MainWindow", "{0}\n\nNot found in any loaded library ({1} part "
                        "number/s):\n{2}{3}\n\nImport the corresponding "
                        "library and try again.")
                .format(msg, len(missing), faltan, extra))
        else:
            self.statusBar().showMessage(msg, 6000)

    def package_project_images(self) -> None:
        """OPCIONAL: copia las imágenes usadas dentro de ``<proyecto>/cache`` para
        que el proyecto abra en otra PC aunque no tenga las librerías. No se hace
        al guardar; es una acción explícita ("archivar/empaquetar")."""
        if (not self.current_path or
                os.path.splitext(self.current_path)[1].lower() != PROJECT_EXT):
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Package images"),
                QCoreApplication.translate("MainWindow", "First save the project as a folder ({0}).\n\n"
                        "Packaging copies the images in use into the project "
                        "folder so it opens on another PC without the "
                        "libraries.").format(PROJECT_EXT))
            return
        project_dir = os.path.dirname(self.current_path)
        seen: set[tuple[str, str]] = set()
        copied = 0
        missing: set[str] = set()
        for h in self.project.assemblies:
            insts = list(h.connectors) + list(h.cables)
            for inst in insts:
                lib = getattr(inst, "library", "")
                img = getattr(inst, "image", "")
                if not img or os.path.isabs(img):
                    continue
                key = (lib, img)
                if key in seen:
                    continue
                seen.add(key)
                if package_image_into_project(lib, img, project_dir):
                    copied += 1
                else:
                    missing.add(f"{lib}:{img}" if lib else img)
        extra = ""
        if missing:
            faltan = ", ".join(sorted(missing)[:6])
            mas = "…" if len(missing) > 6 else ""
            extra = QCoreApplication.translate("MainWindow", "\n\n{0} image(s) could not be resolved (import "
                            "those libraries and retry):\n{1}{2}").format(
                len(missing), faltan, mas)
        QMessageBox.information(
            self, QCoreApplication.translate("MainWindow", "Package images"),
            QCoreApplication.translate("MainWindow", "Packaged into “{0}/cache”: {1} image(s).").format(
                os.path.basename(project_dir), copied)
            + (extra if extra else
               QCoreApplication.translate("MainWindow", "\n\nThe project now opens with its images even if "
                       "the other PC does not have the libraries.")))

    def duplicate_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        import copy
        clone = copy.deepcopy(comp)
        clone.image = comp.image_abs()   # absoluta: se re-importará al guardar
        fp = getattr(clone, "footprint", None)
        if fp and fp.get("image") and comp.source_path:
            # la imagen de la huella también se copia a la librería destino
            fp["image"] = resolve_image(fp["image"],
                                        os.path.dirname(comp.source_path))
        clone.source_path = ""
        clone.part_number = comp.part_number + QCoreApplication.translate("MainWindow", "-copy")
        if comp.kind == "enclosure":
            self.open_enclosure_editor(lib=lib, component=clone)
            return
        if comp.kind == "fielddevice":
            self.open_device_editor(lib=lib, component=clone)
            return
        if comp.kind == "backshell":
            self._open_backshell(clone, lib, new=True)
            return
        dlg = ComponentEditorDialog(self.libraries, self, component=clone)
        if dlg.exec() and dlg.saved_library is not None:
            self._refresh_library_views()
            self.statusBar().showMessage(QCoreApplication.translate("MainWindow", "Component duplicated."), 4000)

    def delete_library_component(self, lib, comp):
        if lib is None or comp is None:
            return
        if QMessageBox.question(
                self, QCoreApplication.translate("MainWindow", "Delete component"),
                QCoreApplication.translate("MainWindow", "Delete “{0}” from the “{1}” library?\nIts JSON file "
                        "will be deleted (already placed instances are "
                        "kept).").format(comp.part_number, lib.name)
                ) != QMessageBox.Yes:
            return
        lib.remove_component(comp)
        self._refresh_library_views()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Component removed from the library."), 4000)

    # ----- subgrupos (categorías) ------------------------------------
    def _lib_comps(self, lib, kind):
        return {"connector": lib.connectors, "cable": lib.cables,
                "terminal": lib.terminals, "enclosure": lib.enclosures,
                "fielddevice": lib.devices,
                "backshell": lib.backshells}[kind]

    def _category_members(self, lib, kind, path):
        """Componentes en la categoría exacta o en cualquier subcategoría."""
        return [c for c in self._lib_comps(lib, kind)
                if c.category == path or c.category.startswith(path + "/")]

    def delete_library_category(self, lib, kind, path):
        if lib is None:
            return
        comps = self._category_members(lib, kind, path)
        if not comps:
            return
        if QMessageBox.question(
                self, QCoreApplication.translate("MainWindow", "Delete subgroup"),
                QCoreApplication.translate("MainWindow", "Delete the “{0}” subgroup and its {1} component(s) "
                        "from “{2}”?\nTheir JSON files will be deleted "
                        "(already placed instances are kept).")
                .format(path, len(comps), lib.name)) != QMessageBox.Yes:
            return
        for c in list(comps):
            lib.remove_component(c)
        self._refresh_library_views()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Subgroup “{0}” deleted ({1} components).")
            .format(path, len(comps)), 4000)

    def rename_library_category(self, lib, kind, path):
        if lib is None:
            return
        comps = self._category_members(lib, kind, path)
        if not comps:
            return
        segs = path.split("/")
        new_leaf, ok = QInputDialog.getText(
            self, QCoreApplication.translate("MainWindow", "Rename subgroup"), QCoreApplication.translate("MainWindow", "New subgroup name:"),
            text=segs[-1])
        if not ok:
            return
        new_leaf = new_leaf.strip().replace("/", "-")
        if not new_leaf:
            return
        new_path = "/".join(segs[:-1] + [new_leaf])
        if new_path == path:
            return
        for c in comps:
            c.category = new_path + c.category[len(path):]
            lib.save_component(c)
        self._refresh_library_views()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Subgroup renamed to “{0}”.").format(new_path), 4000)

    def delete_library(self, lib):
        if lib is None:
            return
        from ..model.library import LIBRARIES_ROOT
        root = os.path.abspath(LIBRARIES_ROOT)
        d = os.path.abspath(lib.directory)
        # solo librerías de usuario (dentro de librerias/); la estándar se protege
        if not d.startswith(root + os.sep):
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Not editable"),
                QCoreApplication.translate("MainWindow", "The standard library cannot be deleted.\nOnly user "
                        "libraries (inside the “librerias/” folder)."))
            return
        if QMessageBox.question(
                self, QCoreApplication.translate("MainWindow", "Delete library"),
                QCoreApplication.translate("MainWindow", "Delete the “{0}” library and its WHOLE folder?\n\n"
                        "{1}\n\nThis action cannot be undone.")
                .format(lib.name, d)) != QMessageBox.Yes:
            return
        import shutil
        try:
            shutil.rmtree(d)
        except OSError as exc:
            QMessageBox.warning(self, QCoreApplication.translate("MainWindow", "Error"),
                                QCoreApplication.translate("MainWindow", "Could not delete:\n{0}").format(exc))
            return
        if lib in self.libraries:
            self.libraries.remove(lib)
        self._refresh_library_views()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Library “{0}” deleted.").format(lib.name), 4000)

    def _open_backshell(self, comp, lib, new: bool = False) -> None:
        """Editar un backshell de la librería o agregar uno."""
        from ..view.backshell_editor import BackshellDialog
        dlg = BackshellDialog(self.libraries, self, comp, lib, new)
        if dlg.exec():
            self._refresh_library_views()
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Component saved to its JSON file."), 4000)

    def _new_library_part(self, kind: str, lib) -> None:
        if kind == "enclosure":
            self.open_enclosure_editor(lib)
            return
        if kind == "fielddevice":
            self.open_device_editor(lib)
            return
        if kind == "backshell":
            self._open_backshell(None, lib, new=True)
            return
        dlg = ComponentEditorDialog(self.libraries, self)
        i = dlg.type_combo.findData(
            "connector" if kind in ("panel", "panel_conn", "surface_conn")
            else kind)
        if i >= 0:
            dlg.type_combo.setCurrentIndex(i)
        if kind == "panel_conn":
            dlg.set_goes_on("wall")
        elif kind == "surface_conn":
            dlg.set_goes_on("surface")
        if lib is not None:
            j = dlg.lib_combo.findData(lib)
            if j >= 0:
                dlg.lib_combo.setCurrentIndex(j)
        if dlg.exec() and dlg.saved_library is not None:
            self._refresh_library_views()
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Component saved to its JSON file."), 4000)
