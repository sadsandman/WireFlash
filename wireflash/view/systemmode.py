"""Modo Sistema: gabinetes (NEMA, IP, cajas de paso o plancha suelta), equipos de campo y los cables que
los unen por sus puertos (prensaestopas, pasamuros, conectores).

Es el punto de partida del diseño: de cada caja se baja a su plancha (modo
Instalación) y de cada cable a su ensamblaje (modo Diagrama)."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QLabel, QMenu, QSplitter, QToolBar,
                               QVBoxLayout, QWidget)

from . import theme
from ..model.history import SnapshotHistory
from ..model.harness import new_id
from ..model.library import BUILTIN_PANEL_DEVICES
from ..model.compat import (MOUNT_CABLE, PLACE_PANEL, fits_place, is_wall,
                            mount_class, norm)
from ..model.system import (BLOCK_DEVICE, BLOCK_ENCLOSURE, BLOCK_INLINE,
                            BLOCK_FREE, adopt_panels, apply_device,
                            apply_enclosure, join_free_ends,
                            split_joint,
                            attach_free_end, rotate_block, normalize_free_ends,
                            connector_place, free_end_block, nearest_side,
                            GRID, is_placeholder, PLACEHOLDER_PN,
                            PORT_BULKHEAD, PORT_CONNECTOR, PORT_GLAND,
                            SystemBlock, SystemDesign, SystemLink,
                            enclosure_of, fit_enclosures, plug_inside,
                            resize_block, suggest_mate)
from .systemscene import (snap_grid, enclosure_block_size, set_part_lookup,
                          spec_for, InnerLink, SystemScene, SystemView)
from .system_props import SystemPropsMixin


class SystemModeWidget(SystemPropsMixin, QWidget):
    changed = Signal()
    status = Signal(str)
    open_panel_requested = Signal(object)        # SystemBlock (caja)
    generate_requested = Signal()
    drc_requested = Signal()                # planchas y ensamblajes
    open_assembly_requested = Signal(object)     # SystemLink

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        # el host inyecta: listas de partes de las librerías
        self.list_cables = lambda: []            # [CablePart]
        self.list_connectors = lambda: []        # [Part]
        self.libraries = lambda: []              # [ComponentLibrary]
        self.find_part = lambda pn: None         # conector por PN
        self.find_mates = lambda pn: []          # parejas de un PN
        self.find_component = lambda spec: None  # pieza arrastrada
        self._last_cable = ""                    # PN del último cable
        self._loading = False
        self._sel = None
        self.design = SystemDesign()
        # deshacer / rehacer y portapapeles propios del esquema
        self._history = SnapshotHistory(self._state())
        self._clip = None
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self._commit_snapshot)
        self.scene = SystemScene(self.design)
        self.view = SystemView(self.scene)
        self.view.part_dropped.connect(self.on_drop)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # la ventana la sube a su fila de barras (ancho completo)
        self.toolbar = self._build_toolbar()
        root.addWidget(self.toolbar)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.view)
        split.addWidget(self._build_props())
        split.setStretchFactor(0, 1)
        split.setSizes([900, 340])
        root.addWidget(split, 1)
        self._empty = QLabel(self.tr(
            "<h3>System</h3>Start the design here: add the enclosures "
            "(NEMA or IP cabinet, junction box, or just a mounting plate "
            "inside a machine) and the field devices, give them ports "
            "(cable glands, bulkhead or device connectors) and join them "
            "with cables: <b>drag from a port</b> to another port, onto a "
            "block (it gets a new port) or to empty space (a cable end in "
            "the air). Connectors and cables can also be dragged from the "
            "library onto a block, a port or a cable.<br><br>Connectors start as the auxiliary "
            "<b>AUX-CONN</b> so you can sketch everything first; replace "
            "it with the real part (the DRC flags it until you do).<br><br>"
            "The panel of each enclosure and the assembly of each cable "
            "are generated from here, and updated when you change them "
            "here. Double click an enclosure to lay out its panel; double "
            "click a cable to draw its assembly."), self.view)
        self._empty.setWordWrap(True)
        self._empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._empty.setStyleSheet("color:#455a64; background: transparent;")
        self._empty.setFixedWidth(420)
        self._empty.move(30, 30)
        self._connect_scene()

    # ----- construcción ---------------------------------------------
    def _act(self, tb, text, slot, tip="", shortcut=None,
             icon=None) -> QAction:
        a = QAction(text, self)
        if icon is not None:
            a.setIcon(icon)
        a.setToolTip(tip or text)
        if shortcut:
            a.setShortcut(shortcut)
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a.triggered.connect(slot)
        tb.addAction(a)
        # el atajo vale con el modo visible aunque la barra esté fuera
        self.addAction(a)
        return a

    def _build_toolbar(self) -> QToolBar:
        from . import icons
        tb = QToolBar(self.tr("System"))
        tb.setObjectName("system_toolbar")
        theme.style_mode_toolbar(tb)
        self.act_select = self._act(tb, self.tr("Select"),
                                    lambda: self.set_tool("select"),
                                    self.tr("Select and move (S)"), "S",
                                    icons.select_icon())
        self.act_cable = self._act(tb, self.tr("Cable"),
                                   lambda: self.set_tool("cable"),
                                   self.tr("Join two ports with a cable (C)"),
                                   "C", icons.cable_icon())
        for a in (self.act_select, self.act_cable):
            a.setCheckable(True)
        self.act_select.setChecked(True)
        tb.addSeparator()
        self.act_add_enclosure = self._act(
            tb, self.tr("Enclosure"), self.add_enclosure,
            self.tr("Add an enclosure / panel (it gets its own plate "
                    "in Installation mode)"), icon=icons.enclosure_icon())
        self.act_add_device = self._act(
            tb, self.tr("Field device"), self.add_device,
            self.tr("Add a device outside the enclosures (motor, "
                    "sensor, another machine…)"), icon=icons.device_icon())
        self.act_add_inline = self._act(
            tb, self.tr("Inline joint"), self.add_inline,
            self.tr("Connector pair between two cables (e.g. a "
                    "Deutsch DT04 plugged into a DT06): each cable "
                    "gets its half"), icon=icons.joint_icon())
        self.act_add_port = self._act(
            tb, self.tr("Port"), self.add_port_to_selection,
            self.tr("Add a port to the selected block: cable gland, "
                    "bulkhead connector or device connector"),
            icon=icons.port_icon())
        self.act_rotate = self._act(
            tb, self.tr("Rotate"), self.rotate_selected,
            self.tr("Rotate the selected blocks 90° (R): enclosures, "
                    "devices, cable ends and inline joints, with their "
                    "ports"), "R", icons.rotate_icon())
        self.act_delete = self._act(tb, self.tr("Delete"),
                                    self.delete_selected,
                                    self.tr("Delete selection"),
                                    icon=icons.delete_icon())
        tb.addSeparator()
        self.act_fit = self._act(tb, self.tr("Fit"), lambda: self.view.fit(),
                                 self.tr("Fit the system in the view"),
                                 icon=icons.fit_icon())
        # el flujo (bajar, generar, revisar) al extremo derecho
        tb.addWidget(theme.toolbar_spacer())
        self.act_open = self._act(
            tb, self.tr("Open ▸"), self.open_selected,
            self.tr("Go down: enclosure → its panel (Installation); "
                    "cable → its assembly (Diagram)"),
            icon=icons.open_down_icon())
        self.act_generate = self._act(
            tb, self.tr("Generate"), self.generate_requested.emit,
            self.tr("Generate panels and assemblies: a panel for each "
                    "enclosure and an assembly for each cable, updating the "
                    "ones that changed here (it also runs when you leave "
                    "this mode)"), icon=icons.generate_icon())
        # paso principal del modo: resaltado con el acento del tema
        w = tb.widgetForAction(self.act_generate)
        if w is not None:
            w.setObjectName("primary_action")
        self.act_drc = self._act(
            tb, self.tr("DRC"), self.drc_requested.emit,
            self.tr("Design Rules Checker: auxiliary connectors not "
                    "replaced, pins vs conductors, mates… (Ctrl+Shift+D)"),
            icon=icons.drc_icon())
        return tb

    def tool_actions(self) -> list:
        """Acciones de la barra, para el menú Colocar de la ventana."""
        return [self.act_add_enclosure, self.act_add_device,
                self.act_add_inline, self.act_add_port, None,
                self.act_select, self.act_cable, None, self.act_delete,
                self.act_fit, None, self.act_open, self.act_generate,
                self.act_drc]

    def set_project(self, project) -> None:
        self.project = project
        self.design = project.system if project is not None else SystemDesign()
        if project is not None:
            adopt_panels(project, enclosure_block_size)
            fit_enclosures(project)
        normalize_free_ends(self.design, self.find_mates)
        self.scene.selectionChanged.disconnect()
        self.scene = SystemScene(self.design)
        self.view.setScene(self.scene)
        self._connect_scene()
        self._update_empty()
        self.view.fit()
        self._reset_history()

    def _connect_scene(self) -> None:
        sc = self.scene
        sc.find_part = lambda pn: self.find_part(pn)
        set_part_lookup(lambda pn: self.find_part(pn), self._find_shell)
        sc.changed.connect(self._on_changed)
        sc.selection_info.connect(self._show_props)
        sc.status.connect(self.status.emit)
        sc.open_block.connect(self._open_block)
        sc.open_link.connect(self.open_assembly_requested.emit)
        sc.link_requested.connect(self._create_link)
        sc.link_to_block.connect(self._link_to_block)
        sc.link_to_free.connect(self._link_to_free)
        sc.ends_dropped.connect(
            lambda a, b: QTimer.singleShot(0, lambda: self.join_ends(a, b)))
        sc.end_on_port.connect(
            lambda f, b, p: QTimer.singleShot(
                0, lambda: self.attach_end(f, b, p)))
        sc.context_requested.connect(self._context_menu)

    def _update_empty(self) -> None:
        self._empty.setVisible(self.design.is_empty())

    def _on_changed(self) -> None:
        self._update_empty()
        self._snap_timer.start(300)
        self.changed.emit()

    # ----- deshacer / rehacer ------------------------------------------
    def _state(self) -> dict:
        """El esquema para el historial, sin la plancha ni el ensamblaje
        generados: no se deshacen (ver _restore) y, si contaran, cada
        Deshacer tras pasar por el Diagrama volvería al mismo estado."""
        state = self.design.to_dict()
        for b in state.get("blocks", []):
            b["panel_id"] = ""
        for ln in state.get("links", []):
            ln["assembly"] = ""
        return state

    def _reset_history(self) -> None:
        self._snap_timer.stop()
        self._history.reset(self._state())

    def _commit_snapshot(self) -> None:
        self._history.commit(self._state())

    def _restore(self, state: dict) -> None:
        fresh = SystemDesign.from_dict(copy.deepcopy(state))
        # la plancha y el ensamblaje generados no se deshacen: si no, al
        # volver a generar saldría otra plancha para la misma caja
        panels = {b.id: b.panel_id for b in self.design.blocks}
        asms = {ln.id: ln.assembly for ln in self.design.links}
        for b in fresh.blocks:
            b.panel_id = panels.get(b.id) or b.panel_id
        for ln in fresh.links:
            ln.assembly = asms.get(ln.id) or ln.assembly
        # el mismo objeto (es el del proyecto): se cambia su contenido
        self.design.blocks = fresh.blocks
        self.design.links = fresh.links
        self.scene.rebuild()
        self._show_props(self._sel_after_restore())
        self._update_empty()
        self.changed.emit()

    def _sel_after_restore(self):
        sel = self.scene.selected_objects()
        return sel[0] if len(sel) == 1 else None

    def undo(self) -> bool:
        self._snap_timer.stop()
        state = self._history.undo(self._state())
        if state is not None:
            self._restore(state)
        return state is not None

    def redo(self) -> bool:
        self._snap_timer.stop()
        state = self._history.redo(self._state())
        if state is not None:
            self._restore(state)
        return state is not None

    # ----- copiar / cortar / pegar -------------------------------------
    def copy_selection(self) -> int:
        """Copia los bloques elegidos y los cables que van entre ellos."""
        blocks = [o for o in self.scene.selected_objects()
                  if isinstance(o, SystemBlock)]
        ids = {b.id for b in blocks}
        links = [ln for ln in self.design.links
                 if ln.a_block in ids and ln.b_block in ids]
        if not blocks:
            return 0
        self._clip = {"blocks": [b.to_dict() for b in blocks],
                      "links": [ln.to_dict() for ln in links]}
        self.status.emit(self.tr("{0} items copied").format(len(blocks)))
        return len(blocks)

    def cut_selection(self) -> None:
        if self.copy_selection():
            self.delete_selected()

    def paste(self) -> int:
        """Pega lo copiado, corrido un poco, con referencias e ids nuevos;
        cada caja pegada tendrá su propia plancha y cada cable su propio
        ensamblaje al generar."""
        if not self._clip:
            return 0
        n = getattr(self, "_paste_count", 0) + 1
        self._paste_count = n
        off = GRID * 4 * n
        bmap, pmap = {}, {}
        new_ids = []
        for bd in self._clip["blocks"]:
            b = SystemBlock.from_dict(copy.deepcopy(bd))
            new = new_id()
            bmap[b.id] = new
            b.id = new
            for p in b.ports:
                new_p = new_id()
                pmap[(bd["id"], p.id)] = new_p
                p.id = new_p
            b.ref = self.design.next_ref(b.kind)
            b.panel_id = ""
            b.x, b.y = b.x + off, b.y + off
            self.design.add_block(b)
            new_ids.append(b.id)
        for ld in self._clip["links"]:
            ln = SystemLink.from_dict(copy.deepcopy(ld))
            ln.id = new_id()
            ln.ref = self.design.next_link_ref()
            ln.assembly = ""
            ln.a_port = pmap[(ln.a_block, ln.a_port)]
            ln.b_port = pmap[(ln.b_block, ln.b_port)]
            ln.a_block, ln.b_block = bmap[ln.a_block], bmap[ln.b_block]
            self.design.add_link(ln)
            new_ids.append(ln.id)
        self.scene.rebuild()
        self.scene.clearSelection()
        for i in new_ids:
            it = self.scene.item_for(i)
            if it is not None:
                it.setSelected(True)
        self._on_changed()
        self.status.emit(self.tr("{0} items pasted").format(len(new_ids)))
        return len(new_ids)

    def refresh(self) -> None:
        if self.project is not None:
            fit_enclosures(self.project)   # la plancha pudo cambiar
        self.scene.rebuild()
        self._update_empty()

    def set_tool(self, tool: str) -> None:
        self.scene.set_tool(tool)
        self.act_select.setChecked(tool == "select")
        self.act_cable.setChecked(tool == "cable")

    # ----- altas ------------------------------------------------------
    def _free_spot(self, w: float, h: float) -> tuple[float, float]:
        if not self.design.blocks:
            return 0.0, 0.0
        right = max(b.x + b.w for b in self.design.blocks)
        top = min(b.y for b in self.design.blocks)
        return snap_grid(right + 120), snap_grid(top)

    def add_enclosure(self) -> SystemBlock:
        ref = self.design.next_ref(BLOCK_ENCLOSURE)
        x, y = self._free_spot(220, 160)
        w, h = enclosure_block_size("nema-24x20")
        b = SystemBlock(ref, BLOCK_ENCLOSURE, name=self.tr("Control panel"),
                        part_number="nema-24x20", x=x, y=y, w=w, h=h)
        b.add_port("gland", "PG13.5", "bottom")
        self._add_block(b)
        return b

    def add_device(self) -> SystemBlock:
        ref = self.design.next_ref(BLOCK_DEVICE)
        x, y = self._free_spot(140, 90)
        b = SystemBlock(ref, BLOCK_DEVICE, name=self.tr("Device"), x=x,
                        y=y + 220, w=140, h=90)
        b.add_port("connector", "", "top")
        self._add_block(b)
        return b

    def add_inline(self) -> SystemBlock | None:
        """Unión en línea: par de conectores pareja entre dos cables."""
        dlg = QDialog(self)
        dlg.setWindowTitle(self.tr("Inline joint"))
        f = QFormLayout(dlg)
        cb = QComboBox()
        cb.setEditable(True)
        seen: set = set()
        for c in self.list_connectors():
            for m in self.find_mates(c.part_number):
                key = frozenset((c.part_number, m))
                if key in seen:
                    continue
                seen.add(key)
                cb.addItem(f"{c.part_number}  ↔  {m}", (c.part_number, m))
        f.addRow(QLabel(self.tr("Connector of the first cable and its mate "
                                "on the second cable:")))
        f.addRow(self.tr("Pair"), cb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return None
        data = cb.currentData() if cb.currentIndex() >= 0 and \
            cb.currentText() == cb.itemText(cb.currentIndex()) else None
        if data:
            pn, mate = data
        else:
            pn = cb.currentText().strip()
            mate = suggest_mate(pn, self.find_mates)
        return self._make_inline(pn, mate)

    def _make_inline(self, pn: str, mate: str) -> SystemBlock:
        ref = self.design.next_ref(BLOCK_INLINE)
        x, y = self._free_spot(110, 60)
        b = SystemBlock(ref, BLOCK_INLINE, x=x, y=y + 120, w=120, h=60)
        # cada lado: el conector del bloque es la pareja del que lleva el
        # cable de ese lado
        b.add_port(PORT_CONNECTOR, mate or pn, "left", name="A").mate = pn
        b.add_port(PORT_CONNECTOR, pn, "right", name="B").mate = mate or pn
        self._add_block(b)
        return b

    def _add_block(self, b: SystemBlock) -> None:
        self.design.add_block(b)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._on_changed()
        self.view.fit()

    def add_port_to_selection(self) -> None:
        b = self._sel if isinstance(self._sel, SystemBlock) else None
        if b is None:
            self.status.emit(self.tr("Select an enclosure or a device first"))
            return
        kind = "gland" if b.kind == BLOCK_ENCLOSURE else "connector"
        b.add_port(kind, "PG13.5" if kind == "gland" else "",
                   "bottom" if b.kind == BLOCK_ENCLOSURE else "top")
        self.scene.refresh_all()
        self._show_props(b)
        self._on_changed()

    def _remove_port(self) -> None:
        b = self._sel if isinstance(self._sel, SystemBlock) else None
        row = self.b_ports.currentRow()
        if b is None or not (0 <= row < len(b.ports)):
            return
        self.design.remove_port(b, b.ports[row].id)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._on_changed()

    def _free_gland(self, b, p):
        """Un prensaestopas lleva un solo cable: si ya tiene uno, la caja
        recibe otro igual en el mismo lado."""
        if p.kind == PORT_GLAND and self.design.links_at(b.id, p.id):
            return b.add_port(PORT_GLAND, p.part_number, p.side), True
        return p, False

    def _inside_pair(self, ba, pa, bb, pb):
        """(caja, prensaestopas, equipo, puerto) si uno de los extremos es un
        prensaestopas de una caja y el otro un puerto de un equipo que está
        dentro de esa caja; None si no."""
        for e, g, d, q in ((ba, pa, bb, pb), (bb, pb, ba, pa)):
            if e.kind == BLOCK_ENCLOSURE and g.kind == PORT_GLAND \
                    and d.kind == BLOCK_DEVICE \
                    and enclosure_of(self.design, d) is e:
                return e, g, d, q
        return None

    def _plug_inside(self, enc, gland, dev, port) -> None:
        """Del prensaestopas al equipo de adentro de la caja no va un cable
        nuevo: el conector crimpado adentro del cable se enchufa en él."""
        for b, g in self.design.glands_into(dev.id, port.id):
            if g is not gland:
                g.inner = ""
        plug_inside(self.design, gland, dev, port, self.find_mates)
        self.scene.rebuild()
        self.scene.select_object(enc.id)
        self._on_changed()
        self.status.emit(self.tr(
            "{0}: the cable gets {1} inside the enclosure, plugged into "
            "{2}:{3}").format(gland.name, gland.mate or "?", dev.ref,
                              port.name))

    def _create_link(self, ba, pa, bb, pb, join: bool = True):
        # ``join`` queda por compatibilidad con quien lo llama: ya no cambia
        # nada (los extremos se enchufan con join_ends)
        if ba is bb and pa is pb:
            return None                     # de un conector a sí mismo
        pair = self._inside_pair(ba, pa, bb, pb)
        if pair is not None:
            self._plug_inside(*pair)
            return None
        # de un conector de extremo a otro se tiende un cable entre los dos
        # (cada conector puede llevar varios); enchufarlos entre sí es
        # soltar el bloque de un extremo sobre el otro, o el menú
        # sale con el cable sin definir (como el conector auxiliar): el real
        # se asigna después con clic derecho → Asignar cable
        pa, new_a = self._free_gland(ba, pa)
        pb, new_b = self._free_gland(bb, pb)
        # a un extremo de cable que ya tiene cable le llega otro: los dos
        # salen del mismo conector (un Deutsch o un circular con dos cables
        # por detrás) y forman un solo arnés. Para enchufar dos extremos
        # entre sí (unión en línea) se suelta uno sobre el otro.
        shared = [blk.ref for blk in (ba, bb)
                  if blk.kind == BLOCK_FREE and self.design.links_at(blk.id)]
        if new_a or new_b:
            self.status.emit(self.tr("That gland already has a cable: a new "
                                     "one was added to the enclosure"))
        ln = SystemLink(self.design.next_link_ref(), ba.id, pa.id, bb.id,
                        pb.id)
        self.design.add_link(ln)
        self.scene.rebuild()
        self.scene.select_object(ln.id)
        self._on_changed()
        self.status.emit(self.tr("Cable {0}: {1}").format(
            ln.ref, self.design.describe(ln)))
        if shared:
            self.status.emit(self.tr(
                "{0}: several cables leave the same connector (one harness) · "
                "right click → Compatible connectors to pick the model for "
                "them · to plug two cable ends together, drop one on the "
                "other").format(", ".join(shared)))
        return ln

    def attach_end(self, free: SystemBlock, block: SystemBlock, port):
        """Lleva el extremo al aire de un cable a un puerto (un prensaestopas
        de una caja, el conector libre de un equipo)."""
        if free not in self.design.blocks or block not in self.design.blocks:
            return None
        port, new = self._free_gland(block, port)
        ref = free.ref
        ln = attach_free_end(self.design, free, block, port)
        if ln is None:
            if new:
                self.design.remove_port(block, port.id)
            self.status.emit(self.tr("{0} can't be taken to {1}:{2}").format(
                ref, block.ref, port.name))
            return None
        self.scene.rebuild()
        self.scene.select_object(ln.id)
        self._on_changed()
        self.status.emit(self.tr("Cable {0} now ends at {1}:{2}").format(
            ln.ref, block.ref, port.name))
        if new:
            self.status.emit(self.tr("That gland already has a cable: a new "
                                     "one was added to the enclosure"))
        return ln

    def join_ends(self, a: SystemBlock, b: SystemBlock):
        """Enchufa entre sí los conectores de dos extremos de cable: quedan
        como una unión en línea, sin cable nuevo."""
        ra, rb = a.ref, b.ref
        joint, ok = join_free_ends(self.design, a, b, self.find_mates)
        if joint is None:
            self.status.emit(self.tr(
                "Only two cable ends with one cable each can be plugged "
                "together"))
            return None
        ca, cb = (p.mate for p in joint.ports)
        ga, gb = spec_for(ca).gender, spec_for(cb).gender
        if ok and ga and ga == gb and not (is_placeholder(ca)
                                           or is_placeholder(cb)):
            ok = False
        self.scene.rebuild()
        self.scene.select_object(joint.id)
        self._on_changed()
        msg = self.tr("{0} and {1} plugged together: inline joint {2} "
                      "({3} ↔ {4})").format(ra, rb, joint.ref, ca, cb)
        if not ok:
            msg += " · " + self.tr("warning: {0} and {1} are not a mating "
                                   "pair").format(ca, cb)
        self.status.emit(msg)
        return joint

    def clear_bends(self, links: list) -> None:
        """Quita el doblez hecho a mano: vuelve el recorrido automático."""
        for ln in links:
            ln.bend = []
        self.scene.refresh_all()
        self._on_changed()

    def split_joint(self, joint: SystemBlock) -> list:
        """Desenchufa una unión en línea: vuelven los dos extremos de cable,
        cada uno con su conector y su cable, sin tocar nada más."""
        ref = joint.ref
        ends = split_joint(self.design, joint, self.tr("Cable end"))
        if not ends:
            return []
        self.scene.rebuild()
        self.scene.select_object(ends[0].id)
        for e in ends[1:]:
            it = self.scene.item_for(e.id)
            if it is not None:
                it.setSelected(True)
        self._on_changed()
        self.status.emit(self.tr(
            "{0} unplugged: {1} are cable ends again").format(
                ref, " · ".join(e.ref for e in ends)))
        return ends

    def _link_to_block(self, ba, pa, blk, pos) -> None:
        """Cable soltado sobre un bloque: puerto nuevo en su lado más
        cercano (prensaestopas en una caja, conector en un equipo)."""
        if blk.kind in (BLOCK_FREE, BLOCK_INLINE):
            # extremo: otro cable en su conector; unión: al puerto libre
            # más cercano
            free = [q for q in blk.ports
                    if not self.design.links_at(blk.id, q.id)]
            if blk.kind == BLOCK_FREE or not free:
                self._create_link(ba, pa, blk, blk.ports[0])
                return
            port = min(free, key=lambda q: (
                (blk.port_pos(q)[0] - pos.x()) ** 2
                + (blk.port_pos(q)[1] - pos.y()) ** 2))
            self._create_link(ba, pa, blk, port)
            return
        kind = PORT_GLAND if blk.kind == BLOCK_ENCLOSURE else PORT_CONNECTOR
        port = blk.add_port(kind, "PG13.5" if kind == PORT_GLAND else "",
                            nearest_side(blk, pos.x(), pos.y()))
        if self._inside_pair(ba, pa, blk, port) is not None:
            self._plug_inside(*self._inside_pair(ba, pa, blk, port))
            return
        if self._create_link(ba, pa, blk, port) is None:
            blk.ports.remove(port)
            self.scene.refresh_all()

    def _link_to_free(self, ba, pa, pos) -> None:
        """Cable soltado al aire: termina en un extremo libre con el
        conector auxiliar, para elegir después su conector real."""
        blk = free_end_block(self.design, pos.x(), pos.y(),
                             ba.port_pos(pa), self.tr("Cable end"))
        self.scene.rebuild()
        if self._create_link(ba, pa, blk, blk.ports[0], join=False) is None:
            self.design.remove_block(blk.id)
            self.scene.rebuild()
            return
        self.status.emit(self.tr(
            "Cable end {0}: choose its connector in the ports table, or "
            "drop one from the library on it · drag from its connector to "
            "another one for a cable between them · drop the end on another "
            "cable end to plug them together").format(blk.ref))

    # ----- soltar piezas de la librería ------------------------------
    def on_drop(self, spec: str, pos) -> None:
        part = self.find_component(spec)
        if part is None:
            return
        kind = getattr(part, "kind", "")
        if kind == "cable":
            ln = self.scene.link_at(pos)
            if ln is None:
                self.status.emit(self.tr(
                    "Drop the cable on a cable of the system (to join two "
                    "ports, drag from one port to the other)"))
                return
            self._set_link_part(ln, part)
            self._last_cable = part.part_number
            self.scene.refresh_all()
            self.scene.select_object(ln.id)
            self._show_props(ln)
            self._on_changed()
            return
        if kind == "enclosure":
            self._drop_enclosure(part, pos)
            return
        if kind == "fielddevice":
            self._drop_device(part, pos)
            return
        if kind != "connector":
            return
        if getattr(part, "library", "") == BUILTIN_PANEL_DEVICES:
            self.status.emit(self.tr(
                "{0} is a panel device: it goes on the plate of an enclosure "
                "(Installation mode)").format(part.part_number))
            return
        pn = part.part_number
        loose = added = False
        b, p = self.scene.port_at(pos)
        if p is None:
            b = self.scene.block_at(pos)
            if b is None:
                # en el vacío: el conector suelto (extremo de cable), para
                # jalar desde él el cable hasta donde va
                b = free_end_block(self.design, pos.x(), pos.y(),
                                   (pos.x() + 1, pos.y()),
                                   self.tr("Cable end"))
                self.scene.rebuild()
                p = b.ports[0]
                loose = True
            elif b.kind in (BLOCK_FREE, BLOCK_INLINE) and b.ports:
                # el extremo o la unión ya tienen sus conectores
                p = min(b.ports, key=lambda q: (
                    (b.port_pos(q)[0] - pos.x()) ** 2
                    + (b.port_pos(q)[1] - pos.y()) ** 2))
            else:
                p = b.add_port(
                    PORT_BULKHEAD if b.kind == BLOCK_ENCLOSURE
                    else PORT_CONNECTOR, "",
                    nearest_side(b, pos.x(), pos.y()))
                added = True
        elif p.kind == PORT_GLAND:
            if not is_wall(part):
                self.status.emit(self.tr(
                    "{0} is a cable connector: the wall of an enclosure "
                    "takes a panel one").format(pn))
                return
            # un conector sobre un prensaestopas lo vuelve pasamuros
            p.kind = PORT_BULKHEAD
            p.part_number, p.mate = PLACEHOLDER_PN, ""
        # en una unión se cambia el del cable de ese lado
        field = "mate" if b.kind == BLOCK_INLINE else "part_number"
        place = connector_place(b, p, field)
        if not fits_place(part, place):
            if loose:
                self.design.remove_block(b.id)
            elif added:
                self.design.remove_port(b, p.id)
            self.scene.rebuild()
            from ..model.compat import MOUNT_SURFACE, mount_class
            if place == PLACE_PANEL:
                msg = self.tr("{0} is a cable connector: the wall of an "
                              "enclosure takes a panel one").format(pn)
            elif mount_class(part) == MOUNT_SURFACE:
                msg = self.tr("{0} is a fixed (surface-mounted) connector: "
                              "it goes on a device, not on a cable").format(pn)
            else:
                msg = self.tr("{0} is a panel connector: it goes on the "
                              "wall of an enclosure or on a device, not on a "
                              "cable").format(pn)
            self.status.emit(msg)
            return
        self._set_port(p, **{field: pn})
        self.scene.refresh_all()
        self.scene.select_object(b.id)
        self._show_props(b)
        if loose:
            self.status.emit(self.tr(
                "Connector {0} ({1}): drag from its port to where the cable "
                "goes").format(pn, b.ref))
            return
        self.status.emit(self.tr("{0}:{1} → {2}").format(b.ref, p.name, pn)
                         + (f" · ↔ {p.mate}" if p.mate else ""))

    def _drop_enclosure(self, enc, pos) -> None:
        """Gabinete de la librería: sobre un gabinete lo cambia de tipo; en
        el vacío crea uno nuevo con sus salidas de cable."""
        b = self.scene.block_at(pos)
        if b is not None and b.kind != BLOCK_ENCLOSURE:
            self.status.emit(self.tr(
                "Drop the enclosure on an enclosure or on empty space"))
            return
        if b is None:
            w, h = enclosure_block_size(enc.part_number) or (220.0, 160.0)
            b = SystemBlock(self.design.next_ref(BLOCK_ENCLOSURE),
                            BLOCK_ENCLOSURE, name=self.tr("Control panel"),
                            x=snap_grid(pos.x() - w / 2), y=snap_grid(pos.y() - h / 2),
                            w=w, h=h)
            if not enc.ports:
                b.add_port(PORT_GLAND, "PG13.5", "bottom")
            self.design.add_block(b)
        else:
            size = enclosure_block_size(enc.part_number)
            if size:
                resize_block(self.design, b, *size)
        apply_enclosure(self.design, b, enc)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._show_props(b)
        self._on_changed()
        self.status.emit(self.tr("{0}: {1}").format(b.ref, enc.label()))

    def _drop_device(self, part, pos) -> None:
        """Equipo de la librería: sobre un equipo lo cambia por ese; en el
        vacío o dentro de una caja, uno nuevo con sus conectores."""
        b = self.scene.block_at(pos)
        if b is None or b.kind != BLOCK_DEVICE:
            b = self.design.add_block(SystemBlock(
                self.design.next_ref(BLOCK_DEVICE), BLOCK_DEVICE,
                name=part.description or part.part_number,
                x=snap_grid(pos.x() - part.width / 2),
                y=snap_grid(pos.y() - part.height / 2)))
        apply_device(self.design, b, part, self.find_mates)
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self._show_props(b)
        self._on_changed()
        self.status.emit(self.tr("{0}: {1}").format(b.ref, part.part_number))

    def _ask_cable(self, current: str = "", title: str = ""):
        """Selector visual del cable de la librería. None = sin definir,
        False = cancelado."""
        from .cablepicker import CablePickerDialog
        dlg = CablePickerDialog(self.list_cables(),
                                current or self._last_cable, self, title)
        if dlg.exec() != QDialog.Accepted:
            return False
        return dlg.choice()

    def ask_connector(self, current: str = "", title: str = "",
                      mate_with: str = "", empty_label: str = "",
                      place: str = "any", parts=None):
        """Selector visual del conector (sólo los que van en ``place``:
        panel, cable o cualquiera). Devuelve el PN ("" = la opción vacía)
        o None si se cancela."""
        from .connpicker import ConnectorPickerDialog
        dlg = ConnectorPickerDialog(
            self.list_connectors() if parts is None else parts,
            current, self, title,
            mate_with=mate_with, find_mates=self.find_mates,
            find_part=self.find_part, empty_label=empty_label, place=place)
        if dlg.exec() != QDialog.Accepted:
            return None
        return dlg.choice()

    def _connector_target(self, b: SystemBlock, port):
        """(campo, actual, con qué se enchufa, título, opción vacía) del
        conector que se elige en ese puerto."""
        if port.kind == PORT_GLAND:
            inside = self.design.port_by_tag(port.inner)[1] \
                if port.inner else None
            return ("mate", port.mate,
                    inside.part_number if inside is not None else "", self.tr(
                "Connector of the cable inside the enclosure ({0})").format(
                    port.name), self.tr("Loose conductors"))
        if b.kind == BLOCK_INLINE:
            lns = self.design.links_at(b.id, port.id)
            ref = lns[0].ref if lns else port.name
            return ("mate", port.mate, port.part_number,
                    self.tr("Connector of cable {0} at {1}").format(
                        ref, b.ref), "")
        if b.kind == BLOCK_FREE:
            return ("part_number", port.part_number, "",
                    self.tr("Connector of {0}").format(b.ref), "")
        return ("part_number", port.part_number, port.mate,
                self.tr("Connector {0} of {1}").format(port.name, b.ref), "")

    def change_connector(self, b: SystemBlock, port) -> bool:
        """Elige con el selector visual el conector de ese puerto (en una
        unión, el del cable de ese lado: el otro lado lo acompaña)."""
        field, cur, mate_with, title, empty = self._connector_target(b, port)
        pn = self.ask_connector(cur, title, mate_with, empty,
                                connector_place(b, port, field))
        if pn is None:
            return False
        if field == "part_number" and not pn:
            pn = PLACEHOLDER_PN
        if pn == cur:
            return False
        self._set_port(port, **{field: pn})
        if self._sel is b:
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self.status.emit(self.tr("{0}: {1}").format(b.ref, pn or empty))
        return True

    def rotate_selected(self) -> int:
        blocks = [o for o in self.scene.selected_objects()
                  if isinstance(o, SystemBlock)]
        for b in blocks:
            rotate_block(self.design, b)
        if blocks:
            ids = [b.id for b in blocks]
            self.scene.rebuild()
            for i in ids:
                it = self.scene.item_for(i)
                if it is not None:
                    it.setSelected(True)
            self._on_changed()
        return len(blocks)

    def selected_links(self) -> list:
        return [o for o in self.scene.selected_objects()
                if isinstance(o, SystemLink)]

    def assign_cable(self, links=None) -> None:
        """Asigna un cable de la librería (o lo deja sin definir) a los
        cables seleccionados."""
        links = list(links) if links is not None else self.selected_links()
        if not links:
            return
        title = (self.tr("Assign cable to {0}").format(links[0].ref)
                 if len(links) == 1 else
                 self.tr("Assign cable to {0} cables").format(len(links)))
        part = self._ask_cable(links[0].part_number, title)
        if part is False:
            return
        for ln in links:
            if part is None:
                self._clear_link_part(ln)
            else:
                self._set_link_part(ln, part)
        if part is not None:
            self._last_cable = part.part_number
        self.scene.refresh_all()
        if len(links) == 1:
            self._show_props(links[0])
        self._on_changed()
        self.status.emit(
            self.tr("{0}: cable {1}").format(
                ", ".join(ln.ref for ln in links), part.part_number)
            if part is not None else
            self.tr("{0}: cable not defined yet").format(
                ", ".join(ln.ref for ln in links)))

    @staticmethod
    def _clear_link_part(ln: SystemLink) -> None:
        ln.part_number = ln.library = ln.cable_type = ""
        ln.gauge = "22"
        ln.conductor_colors = []
        ln.od_mm = 0.0
        ln.core_od_mm = 0.0

    @staticmethod
    def _set_link_part(ln: SystemLink, part) -> None:
        ln.part_number = part.part_number
        ln.library = getattr(part, "library", "")
        ln.cable_type = part.type_label()
        ln.gauge = part.gauge
        ln.conductor_colors = list(part.conductor_colors)
        if getattr(part, "od_mm", 0):
            ln.od_mm = part.od_mm
        ln.core_od_mm = float(getattr(part, "core_od_mm", 0) or 0)

    # ----- borrar / abrir ---------------------------------------------
    def delete_selected(self) -> int:
        objs = self.scene.selected_objects()
        for o in objs:
            if isinstance(o, SystemBlock):
                self.design.remove_block(o.id)
            elif isinstance(o, SystemLink):
                self.design.remove_link(o.id)
            elif isinstance(o, InnerLink):
                o.gland.inner = ""
        if objs:
            self.scene.rebuild()
            self._on_changed()
        return len(objs)

    def open_selected(self) -> None:
        o = self._sel
        if isinstance(o, SystemBlock):
            self._open_block(o)
        elif isinstance(o, SystemLink):
            self.open_assembly_requested.emit(o)

    def _open_block(self, b: SystemBlock) -> None:
        if b.kind == BLOCK_ENCLOSURE:
            self.open_panel_requested.emit(b)
        else:
            self.b_name.setFocus()

    def _context_menu(self, screen_pos) -> None:
        objs = self.scene.selected_objects()
        m = QMenu(self)
        if len(objs) == 1 and isinstance(objs[0], SystemBlock):
            b = objs[0]
            if b.kind == BLOCK_ENCLOSURE:
                m.addAction(self.tr("Open panel ▸"), self.open_selected)
            m.addAction(self.tr("Add port"), self.add_port_to_selection)
            ports = [q for q in b.ports
                     if q.kind != PORT_GLAND or b.kind == BLOCK_ENCLOSURE]
            if ports:
                m.addSeparator()
            for q in ports:
                field, cur, _, title, empty = self._connector_target(b, q)
                shown = (cur if not is_placeholder(cur) else
                         self.tr("auxiliary")) if cur else (empty or "—")
                if b.kind == BLOCK_FREE:
                    text = self.tr("Change connector ({0})…").format(shown)
                else:
                    text = title + f": {shown}…"
                m.addAction(text, lambda q=q: self.change_connector(b, q))
                self._compatible_menu(m, b, q)
                self._matching_menu(m, b, q)
            if ports:
                m.addSeparator()
        if any(isinstance(o, SystemBlock) for o in objs):
            m.addAction(self.tr("Rotate 90°") + "\tR", self.rotate_selected)
        ends = [o for o in objs if isinstance(o, SystemBlock)
                and o.kind == BLOCK_FREE]
        if len(objs) == 2 and len(ends) == 2:
            m.addAction(self.tr("Plug the two cable ends together"),
                        lambda: self.join_ends(*ends))
        if len(objs) == 1 and isinstance(objs[0], SystemBlock) \
                and objs[0].kind == BLOCK_INLINE:
            m.addAction(self.tr("Unplug the joint (two cable ends)"),
                        lambda j=objs[0]: self.split_joint(j))
        links = [o for o in objs if isinstance(o, SystemLink)]
        if links:
            m.addAction(self.tr("Assign cable…"),
                        lambda: self.assign_cable(links))
        if len(objs) == 1 and isinstance(objs[0], SystemLink):
            m.addAction(self.tr("Open cable assembly ▸"), self.open_selected)
        bent = [ln for ln in links if ln.bend]
        if bent:
            m.addAction(self.tr("Automatic route"),
                        lambda: self.clear_bends(bent))
        if objs:
            m.addSeparator()
            m.addAction(self.tr("Delete"), self.delete_selected)
        else:
            m.addAction(self.tr("Enclosure"), self.add_enclosure)
            m.addAction(self.tr("Field device"), self.add_device)
        m.exec(screen_pos if screen_pos is not None else QCursor.pos())

    def compatible_connectors(self, b: SystemBlock, port) -> list:
        """Otros modelos que van en ese lugar en lugar del actual: misma
        interfaz y género, del montaje que corresponde (en un cable, los
        aéreos). Sirven para elegir, por ejemplo, la versión para un cable
        más grueso o para dos cables."""
        field, cur, _, _, _ = self._connector_target(b, port)
        part = self.find_part(cur) if cur and not is_placeholder(cur) \
            else None
        iface = norm(getattr(part, "interface", "") or "")
        if part is None or not iface:
            return []
        gender = getattr(part, "gender", "") or ""
        place = connector_place(b, port, field)
        out, seen = [], set()
        for c in self.list_connectors():
            if c.part_number in seen:
                continue
            if norm(getattr(c, "interface", "") or "") != iface:
                continue
            if (getattr(c, "gender", "") or "") != gender:
                continue
            if not fits_place(c, place):
                continue
            seen.add(c.part_number)
            out.append(c)
        out.sort(key=lambda c: (c.part_number != cur,
                                getattr(c, "manufacturer", "") or "",
                                c.part_number))
        return out

    def _compatible_menu(self, m: QMenu, b: SystemBlock, port) -> None:
        n = len(self.compatible_connectors(b, port))
        if not n:
            return
        act = m.addAction(self.tr("Compatible connectors ({0})…").format(n),
                          lambda q=port: self.choose_compatible(b, q))
        f = act.font()
        f.setBold(True)
        act.setFont(f)

    def matching_connectors(self, b: SystemBlock, port) -> list:
        """Las contrapartes que se enchufan al conector de ese puerto (las
        de cable), de las librerías."""
        if b.kind == BLOCK_INLINE or port.kind == PORT_GLAND:
            return []
        cur = port.part_number
        if not cur or is_placeholder(cur):
            return []
        out = []
        for pn in self.find_mates(cur):
            part = self.find_part(pn)
            if part is not None and mount_class(part) == MOUNT_CABLE \
                    and pn not in (c.part_number for c in out):
                out.append(part)
        return out

    def _matching_menu(self, m: QMenu, b: SystemBlock, port) -> None:
        n = len(self.matching_connectors(b, port))
        if n:
            m.addAction(self.tr("Matching connectors ({0})…").format(n),
                        lambda q=port: self.choose_matching(b, q))

    def choose_matching(self, b: SystemBlock, port) -> bool:
        """El selector visual con las contrapartes del conector del puerto;
        la elegida se enchufa sola: en un extremo de cable queda una unión
        en línea con un extremo nuevo de ese conector, y en un equipo pasa
        a ser el conector del cable que le llega."""
        parts = self.matching_connectors(b, port)
        if not parts:
            return False
        cur = port.part_number
        pn = self.ask_connector(
            "" if b.kind == BLOCK_FREE else port.mate,
            self.tr("Matching connectors · {0}").format(b.ref), cur, "",
            "cable", parts=parts)
        if not pn:
            return False
        if b.kind != BLOCK_FREE:
            if pn == port.mate:
                return False
            self._set_port(port, mate=pn)
            self.scene.rebuild()
            self.scene.select_object(b.id)
            self.status.emit(self.tr("{0}: the cable gets {1}").format(
                b.ref, pn))
            return True
        # el extremo nuevo, del lado contrario a su cable
        x, y = b.port_pos(port)
        vx, vy = {"left": (-1, 0), "right": (1, 0), "top": (0, -1),
                  "bottom": (0, 1)}.get(port.side, (1, 0))
        cx, cy = b.x + b.w / 2, b.y + b.h / 2
        new = free_end_block(self.design, x + vx * 40, y + vy * 40,
                             (cx, cy), self.tr("Cable end"))
        new.ports[0].part_number = pn
        return self.join_ends(b, new) is not None

    def choose_compatible(self, b: SystemBlock, port) -> bool:
        """El selector visual con sólo los modelos compatibles del lugar
        (con sus favoritos primero) y pone el elegido."""
        parts = self.compatible_connectors(b, port)
        if not parts:
            return False
        field, cur, mate_with, title, _ = self._connector_target(b, port)
        pn = self.ask_connector(
            cur, self.tr("Compatible connectors · {0}").format(title),
            mate_with, "", connector_place(b, port, field), parts=parts)
        if not pn:
            return False
        return self.set_connector(b, port, pn)

    def set_connector(self, b: SystemBlock, port, pn: str) -> bool:
        """Pone ese modelo en el puerto (desde Conectores compatibles)."""
        field, cur, _, _, _ = self._connector_target(b, port)
        if pn == cur:
            return False
        self._set_port(port, **{field: pn})
        if self._sel is b:
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
        self.scene.rebuild()
        self.scene.select_object(b.id)
        self.status.emit(self.tr("{0}: {1}").format(b.ref, pn))
        return True

    # ----- propiedades --------------------------------------------------

