"""Lo que une los modos: llevar el Sistema a las planchas y ensamblajes, bajar
de una caja a su plancha o de un cable a su ensamblaje, y abrir en el
Diagrama lo elegido en Instalación.

Solo se usa mezclada en MainWindow, cuyo estado usa. Los textos se
traducen en el contexto "MainWindow"."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from ..model import Connector
from .modes import Mode


class ModeLinksMixin:
    def _sync_install_project(self) -> None:
        """El modo Instalación sigue al proyecto abierto (nuevo/abrir/
        recuperar reemplazan el objeto ``Project``)."""
        if self.install_widget.project is not self.project:
            self.install_widget.set_project(self.project)

    def _in_install_mode(self) -> bool:
        return self._mode() is Mode.INSTALL

    def _sync_system_project(self) -> None:
        if self.system_widget.project is not self.project:
            self.system_widget.set_project(self.project)

    # ----- bajar del sistema a cada pieza --------------------------------
    def _sync_from_system(self, verbose: bool = False) -> list:
        """El esquema manda: crea la plancha de cada caja y el ensamblaje
        de cada cable, y actualiza los que cambiaron en el sistema."""
        from ..model.system import sync_project
        if self.project.system.is_empty():
            if verbose:
                self.statusBar().showMessage(
                    QCoreApplication.translate("MainWindow", "The system is empty: add enclosures, devices "
                            "and cables first"), 6000)
            return []
        active = self.harness
        before = active.to_dict()
        touched = sync_project(
            self.project,
            find_connector=lambda lib, pn: self._find_part_for(
                "connector", lib, pn),
            find_cable=lambda lib, pn: self._find_part_for(
                "cable", lib, pn))
        if active not in self.project.assemblies:
            self._active = 0
            self.harness = self.project.assemblies[0]
        else:
            self._active = self.project.assemblies.index(active)
        if touched:
            self._mark_dirty()
            self._refresh_assembly_list()
            if (self.harness is not active
                    or self.harness.to_dict() != before):
                self._reload_scene()
            self._sync_install_project()
            self.install_widget.reload_panels(
                max(0, self.install_widget.panel_combo.currentIndex()))
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Generated / updated from the system: {0}").format(
                    ", ".join(touched[:6]) + ("…" if len(touched) > 6
                                               else "")), 8000)
        elif verbose:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Panels and assemblies are up to date with the "
                        "system"), 6000)
        return touched

    def _pick_connector(self, title: str, current: str, mate_with: str = ""):
        """Elige con el selector visual el conector que se le crimpa al
        cable adentro de la caja. Devuelve el PN, "" para conductores
        sueltos o None si se cancela."""
        from ..model.compat import PLACE_CABLE
        return self.system_widget.ask_connector(
            current, title, mate_with, QCoreApplication.translate("MainWindow", "Loose conductors"),
            PLACE_CABLE)

    def _open_system_panel(self, block) -> None:
        """Caja del sistema → su plancha en el modo Instalación (se genera
        con el tamaño de gabinete del bloque si todavía no existe)."""
        self._sync_from_system()
        panel = next((p for p in self.project.panels
                      if block.panel_id and p.id == block.panel_id), None)
        if panel is None:
            return
        self._sync_install_project()
        self.set_mode(Mode.INSTALL)
        iw = self.install_widget
        iw.reload_panels(self.project.panels.index(panel))
        iw.refresh_sources()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Panel of {0}: pull its cables from 'From the diagram' "
                    "(they enter through their gland)").format(block.ref),
            7000)

    def _open_system_assembly(self, link) -> None:
        """Cable del sistema → su ensamblaje (generado con el cable y los
        conectores de cada extremo)."""
        self._sync_from_system()
        design = self.project.system
        h = next((a for a in self.project.assemblies
                  if link.assembly and a.name == link.assembly), None)
        if h is None:
            return
        idx = self.project.assemblies.index(h)
        if idx != self._active:
            self._active = idx
            self.harness = h
            self._reload_scene()
        self._refresh_assembly_list()
        self.set_mode(Mode.DIAGRAM)
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Assembly of cable {0}: {1}").format(
                link.ref, design.describe(link)), 7000)

    def _edit_part_from_install(self, library: str, pn: str) -> None:
        part = self._find_part_for("connector", library, pn)
        lib = next((lb for lb in self.libraries
                    if part is not None and part in lb.connectors), None)
        if part is None or lib is None:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "{0} is not in the loaded libraries").format(pn), 5000)
            return
        self.edit_library_component(lib, part)
        self.install_widget.sync_all_from_libraries()

    # ----- configuraciones del ensamblaje ------------------------------
    def _diagram_selected_ids(self) -> list:
        ids = []
        for it in self.scene.selectedItems():
            for attr in ("model", "cable", "splice", "wire"):
                o = getattr(it, attr, None)
                oid = getattr(o, "id", None)
                if isinstance(oid, str) and oid not in ids:
                    ids.append(oid)
                    break
        return ids

    def _resolve_connector(self, item, pn: str) -> dict:
        """Campos del conector ``pn`` de la librería para reemplazar a
        ``item`` en una configuración (mismos pines: los hilos siguen)."""
        from ..model.configs import CONNECTOR_PART_KEYS
        if not isinstance(item, Connector):
            raise ValueError(QCoreApplication.translate("MainWindow", "Only connectors can be replaced"))
        part = self._find_part_for("connector", "", pn)
        if part is None:
            raise ValueError(QCoreApplication.translate("MainWindow", "{0} is not in the libraries").format(pn))
        if len(part.pins) != len(item.pins):
            raise ValueError(QCoreApplication.translate("MainWindow", 
                "{0} has {1} pins and {2} has {3}: use a connector with the "
                "same pins").format(pn, len(part.pins), item.ref,
                                    len(item.pins)))
        return {k: getattr(part, k) for k in CONNECTOR_PART_KEYS
                if hasattr(part, k)}

    def _select_in_diagram(self, oid: str) -> None:
        self.scene.clearSelection()
        for it in self.scene.items():
            for attr in ("model", "cable", "splice"):
                o = getattr(it, attr, None)
                if getattr(o, "id", None) == oid and it.isVisible():
                    it.setSelected(True)
                    self.view.ensureVisible(it)
                    return
