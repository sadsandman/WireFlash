"""Árbol de piezas de las librerías (librería → grupo → pieza), con
búsqueda y arrastre al lienzo."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QCoreApplication, QMimeData, Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QMenu, QTreeWidget, QTreeWidgetItem
from ..model import fields
from ..model.library import ComponentLibrary
from .conntype import type_label


_LIB_ROLE = Qt.UserRole + 1
_COMP_ROLE = Qt.UserRole + 2
_SEARCH_ROLE = Qt.UserRole + 3
_CAT_ROLE = Qt.UserRole + 4      # ruta de subgrupo (categoría) en un nodo de grupo
_KIND_ROLE = Qt.UserRole + 5     # "connector" | "cable" | "terminal"
_LIBNODE_ROLE = Qt.UserRole + 6  # True si el nodo es la raíz de una librería


class PartTree(QTreeWidget):
    """Arbol de librerias con conectores y cables; arrastrables al lienzo.

    Soporta subcategorias: el campo ``category`` se divide por "/" para
    construir nodos anidados (estilo KiCad). Clic derecho sobre un componente
    para editarlo, duplicarlo o eliminarlo de su libreria.
    """

    def __init__(self, libraries: list[ComponentLibrary]) -> None:
        super().__init__()
        self.libraries = libraries
        self._filter = ""
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.populate()

    def populate(self) -> None:
        self.clear()
        for lib in self.libraries:
            ln = QTreeWidgetItem([f"📚 {lib.name}  ({len(lib)})"])
            ln.setData(0, _LIB_ROLE, lib)
            ln.setData(0, _LIBNODE_ROLE, True)
            self.addTopLevelItem(ln)
            if lib.connectors:
                # aéreos (de cable) y de panel (pared de la caja), aparte
                from ..model.compat import (MOUNT_CABLE, MOUNT_PANEL,
                                            MOUNT_SURFACE, mount_class)
                for label, mount in (
                        (self.tr("Cable connectors (aerial)"), MOUNT_CABLE),
                        (self.tr("Panel connectors"), MOUNT_PANEL),
                        (self.tr("Surface-mounted connectors (fixed)"),
                         MOUNT_SURFACE)):
                    comps = [c for c in lib.connectors
                             if mount_class(c) == mount]
                    if not comps:
                        continue
                    cg = QTreeWidgetItem([f"{label}  ({len(comps)})"])
                    ln.addChild(cg)
                    self._fill_group(cg, lib, comps, "connector")
                    cg.setExpanded(True)
            if lib.enclosures:
                eg = QTreeWidgetItem([self.tr("Enclosures")])
                ln.addChild(eg)
                self._fill_group(eg, lib, lib.enclosures, "enclosure")
                eg.setExpanded(True)
            if lib.devices:
                dg = QTreeWidgetItem([self.tr("Field devices")])
                ln.addChild(dg)
                self._fill_group(dg, lib, lib.devices, "fielddevice")
                dg.setExpanded(True)
            if lib.cables:
                kg = QTreeWidgetItem([self.tr("Cables")])
                ln.addChild(kg)
                self._fill_group(kg, lib, lib.cables, "cable")
                kg.setExpanded(True)
            # Los terminales NO se listan como nodos sueltos: no se arrastran al
            # lienzo, solo se asocian a un conector desde su editor de librería.
            ln.setExpanded(True)
        self.apply_filter(self._filter)

    # ----- busqueda ---------------------------------------------------
    def apply_filter(self, text: str) -> None:
        """Filtra el árbol por tipo / número de parte / fabricante."""
        self._filter = text or ""
        needle = self._filter.strip().lower()
        for i in range(self.topLevelItemCount()):
            self._filter_node(self.topLevelItem(i), needle)

    def _filter_node(self, item, needle: str) -> bool:
        """Devuelve True si el nodo (o algún descendiente) es visible."""
        search = item.data(0, _SEARCH_ROLE)
        if search is not None:                       # es una hoja (componente)
            # palabras sueltas o condiciones sobre campos (Precio<10…)
            visible = (not needle) or fields.matches(
                item.data(0, _COMP_ROLE), needle, search)
            item.setHidden(not visible)
            return visible
        any_visible = False
        for i in range(item.childCount()):
            if self._filter_node(item.child(i), needle):
                any_visible = True
        item.setHidden(not any_visible)
        if needle and any_visible:
            item.setExpanded(True)
        return any_visible

    def _fill_group(self, group, lib, comps, kind):
        cache: dict[tuple, QTreeWidgetItem] = {}
        for comp in sorted(comps, key=lambda x: (x.category, x.part_number)):
            parent = self._category_node(group, comp.category, cache, lib, kind)
            self._leaf(parent, lib, comp, kind)

    def _category_node(self, group, category, cache, lib, kind):
        """Crea/recupera el nodo anidado para una ruta de categoria."""
        parent = group
        path = ()
        for seg in [s.strip() for s in (category or "").split("/") if s.strip()]:
            path = path + (seg,)
            node = cache.get(path)
            if node is None:
                node = QTreeWidgetItem([f"▸ {seg}"])
                parent.addChild(node)
                node.setExpanded(True)
                node.setData(0, _LIB_ROLE, lib)
                node.setData(0, _KIND_ROLE, kind)
                node.setData(0, _CAT_ROLE, "/".join(path))
                cache[path] = node
            parent = node
        return parent

    def _leaf(self, parent, lib, comp, kind):
        if kind == "cable":
            # los cables se listan por TIPO (4H 22AWG…) y su número de parte
            label = f"{comp.type_label()} · {comp.part_number}  ({comp.conductor_count}h)"
            tip = ((f"PN: {comp.part_number}")
                   + f"\n{comp.manufacturer}\n{comp.description}")
            search = f"{comp.type_label()} {comp.part_number}"
        elif kind in ("enclosure", "fielddevice"):
            label = QCoreApplication.translate("presets", comp.label())
            dims = (f"{comp.width:g}×{comp.height:g} mm"
                    if comp.width and comp.height else "")
            tip = "\n".join(x for x in (comp.part_number, dims,
                                         comp.manufacturer) if x)
            search = f"{comp.part_number} {label}"
        elif kind == "terminal":
            orient = "⟷" if comp.orientation == "h" else "↕"
            label = f"{orient} {comp.part_number}"
            tip = f"{comp.manufacturer}\n{comp.description}"
            search = f"{comp.part_number} terminal"
        else:
            kind_txt = type_label(comp)
            label = f"{kind_txt} · {comp.part_number}"
            tip = f"{comp.manufacturer}\n{comp.description}"
            search = f"{comp.part_number} {kind_txt}"
        leaf = QTreeWidgetItem([label])
        leaf.setToolTip(0, tip)
        leaf.setData(0, Qt.UserRole, f"{kind}|{comp.part_number}")
        leaf.setData(0, _LIB_ROLE, lib)
        leaf.setData(0, _COMP_ROLE, comp)
        own = " ".join(f"{k} {v}" for k, v in
                       (getattr(comp, "params", None) or {}).items())
        leaf.setData(0, _SEARCH_ROLE,
                     f"{search} {comp.manufacturer} {own}".lower())
        parent.addChild(leaf)

    def _selected_component(self):
        item = self.currentItem()
        if item is None:
            return None, None
        return item.data(0, _LIB_ROLE), item.data(0, _COMP_ROLE)

    def _context_menu(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return
        self.setCurrentItem(item)
        lib, comp = item.data(0, _LIB_ROLE), item.data(0, _COMP_ROLE)
        win = self.window()
        cat = item.data(0, _CAT_ROLE)
        if comp is None:
            if cat:                       # nodo de subgrupo (categoría)
                self._category_menu(pos, win, lib, item.data(0, _KIND_ROLE), cat)
            elif item.data(0, _LIBNODE_ROLE):     # raíz de una librería
                self._library_menu(pos, win, lib)
            return
        menu = QMenu(self)
        a_edit = menu.addAction(self.tr("Edit component…"))
        a_dup = menu.addAction(self.tr("Duplicate…"))
        menu.addSeparator()
        a_del = menu.addAction(self.tr("Remove from library…"))
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_edit:
            win.edit_library_component(lib, comp)
        elif act == a_dup:
            win.duplicate_library_component(lib, comp)
        elif act == a_del:
            win.delete_library_component(lib, comp)

    def _category_menu(self, pos, win, lib, kind, cat):
        menu = QMenu(self)
        a_ren = menu.addAction(self.tr("Rename subgroup…"))
        a_del = menu.addAction(self.tr("Delete subgroup…"))
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_ren:
            win.rename_library_category(lib, kind, cat)
        elif act == a_del:
            win.delete_library_category(lib, kind, cat)

    def _library_menu(self, pos, win, lib):
        menu = QMenu(self)
        a_new = menu.addAction(self.tr("New component here…"))
        a_enc = menu.addAction(self.tr("New enclosure here…"))
        a_dev = menu.addAction(self.tr("New field device here…"))
        a_if = menu.addAction(self.tr("Interface table…"))
        menu.addSeparator()
        a_del = menu.addAction(self.tr("Delete library…"))
        act = menu.exec(self.viewport().mapToGlobal(pos))
        if act == a_new:
            win.open_component_editor()
        elif act == a_enc:
            win.open_enclosure_editor(lib)
        elif act == a_dev:
            win.open_device_editor(lib)
        elif act == a_if:
            from ..view.interface_rules import InterfaceRulesDialog
            InterfaceRulesDialog(win.libraries, lib, win).exec()
        elif act == a_del:
            win.delete_library(lib)

    def startDrag(self, actions):
        item = self.currentItem()
        spec = item.data(0, Qt.UserRole) if item else None
        if not spec:
            return
        mime = QMimeData()
        mime.setData("application/x-rh-part", QByteArray(spec.encode()))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)
