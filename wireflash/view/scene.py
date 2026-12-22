"""Escena del lienzo: puente entre el modelo Harness y los items graficos."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QGraphicsScene

from .items import (
    GRID, CableItem, ConnectorItem, NoteItem, PortItem, SpliceItem, TextItem,
    WireItem)
from ..model.library import CablePart, Part, TerminalPart
from ..model import Endpoint, Harness, Splice, Wire
from .templates import FrameTemplate, page_size_mm
from .discard import discard, discard_all

# escala del lienzo: 96 ppp -> 1 mm = 3.7795 unidades de escena
PX_PER_MM = 96.0 / 25.4


class HarnessScene(QGraphicsScene):
    grid_step = GRID                # paso de las flechas (rejilla de nodos)
    changed_model = Signal()
    selection_info = Signal(object)
    dirtied = Signal()              # cualquier cambio (incluye mover nodos) -> undo

    def __init__(self, harness: Harness) -> None:
        super().__init__()
        # sin índice espacial: muchas piezas calculan su tamaño en vivo desde
        # el modelo y, si cambia antes de avisar, el índice de Qt se queda
        # con piezas ya destruidas (caída al hacer clic o redibujar). Con
        # los pocos cientos de piezas de una escena no hace falta.
        self.setItemIndexMethod(QGraphicsScene.NoIndex)
        self.harness = harness
        self.bg_color = QColor("#0f1419")
        self.grid_color = QColor("#1b2630")
        self.setBackgroundBrush(self.bg_color)
        # rejilla y marco de hoja (la rejilla queda desactivada: se veía mal)
        self.draw_grid = False
        self.show_frame = False
        self.page_name = "A4"
        self.landscape = False
        self.frame_template: FrameTemplate | None = None  # None -> genérica
        self.frame_fields: dict = {}
        self.node_items: dict[str, object] = {}      # node_id -> Connector/CableItem
        self._wire_items: dict[str, WireItem] = {}
        self._pending: PortItem | None = None
        self.default_gauge = "20"
        self.default_color = "BK"
        self.snap_enabled = True    # los alineados lo apagan momentáneamente
        self.selectionChanged.connect(self._on_selection)
        self._update_scene_rect()
        self.rebuild()

    # ----- area de trabajo --------------------------------------------
    def _update_scene_rect(self) -> None:
        """Ajusta el sceneRect para que siempre contenga la hoja con margen."""
        page = self.page_rect()
        margin = 300.0
        rect = page.adjusted(-margin, -margin, margin, margin)
        # asegurar un area minima de trabajo aunque la hoja sea pequena
        rect = rect.united(QRectF(-300, -300, 3000, 2200))
        self.setSceneRect(rect)

    # ----- voltear (mirror) ------------------------------------------
    def flip_selected(self, axis: str) -> None:
        """Orienta/voltea los nodos seleccionados cambiando su lado de salida.
        'h' (tecla X) = salida horizontal: alterna izquierda<->derecha, y si el
        conector mira arriba/abajo lo pasa a horizontal. 'v' (tecla Y) = salida
        vertical: alterna arriba<->abajo, y si mira izquierda/derecha lo pasa a
        vertical. Asi X e Y siempre hacen algo sea cual sea el lado actual."""
        if axis == "h":
            nxt = {"right": "left", "left": "right",
                   "top": "left", "bottom": "right"}
        else:
            nxt = {"top": "bottom", "bottom": "top",
                   "left": "top", "right": "bottom"}
        changed = False
        for it in self.selectedItems():
            model = getattr(it, "model", None)
            side = getattr(model, "side", None)
            if hasattr(model, "flip_h") and side is None:
                # cable: X cambia los lados L/R, Y invierte el orden
                attr = "flip_h" if axis == "h" else "flip_v"
                setattr(model, attr, not getattr(model, attr))
                it.relayout()
                changed = True
                continue
            if side in nxt:
                model.side = nxt[side]
                if hasattr(it, "relayout"):
                    it.relayout()
                changed = True
        if changed:
            self.changed_model.emit()

    def rotate_selected(self) -> int:
        """Gira 90° (antihorario, como R en KiCad) el lado de salida de los
        nodos elegidos: derecha → arriba → izquierda → abajo."""
        nxt = {"right": "top", "top": "left", "left": "bottom",
               "bottom": "right"}
        n = 0
        for it in self.selectedItems():
            model = getattr(it, "model", None)
            side = getattr(model, "side", None)
            if side in nxt:
                model.side = nxt[side]
                if hasattr(it, "relayout"):
                    it.relayout()
                n += 1
        if n:
            self.changed_model.emit()
        return n

    # ----- alineado ----------------------------------------------------
    def align_connected(self) -> int:
        """Alinea en Y los nodos seleccionados usando sus hilos: el nodo más
        a la izquierda queda fijo y los demás se desplazan para que cada pin
        conectado quede a la altura de su pareja (el cable sale RECTO).
        Recorre las conexiones en anchura, así una cadena conector→cable→
        conector se alinea completa. Devuelve cuántos nodos se movieron."""
        nodes = {it.node_id: it for it in self.selectedItems()
                 if hasattr(it, "node_id") and hasattr(it, "port_for")}
        if len(nodes) < 2:
            return 0
        adj: dict[str, list] = {nid: [] for nid in nodes}
        for w in self.harness.wires:
            if (w.a.node in nodes and w.b.node in nodes
                    and w.a.node != w.b.node):
                adj[w.a.node].append((w.b.node, w.a, w.b))
                adj[w.b.node].append((w.a.node, w.b, w.a))
        start = min(nodes, key=lambda nid: nodes[nid].x())
        visited = {start}
        queue = [start]
        moved = 0
        self.snap_enabled = False   # alineado exacto aunque el ancla esté fuera de rejilla
        try:
            while queue:
                nid = queue.pop(0)
                for other, ep_here, ep_other in adj[nid]:
                    if other in visited:
                        continue
                    visited.add(other)
                    queue.append(other)
                    pa = nodes[nid].port_for(ep_here.port)
                    pb = nodes[other].port_for(ep_other.port)
                    if pa is None or pb is None:
                        continue
                    dy = pa.scene_nub().y() - pb.scene_nub().y()
                    if abs(dy) > 0.01:
                        it = nodes[other]
                        it.setPos(it.pos().x(), it.pos().y() + dy)
                        moved += 1
        finally:
            self.snap_enabled = True
        return moved

    def align_edge(self, mode: str) -> int:
        """Alinea/distribuye los nodos seleccionados por sus cajas:
        ``top|bottom|left|right|vcenter|hcenter`` alinean bordes/centros;
        ``hdist|vdist`` reparten el espacio entre los extremos."""
        items = [it for it in self.selectedItems() if hasattr(it, "node_id")]
        if len(items) < 2:
            return 0
        rects = [(it, it.sceneBoundingRect()) for it in items]
        self.snap_enabled = False
        try:
            return self._align_edge(mode, rects)
        finally:
            self.snap_enabled = True

    def _align_edge(self, mode: str, rects) -> int:
        if mode == "left":
            ref = min(r.left() for _, r in rects)
            for it, r in rects:
                it.moveBy(ref - r.left(), 0)
        elif mode == "right":
            ref = max(r.right() for _, r in rects)
            for it, r in rects:
                it.moveBy(ref - r.right(), 0)
        elif mode == "top":
            ref = min(r.top() for _, r in rects)
            for it, r in rects:
                it.moveBy(0, ref - r.top())
        elif mode == "bottom":
            ref = max(r.bottom() for _, r in rects)
            for it, r in rects:
                it.moveBy(0, ref - r.bottom())
        elif mode == "hcenter":
            ref = sum(r.center().x() for _, r in rects) / len(rects)
            for it, r in rects:
                it.moveBy(ref - r.center().x(), 0)
        elif mode == "vcenter":
            ref = sum(r.center().y() for _, r in rects) / len(rects)
            for it, r in rects:
                it.moveBy(0, ref - r.center().y())
        elif mode in ("hdist", "vdist"):
            if len(rects) < 3:
                return 0
            horiz = mode == "hdist"
            rects.sort(key=lambda p: p[1].center().x() if horiz
                       else p[1].center().y())
            first, last = rects[0][1].center(), rects[-1][1].center()
            span = (last.x() - first.x()) if horiz else (last.y() - first.y())
            step = span / (len(rects) - 1)
            for i, (it, r) in enumerate(rects[1:-1], start=1):
                if horiz:
                    it.moveBy(first.x() + i * step - r.center().x(), 0)
                else:
                    it.moveBy(0, first.y() + i * step - r.center().y())
        return len(rects)

    # ----- construccion ----------------------------------------------
    def rebuild(self) -> None:
        discard_all(self)
        self.node_items.clear()
        self._wire_items.clear()
        self._pending = None
        for c in self.harness.connectors:
            self._add_node_item(ConnectorItem(c))
        for c in self.harness.cables:
            self._add_node_item(CableItem(c))
        for s in self.harness.splices:
            self._add_node_item(SpliceItem(s))
        for n in self.harness.notes:
            self._add_node_item(NoteItem(n))
        for t in self.harness.texts:
            self._add_node_item(TextItem(t))
        for w in self.harness.wires:
            self._add_wire_item(w)
        self._refresh_ports()

    def _add_node_item(self, item):
        self.addItem(item)
        self.node_items[item.node_id] = item
        return item

    def _port_item(self, ep: Endpoint) -> PortItem | None:
        node = self.node_items.get(ep.node)
        return node.port_for(ep.port) if node else None

    def _add_wire_item(self, w: Wire) -> WireItem | None:
        src = self._port_item(w.a)
        dst = self._port_item(w.b)
        if not src or not dst:
            return None
        gauge, color = self.harness.wire_style(w)
        item = WireItem(w, src, dst, gauge, color)
        self.addItem(item)
        self._wire_items[w.id] = item
        return item

    # ----- alta de componentes ---------------------------------------
    def add_component(self, comp, pos: QPointF) -> None:
        x = round(pos.x() / 10) * 10
        y = round(pos.y() / 10) * 10
        if isinstance(comp, Part):
            conn = comp.instantiate(self.harness.next_ref(), x, y)
            self.harness.add_connector(conn)
            self._add_node_item(ConnectorItem(conn))
        elif isinstance(comp, CablePart):
            cab = comp.instantiate(self.harness.next_cable_ref(), 0.0, x, y)
            self.harness.add_cable(cab)
            self._add_node_item(CableItem(cab))
        elif isinstance(comp, TerminalPart):
            # los terminales no son nodos del lienzo: se asignan a los pines
            # (Propiedades del conector), así que soltar uno aquí solo avisa
            views = self.views()
            if views:
                views[0].window().statusBar().showMessage(
                    self.tr("Terminals are not placed on the sheet: assign "
                            "them to pins from the connector's Properties."),
                    6000)
            return
        self.changed_model.emit()

    def add_note(self, note, pos: QPointF) -> None:
        note.x = round(pos.x() / 10) * 10
        note.y = round(pos.y() / 10) * 10
        self.harness.add_note(note)
        self._add_node_item(NoteItem(note))
        self.changed_model.emit()

    def note_item(self, note_id: str):
        it = self.node_items.get(note_id)
        return it if isinstance(it, NoteItem) else None

    def add_text(self, textnote, pos: QPointF) -> None:
        textnote.x = round(pos.x() / 10) * 10
        textnote.y = round(pos.y() / 10) * 10
        self.harness.add_text(textnote)
        self._add_node_item(TextItem(textnote))
        self.changed_model.emit()

    def text_item(self, text_id: str):
        it = self.node_items.get(text_id)
        return it if isinstance(it, TextItem) else None

    def add_splice(self, pos: QPointF) -> Splice:
        """Coloca un empalme (unión eléctrica de varios hilos) en la hoja."""
        s = Splice(ref=self.harness.next_splice_ref(),
                   x=round(pos.x() / 10) * 10, y=round(pos.y() / 10) * 10)
        self.harness.add_splice(s)
        self._add_node_item(SpliceItem(s))
        self.changed_model.emit()
        return s

    # ----- creacion de segmentos -------------------------------------
    def port_clicked(self, port: PortItem) -> None:
        if self._pending is None:
            self._pending = port
            port.setBrush(QColor("#ff7043"))
            return
        if port is self._pending:
            self.cancel_pending()
            return
        a, b = self._pending.endpoint, port.endpoint
        # puenteo: ambos extremos en el MISMO conector
        jumper = a.kind == "conn" and b.kind == "conn" and a.node == b.node
        wire = Wire(a=Endpoint(a.kind, a.node, a.port),
                    b=Endpoint(b.kind, b.node, b.port),
                    gauge=self.default_gauge, color=self.default_color,
                    is_jumper=jumper)
        self.harness.add_wire(wire)
        self._add_wire_item(wire)
        self.cancel_pending()
        self._refresh_ports()
        self.changed_model.emit()

    def cancel_pending(self) -> None:
        if self._pending:
            self._pending = None
        self._refresh_ports()

    # ----- sincronizacion --------------------------------------------
    def update_wires_for(self, node_id: str) -> None:
        for w in self.harness.wires_on_node(node_id):
            wi = self._wire_items.get(w.id)
            if wi:
                wi.update_path()

    def relayout_connector(self, conn_id: str) -> None:
        item = self.node_items.get(conn_id)
        if item and isinstance(item, ConnectorItem):
            item.relayout()
            self.update()

    def rebuild_node(self, node_id: str) -> None:
        """Reconstruye un nodo (p.ej. tras cambiar pines/conductores)."""
        self.rebuild()

    def refresh_styles(self) -> None:
        for w in self.harness.wires:
            wi = self._wire_items.get(w.id)
            if wi:
                gauge, color = self.harness.wire_style(w)
                wi.set_style(gauge, color)
        self.update()
        self._refresh_ports()

    def _refresh_ports(self) -> None:
        for node in self.node_items.values():
            for port in node.ports:
                on = self.harness.wires_on_port(port.endpoint.node,
                                                port.endpoint.port)
                port.set_connected(bool(on))

    # ----- borrado ----------------------------------------------------
    def delete_selected(self) -> None:
        removed = False
        for it in list(self.selectedItems()):
            if isinstance(it, WireItem):
                self.harness.remove_wire(it.wire.id)
                self._wire_items.pop(it.wire.id, None)
                discard(it)
                removed = True
            elif isinstance(it, NoteItem):
                self.harness.remove_note(it.node_id)
                self.node_items.pop(it.node_id, None)
                discard(it)
                removed = True
            elif isinstance(it, TextItem):
                self.harness.remove_text(it.node_id)
                self.node_items.pop(it.node_id, None)
                discard(it)
                removed = True
            elif isinstance(it, (ConnectorItem, CableItem, SpliceItem)):
                nid = it.node_id
                for w in self.harness.wires_on_node(nid):
                    wi = self._wire_items.pop(w.id, None)
                    if wi:
                        discard(wi)
                if isinstance(it, ConnectorItem):
                    self.harness.remove_connector(nid)
                elif isinstance(it, SpliceItem):
                    self.harness.remove_splice(nid)
                else:
                    self.harness.remove_cable(nid)
                self.node_items.pop(nid, None)
                discard(it)
                removed = True
        if removed:
            self._refresh_ports()
            self.changed_model.emit()

    # ----- seleccion --------------------------------------------------
    def _on_selection(self) -> None:
        sel = self.selectedItems()
        if len(sel) == 1:
            it = sel[0]
            if isinstance(it, ConnectorItem):
                self.selection_info.emit(it.connector)
                return
            if isinstance(it, CableItem):
                self.selection_info.emit(it.cable)
                return
            if isinstance(it, SpliceItem):
                self.selection_info.emit(it.splice)
                return
            if isinstance(it, WireItem):
                self.selection_info.emit(it.wire)
                return
            if isinstance(it, NoteItem):
                self.selection_info.emit(it.note)
                return
            if isinstance(it, TextItem):
                self.selection_info.emit(it.textnote)
                return
        self.selection_info.emit(None)

    # ----- tema -------------------------------------------------------
    def set_theme(self, canvas_bg: str, grid: str) -> None:
        self.bg_color = QColor(canvas_bg)
        self.grid_color = QColor(grid)
        self.setBackgroundBrush(self.bg_color)
        self.update()

    # ----- hoja / marco -----------------------------------------------
    def page_rect(self) -> QRectF:
        w, h = page_size_mm(self.page_name, self.landscape)
        return QRectF(0, 0, w * PX_PER_MM, h * PX_PER_MM)

    def set_page(self, page_name: str | None = None,
                 landscape: bool | None = None,
                 show: bool | None = None) -> None:
        if page_name is not None:
            self.page_name = page_name
        if landscape is not None:
            self.landscape = landscape
        if show is not None:
            self.show_frame = show
        self._update_scene_rect()
        self.update()

    def drawForeground(self, painter: QPainter, rect) -> None:
        super().drawForeground(painter, rect)
        if not self.show_frame:
            return
        tpl = self.frame_template or FrameTemplate.generic(
            self.frame_fields.get("logo", ""))
        fields = dict(self.frame_fields)
        fields.setdefault("page", 1)
        fields.setdefault("pages", 1)
        painter.save()
        tpl.draw(painter, self.page_rect(), PX_PER_MM * 25.4, fields)
        painter.restore()

    # ----- rejilla ----------------------------------------------------
    def drawBackground(self, painter: QPainter, rect) -> None:
        super().drawBackground(painter, rect)
        if self.show_frame:
            painter.fillRect(self.page_rect(), QColor("#fbfbf7"))
        if not self.draw_grid:
            return
        step = 50
        pen = QPen(self.grid_color); pen.setWidth(0)
        painter.setPen(pen)
        x = int(rect.left()) - (int(rect.left()) % step)
        while x < rect.right():
            painter.drawLine(x, int(rect.top()), x, int(rect.bottom()))
            x += step
        y = int(rect.top()) - (int(rect.top()) % step)
        while y < rect.bottom():
            painter.drawLine(int(rect.left()), y, int(rect.right()), y)
            y += step
