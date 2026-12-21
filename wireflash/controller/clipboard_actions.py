"""Borrar, copiar, cortar y pegar en el modo activo (Diagrama aquí; Sistema e
Instalación lo resuelven en su widget).

Solo se usa mezclada en MainWindow, cuyo estado usa. Los textos se
traducen en el contexto "MainWindow"."""

from __future__ import annotations

import uuid
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QCursor
from ..view.items import CableItem, ConnectorItem, SpliceItem
from ..model import Cable, Connector, Endpoint, Splice, Wire


class ClipboardActionsMixin:
    def delete_selection(self) -> None:
        if self._in_system_mode():
            self.system_widget.delete_selected()
            return
        if self._in_install_mode():
            iw = self.install_widget
            # Supr sobre la lista de pasos borra el paso, no el lienzo
            if iw.step_list.hasFocus():
                iw.remove_step()
            elif not iw.step_note.hasFocus():
                iw.delete_selected()
        else:
            self.scene.delete_selected()

    # ----- copiar / cortar / pegar (nodos) ---------------------------
    def copy_selection(self) -> bool:
        w = self._mode_widget()
        if w is not None:
            return bool(w.copy_selection())
        nodes: list[tuple] = []
        node_ids: set[str] = set()
        for it in self.scene.selectedItems():
            if isinstance(it, ConnectorItem):
                nodes.append(("conn", it.connector.to_dict()))
                node_ids.add(it.connector.id)
            elif isinstance(it, CableItem):
                nodes.append(("cable", it.cable.to_dict()))
                node_ids.add(it.cable.id)
            elif isinstance(it, SpliceItem):
                nodes.append(("splice", it.splice.to_dict()))
                node_ids.add(it.splice.id)
        if not nodes:
            return False
        # incluye los hilos cuyos dos extremos estén dentro de la selección
        wires = [w.to_dict() for w in self.harness.wires
                 if w.a.node in node_ids and w.b.node in node_ids]
        self._clipboard = {"nodes": nodes, "wires": wires}
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Copied: {0} element(s)").format(len(nodes)), 3000)
        return True

    def cut_selection(self) -> None:
        w = self._mode_widget()
        if w is not None:
            w.cut_selection()
            return
        if self.copy_selection():
            self.scene.delete_selected()

    def _paste_target_scene(self):
        """Posición de escena donde pegar: bajo el ratón si está sobre el
        lienzo; si no, el centro de la vista."""
        vp = self.view.viewport()
        local = vp.mapFromGlobal(QCursor.pos())
        if vp.rect().contains(local):
            return self.view.mapToScene(local)
        return self.view.mapToScene(vp.rect().center())

    def paste_clipboard(self) -> None:
        w = self._mode_widget()
        if w is not None:
            w.paste()
            return
        cb = self._clipboard
        if not cb or not cb.get("nodes"):
            return
        # ancla = esquina sup-izq del grupo copiado; se traslada al ratón
        xs = [d.get("x", 0.0) for _, d in cb["nodes"]]
        ys = [d.get("y", 0.0) for _, d in cb["nodes"]]
        target = self._paste_target_scene()
        ox, oy = target.x() - min(xs), target.y() - min(ys)

        def place(obj):
            obj.x = round((obj.x + ox) / 10) * 10
            obj.y = round((obj.y + oy) / 10) * 10

        nid = lambda: uuid.uuid4().hex[:8]
        idmap: dict[str, str] = {}
        pinmap: dict[str, str] = {}
        new_ids: list[str] = []
        for kind, d in cb["nodes"]:
            if kind == "conn":
                c = Connector.from_dict(d)
                idmap[c.id] = c.id = nid()
                c.ref = self.harness.next_ref()
                place(c)
                for p in c.pins:
                    pinmap[p.id] = p.id = nid()
                self.harness.add_connector(c); new_ids.append(c.id)
            elif kind == "cable":
                c = Cable.from_dict(d)
                idmap[c.id] = c.id = nid()
                c.ref = self.harness.next_cable_ref()
                place(c)
                self.harness.add_cable(c); new_ids.append(c.id)
            elif kind == "splice":
                s = Splice.from_dict(d)
                idmap[s.id] = s.id = nid()
                s.ref = self.harness.next_splice_ref()
                place(s)
                self.harness.add_splice(s); new_ids.append(s.id)
        for wd in cb.get("wires", []):
            w = Wire.from_dict(wd)
            w.id = nid()
            w.a = Endpoint(w.a.kind, idmap.get(w.a.node, w.a.node),
                           pinmap.get(w.a.port, w.a.port))
            w.b = Endpoint(w.b.kind, idmap.get(w.b.node, w.b.node),
                           pinmap.get(w.b.port, w.b.port))
            self.harness.add_wire(w)
        self.scene.rebuild()
        for i in new_ids:
            item = self.scene.node_items.get(i)
            if item is not None:
                item.setSelected(True)
        self.refresh_reports()
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Pasted: {0} element(s)").format(len(new_ids)), 3000)
