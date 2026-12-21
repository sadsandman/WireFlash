"""Panel de propiedades del modo Sistema (SystemModeWidget): resumen,
bloque, puertos (con conector, backshell y vista previa) y cable.

Solo se usa mezclada en SystemModeWidget, cuyo estado usa. Los textos se
traducen en el contexto "SystemModeWidget" para que valgan las traducciones
existentes."""

from __future__ import annotations

import re

from PySide6.QtCore import (QCoreApplication, QModelIndex, QRegularExpression,
                            QSize, QSortFilterProxyModel, Qt, QTimer)
from PySide6.QtGui import QIcon, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QComboBox, QCompleter, QDialog, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPushButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..model.library import (adapters_for, all_devices, backshells_for,
                             connectors_for_backshell, find_device,
                             find_enclosure)
from ..model.cablesize import estimated_od
from ..model.install import panel_presets
from .connface import face_of
from .connside import gland_pixmap, mated_pixmap, side_pixmap
from ..model.system import (BLOCK_DEVICE, BLOCK_ENCLOSURE, BLOCK_INLINE,
                            BLOCK_FREE, cable_connector_pn, apply_device,
                            apply_enclosure, straighten_inline, GLAND_TYPES,
                            gland_family, gland_range, is_placeholder,
                            PLACEHOLDER_PN, PORT_BULKHEAD, PORT_CONNECTOR,
                            PORT_GLAND, SIDES, SystemBlock, SystemLink,
                            real_size, resize_block, suggest_mate)
from .systemscene import enclosure_block_size, shell_of, spec_for, cable_pn


class SystemPropsMixin:
    def _build_props(self) -> QWidget:
        self.props = QStackedWidget()
        self.props.setMinimumWidth(300)
        # 0: nada
        w0 = QLabel(QCoreApplication.translate("SystemModeWidget", "Select a block or a cable."))
        w0.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        w0.setWordWrap(True)
        w0.setContentsMargins(8, 8, 8, 8)
        self.summary = w0
        self.props.addWidget(w0)

        # 1: bloque
        bw = QWidget()
        v = QVBoxLayout(bw)
        f = QFormLayout()
        self.b_title = QLabel()
        v.addWidget(self.b_title)
        self.b_ref = QLineEdit()
        self.b_name = QLineEdit()
        self.b_size = QComboBox()
        self.b_size.setEditable(True)
        self.b_w = QDoubleSpinBox()
        self.b_h = QDoubleSpinBox()
        for sp in (self.b_w, self.b_h):
            sp.setRange(10, 5000)
            sp.setDecimals(1)
            sp.setSingleStep(10)
            sp.setSuffix(" mm")
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Reference"), self.b_ref)
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Name"), self.b_name)
        self.b_size_label = QLabel(QCoreApplication.translate("SystemModeWidget", "Enclosure"))
        f.addRow(self.b_size_label, self.b_size)
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Block width"), self.b_w)
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Block height"), self.b_h)
        v.addLayout(f)
        v.addWidget(QLabel(QCoreApplication.translate("SystemModeWidget", "Ports:")))
        # lista de puertos y, debajo, los datos del elegido uno sobre otro
        # (el panel es angosto: una tabla ancha no se alcanza a leer)
        self.b_ports = QTableWidget(0, 1)
        self.b_ports.horizontalHeader().setVisible(False)
        self.b_ports.setEditTriggers(QTableWidget.NoEditTriggers)
        self.b_ports.setSelectionBehavior(QTableWidget.SelectRows)
        self.b_ports.setSelectionMode(QTableWidget.SingleSelection)
        self.b_port_form = QWidget()
        self.b_port_rows = QFormLayout(self.b_port_form)
        self.b_port_rows.setContentsMargins(0, 0, 0, 0)
        self.b_port_form.setToolTip(QCoreApplication.translate("SystemModeWidget", 
            "On the block: gland size or connector of the device. Cable "
            "gets: the mating connector crimped on the cable (taken from "
            "the library, e.g. DT06-4S for a DT04-4P). On a gland it is the "
            "connector crimped on the cable inside the enclosure; empty = "
            "loose conductors landed on terminals."))
        self.b_ports.verticalHeader().setVisible(False)
        self.b_ports.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        v.addWidget(self.b_ports)
        v.addWidget(self.b_port_form)
        # vista previa del puerto elegido: el conector, no su pinout
        self.b_preview = QLabel()
        self.b_preview.setAlignment(Qt.AlignCenter)
        self.b_preview.setMinimumHeight(70)
        self.b_preview_text = QLabel()
        self.b_preview_text.setWordWrap(True)
        self.b_preview_text.setAlignment(Qt.AlignCenter)
        v.addWidget(self.b_preview)
        v.addWidget(self.b_preview_text)
        # backshell del conector del cable y el codo que va sobre él
        self.b_shell_box = QWidget()
        sf = QFormLayout(self.b_shell_box)
        sf.setContentsMargins(0, 0, 0, 0)
        self.b_shell_btn = QPushButton()
        self.b_shell_btn.clicked.connect(lambda: self._choose_port_shell())
        self.b_elbow_btn = QPushButton()
        self.b_elbow_btn.clicked.connect(
            lambda: self._choose_port_shell(adapter=True))
        for btn in (self.b_shell_btn, self.b_elbow_btn):
            btn.setStyleSheet("text-align:left; padding:3px 6px;")
        sf.addRow(QCoreApplication.translate("SystemModeWidget", "Backshell"), self.b_shell_btn)
        sf.addRow(QCoreApplication.translate("SystemModeWidget", "Backshell adapter"), self.b_elbow_btn)
        self.b_shell_box.hide()
        v.addWidget(self.b_shell_box)
        # prensaestopas elegido: el conector que se le crimpa al cable
        # adentro de la caja (la columna de la tabla suele quedar oculta)
        self.b_inner_box = QWidget()
        ib = QVBoxLayout(self.b_inner_box)
        ib.setContentsMargins(0, 0, 0, 0)
        ib.addWidget(QLabel(QCoreApplication.translate("SystemModeWidget", 
            "Connector crimped on the cable inside the enclosure:")))
        self.b_inner = None
        self.b_inner_pick = QPushButton(QCoreApplication.translate("SystemModeWidget", "Choose connector…"))
        self.b_inner_pick.clicked.connect(lambda: None)
        ib.addWidget(self.b_inner_pick)
        self.b_inner_box.hide()
        v.addWidget(self.b_inner_box)
        self.b_ports.currentCellChanged.connect(
            lambda *_: self._update_port_preview())
        row = QHBoxLayout()
        b_add = QPushButton(QCoreApplication.translate("SystemModeWidget", "+ Port"))
        b_add.clicked.connect(self.add_port_to_selection)
        b_del = QPushButton(QCoreApplication.translate("SystemModeWidget", "Remove port"))
        b_del.clicked.connect(self._remove_port)
        row.addWidget(b_add)
        row.addWidget(b_del)
        v.addLayout(row)
        self.b_open = QPushButton()
        self.b_open.clicked.connect(self.open_selected)
        v.addWidget(self.b_open)
        for wdg in (self.b_ref, self.b_name):
            wdg.editingFinished.connect(self._apply_block)
        self.b_size.activated.connect(self._apply_block)
        self.b_size.lineEdit().editingFinished.connect(self._apply_block)
        for sp in (self.b_w, self.b_h):
            sp.editingFinished.connect(self._apply_block)
        self.props.addWidget(bw)

        # 2: cable
        lw = QWidget()
        v = QVBoxLayout(lw)
        self.l_title = QLabel()
        self.l_title.setWordWrap(True)
        v.addWidget(self.l_title)
        f = QFormLayout()
        self.l_ref = QLineEdit()
        self.l_part = QPushButton()
        self.l_part.setToolTip(QCoreApplication.translate("SystemModeWidget", "Choose the cable from the libraries "
                                       "(also with right click on the cable)"))
        self.l_part.clicked.connect(lambda: self.assign_cable())
        self.l_len = QDoubleSpinBox()
        self.l_len.setRange(0, 100000)
        self.l_len.setDecimals(2)
        self.l_len.setSuffix(" m")
        self.l_len.setSpecialValueText(QCoreApplication.translate("SystemModeWidget", "not set"))
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Reference"), self.l_ref)
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Cable"), self.l_part)
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Length"), self.l_len)
        self.l_od = QDoubleSpinBox()
        self.l_od.setRange(0, 200)
        self.l_od.setDecimals(1)
        self.l_od.setSuffix(" mm")
        self.l_od.setSpecialValueText(QCoreApplication.translate("SystemModeWidget", "not set"))
        self.l_od.setToolTip(QCoreApplication.translate("SystemModeWidget", "Outer diameter of the cable: it is "
                                     "drawn to scale with it and "
                                     "checked against the clamping range "
                                     "of the glands it goes through."))
        f.addRow(QCoreApplication.translate("SystemModeWidget", "Outer Ø"), self.l_od)
        v.addLayout(f)
        self.l_asm = QLabel()
        self.l_asm.setWordWrap(True)
        v.addWidget(self.l_asm)
        self.l_open = QPushButton(QCoreApplication.translate("SystemModeWidget", "Open cable assembly ▸"))
        self.l_open.clicked.connect(self.open_selected)
        v.addWidget(self.l_open)
        v.addStretch(1)
        self.l_ref.editingFinished.connect(self._apply_link)
        self.l_len.editingFinished.connect(self._apply_link)
        self.l_od.editingFinished.connect(self._apply_link)
        self.props.addWidget(lw)
        return self.props

    # ----- proyecto ---------------------------------------------------
    def _show_props(self, obj) -> None:
        self._loading = True
        try:
            if isinstance(obj, SystemBlock):
                self._load_block(obj)
                self.props.setCurrentIndex(1)
            elif isinstance(obj, SystemLink):
                self._load_link(obj)
                self.props.setCurrentIndex(2)
            else:
                self._load_summary()
                self.props.setCurrentIndex(0)
        finally:
            self._loading = False
        self._sel = obj

    def _load_summary(self) -> None:
        d = self.design
        n_enc = sum(1 for b in d.blocks if b.kind == BLOCK_ENCLOSURE)
        n_dev = len(d.blocks) - n_enc
        total = sum(ln.length_mm for ln in d.links) / 1000
        self.summary.setText(
            "<b>" + QCoreApplication.translate("SystemModeWidget", "System") + "</b><br>"
            + QCoreApplication.translate("SystemModeWidget", "{0} enclosures · {1} devices · {2} cables ({3:.1f} m)")
            .format(n_enc, n_dev, len(d.links), total)
            + "<br><br>" + QCoreApplication.translate("SystemModeWidget", "Select a block or a cable."))

    def _load_block(self, b: SystemBlock) -> None:
        enc = b.kind == BLOCK_ENCLOSURE
        title = (QCoreApplication.translate("SystemModeWidget", "Enclosure / panel") if enc
                 else QCoreApplication.translate("SystemModeWidget", "Cable end") if b.kind == BLOCK_FREE
                 else QCoreApplication.translate("SystemModeWidget", "Inline joint") if b.kind == BLOCK_INLINE
                 else QCoreApplication.translate("SystemModeWidget", "Field device"))
        self.b_title.setText("<b>" + title + "</b>")
        self.b_ref.setText(b.ref)
        self.b_name.setText(b.name)
        self.b_size.clear()
        if enc:
            self.b_size_label.setText(QCoreApplication.translate("SystemModeWidget", "Enclosure"))
            self.b_size.addItem(QCoreApplication.translate("SystemModeWidget", "Custom size / no enclosure"), "")
            for key, label, *_ in panel_presets():
                self.b_size.addItem(
                    QCoreApplication.translate("presets", label), key)
            i = self.b_size.findData(b.part_number)
            if i >= 0:
                self.b_size.setCurrentIndex(i)
            else:
                self.b_size.setEditText(b.part_number)
        else:
            self.b_size_label.setText(QCoreApplication.translate("SystemModeWidget", "Part number"))
            for d in all_devices():
                self.b_size.addItem(d.part_number, d.part_number)
            self.b_size.setEditText(b.part_number)
        self.b_w.setValue(b.w)
        self.b_h.setValue(b.h)
        # una caja con plancha o de un tipo conocido ya tiene sus medidas
        known = real_size(self.project, b) is not None or (
            b.kind == BLOCK_DEVICE
            and find_device(b.part_number) is not None)
        for sp in (self.b_w, self.b_h):
            sp.setEnabled(not known)
            sp.setToolTip(QCoreApplication.translate("SystemModeWidget", "Real size: it comes from the library "
                                  "or from its panel") if known else "")
        self.b_open.setVisible(enc)
        self.b_open.setText(QCoreApplication.translate("SystemModeWidget", "Open panel of {0} ▸").format(b.ref))
        self._load_ports(b)

    def _port_kinds(self):
        return ((QCoreApplication.translate("SystemModeWidget", "Cable gland"), PORT_GLAND),
                (QCoreApplication.translate("SystemModeWidget", "Bulkhead connector"), PORT_BULKHEAD),
                (QCoreApplication.translate("SystemModeWidget", "Device connector"), PORT_CONNECTOR))

    def _port_caption(self, p) -> str:
        kind = dict((v, k) for k, v in self._port_kinds()).get(p.kind, "")
        pn = "" if is_placeholder(p.part_number) else p.part_number
        return " · ".join(x for x in (p.name, kind, pn) if x)

    def _load_ports(self, b: SystemBlock) -> None:
        self._ports_block = b
        t = self.b_ports
        keep = t.currentRow()
        t.blockSignals(True)
        t.setRowCount(len(b.ports))
        for r, p in enumerate(b.ports):
            t.setItem(r, 0, QTableWidgetItem(self._port_caption(p)))
        if b.ports:
            t.setCurrentCell(min(max(keep, 0), len(b.ports) - 1), 0)
        t.blockSignals(False)
        # alto justo para sus filas (hasta 5; luego se desplaza)
        rows = min(max(len(b.ports), 1), 5)
        t.setFixedHeight(rows * t.verticalHeader().defaultSectionSize()
                         + 2 * t.frameWidth())
        self._update_port_preview()

    def port_field(self, name: str):
        """El control de un dato del puerto elegido: "name", "kind",
        "part_number", "mate" o "side"."""
        return getattr(self, "_port_fields", {}).get(name)

    def _fill_port_form(self, b, p) -> None:
        """Los datos del puerto elegido, uno debajo del otro."""
        f = self.b_port_rows
        while f.rowCount():
            f.removeRow(0)
        self._port_fields = {}
        if p is None:
            self.b_port_form.hide()
            return
        self.b_port_form.show()
        row = self.b_ports.currentRow()
        name = QLineEdit(p.name)

        def renamed(p=p, w=name, row=row):
            self._set_port(p, name=w.text().strip())
            it = self.b_ports.item(row, 0)
            if it is not None:
                it.setText(self._port_caption(p))
        name.editingFinished.connect(renamed)
        kc = QComboBox()
        for label, val in self._port_kinds():
            kc.addItem(label, val)
        kc.setCurrentIndex(max(0, kc.findData(p.kind)))
        kc.currentIndexChanged.connect(
            lambda _=0, p=p, w=kc: self._set_port(p, kind=w.currentData()))
        if p.kind == PORT_GLAND:
            pc = QComboBox()
            pc.setEditable(True)
            self._fill_glands(pc)
            pc.setEditText(p.part_number)
            pc.activated.connect(
                lambda _=0, p=p, w=pc: self._set_port(
                    p, part_number=w.currentText().strip()))
            pc.lineEdit().editingFinished.connect(
                lambda p=p, w=pc: self._set_port(
                    p, part_number=self.combo_pn(w)))
        else:
            pc = self._connector_button(b, p, "part_number")
        mate = self._connector_button(b, p, "mate")
        side_labels = {"left": QCoreApplication.translate("SystemModeWidget", "Left"), "right": QCoreApplication.translate("SystemModeWidget", "Right"),
                       "top": QCoreApplication.translate("SystemModeWidget", "Top"), "bottom": QCoreApplication.translate("SystemModeWidget", "Bottom")}
        sc = QComboBox()
        for side in SIDES:
            sc.addItem(side_labels[side], side)
        sc.setCurrentIndex(max(0, sc.findData(p.side)))
        sc.currentIndexChanged.connect(
            lambda _=0, p=p, w=sc: self._set_port(p, side=w.currentData()))
        for key, label, w in (("name", QCoreApplication.translate("SystemModeWidget", "Name"), name),
                              ("kind", QCoreApplication.translate("SystemModeWidget", "Type"), kc),
                              ("part_number", QCoreApplication.translate("SystemModeWidget", "On the block"), pc),
                              ("mate", QCoreApplication.translate("SystemModeWidget", "Cable gets"), mate),
                              ("side", QCoreApplication.translate("SystemModeWidget", "Side"), sc)):
            self._port_fields[key] = w
            f.addRow(label, w)

    def _connector_button(self, b: SystemBlock, p, field: str):
        """Botón con el dibujo y el PN del conector: abre el selector
        visual (en vez de una lista desplegable)."""
        pn = getattr(p, field) or ""
        btn = QPushButton()
        btn.setStyleSheet("text-align: left; padding: 2px 6px;")
        btn.setIconSize(QSize(44, 20))
        if pn:
            ph = is_placeholder(pn)
            btn.setIcon(QIcon(side_pixmap(spec_for(pn), pn, 44, 20,
                                          placeholder=ph)))
            btn.setText(QCoreApplication.translate("SystemModeWidget", "auxiliary") if ph else pn)
        else:
            btn.setText(QCoreApplication.translate("SystemModeWidget", "loose conductors") if p.kind == PORT_GLAND
                        else "—")
        if b.kind == BLOCK_FREE and field == "mate":
            btn.setEnabled(False)          # el extremo no tiene equipo
            btn.setText("")
            return btn
        if b.kind == BLOCK_INLINE:
            # cada lado de la unión se elige por el conector de su cable
            target = p if field == "mate" else next(
                (q for q in b.ports if q is not p), p)
        else:
            target = p
        btn.setToolTip(QCoreApplication.translate("SystemModeWidget", "Click to choose the connector"))

        def pick(_=False, b=b, target=target, field=field):
            if b.kind == BLOCK_INLINE or field != "mate" \
                    or target.kind == PORT_GLAND:
                self.change_connector(b, target)
                return
            # el del cable que llega a un equipo
            pn = self.ask_connector(
                target.mate, QCoreApplication.translate("SystemModeWidget", "Connector of the cable at {0}:{1}")
                .format(b.ref, target.name), target.part_number,
                place="cable")
            if pn is not None and pn != target.mate:
                self._set_port(target, mate=pn)
                self.scene.rebuild()
                self.scene.select_object(b.id)
        btn.clicked.connect(pick)
        return btn

    def _update_port_preview(self) -> None:
        """Dibujo del puerto elegido en la tabla, con el nombre de cada
        conector."""
        b = getattr(self, "_ports_block", None)
        r = self.b_ports.currentRow()
        if not isinstance(b, SystemBlock) or not (0 <= r < len(b.ports)):
            self.b_preview.clear()
            self.b_preview_text.clear()
            self.b_inner_box.hide()
            self.b_shell_box.hide()
            self._fill_port_form(None, None)
            return
        port = b.ports[r]
        self._fill_port_form(b, port)
        self._show_inner_connector(b, port)
        self._show_port_shell(port)
        ratio = self.devicePixelRatioF() or 1.0
        if port.kind == PORT_GLAND:
            pm = gland_pixmap(port.part_number, gland_family(
                port.part_number), 120, 64)
            rng = gland_range(port.part_number)
            txt = port.part_number + (
                " · " + QCoreApplication.translate("SystemModeWidget", "Clamps cables of {0}–{1} mm").format(
                    f"{rng[0]:g}", f"{rng[1]:g}") if rng else "")
        else:
            dpn, cpn = port.part_number, cable_pn(port)
            used = bool(self.design.links_at(b.id, port.id))
            pm = mated_pixmap(spec_for(dpn), dpn, spec_for(cpn),
                              cpn if used or port.mate else "",
                              280, 70, ratio, shell=shell_of(port),
                              dev_placeholder=is_placeholder(dpn) or not dpn,
                              cab_placeholder=is_placeholder(cpn) or not cpn)
            lines = []
            for label, pn in ((QCoreApplication.translate("SystemModeWidget", "On the block"), dpn),
                              (QCoreApplication.translate("SystemModeWidget", "Cable gets"), cpn)):
                part = None
                try:
                    part = self.find_part(pn)
                except Exception:
                    pass
                desc = getattr(part, "description", "") if part else ""
                lines.append(f"<b>{label}:</b> {pn}"
                             + (f" — {desc}" if desc else ""))
            txt = "<br>".join(lines)
        self.b_preview.setPixmap(pm)
        self.b_preview_text.setText(txt)

    # ----- backshell del conector del cable ---------------------------
    def _find_shell(self, pn: str):
        return next((x for lib in self.libraries()
                     for x in [lib.find_backshell(pn)] if x), None)

    def _current_port(self):
        b = getattr(self, "_ports_block", None)
        r = self.b_ports.currentRow()
        if isinstance(b, SystemBlock) and 0 <= r < len(b.ports):
            return b.ports[r]
        return None

    def _set_shell_button(self, btn: QPushButton, pn: str) -> None:
        from .librarypanel import thumbnail
        part = next((x for lib in self.libraries()
                     for x in [lib.find_backshell(pn)] if x), None) \
            if pn else None
        btn.setIcon(QIcon())
        if part is None:
            btn.setText(pn or QCoreApplication.translate("SystemModeWidget", "None"))
            return
        btn.setText(f"{part.part_number} · {part.angle}°")
        btn.setIcon(QIcon(thumbnail(part, "backshell", 32,
                                    btn.devicePixelRatioF() or 1.0)))
        btn.setIconSize(QSize(32, 32))
        btn.setToolTip(part.description)

    def _show_port_shell(self, port) -> None:
        """Botones del backshell y del codo, si el conector del cable lleva
        alguno."""
        libs = self.libraries()
        pn = cable_connector_pn(port)
        ok = backshells_for(pn, libs) if pn and not is_placeholder(pn) \
            else []
        show = bool(ok or port.backshell)
        self.b_shell_box.setVisible(show)
        if not show:
            return
        self._set_shell_button(self.b_shell_btn, port.backshell)
        elbows = adapters_for(port.backshell, libs) if port.backshell else []
        lay = self.b_shell_box.layout()
        lay.setRowVisible(self.b_elbow_btn,
                          bool(elbows or port.backshell_adapter))
        self._set_shell_button(self.b_elbow_btn, port.backshell_adapter)

    def _pick_port_shell(self, compatible, others, current, title):
        """Selector visual; el PN elegido ("" = ninguno) o None."""
        from .backshellpicker import BackshellPickerDialog
        libs = self.libraries()
        dlg = BackshellPickerDialog(
            compatible, current, self, title, others,
            lambda pn: connectors_for_backshell(pn, libs))
        return dlg.choice() if dlg.exec() == QDialog.Accepted else None

    def _choose_port_shell(self, adapter: bool = False) -> None:
        port = self._current_port()
        if port is None:
            return
        libs = self.libraries()
        every = [x for lib in libs for x in getattr(lib, "backshells", [])
                 if x.is_adapter == adapter]
        if adapter:
            pn = self._pick_port_shell(
                adapters_for(port.backshell, libs) if port.backshell else [],
                every, port.backshell_adapter,
                QCoreApplication.translate("SystemModeWidget", "Backshell adapter of {0}").format(port.name))
        else:
            pn = self._pick_port_shell(
                backshells_for(cable_connector_pn(port), libs), every,
                port.backshell,
                QCoreApplication.translate("SystemModeWidget", "Backshell of {0}").format(port.name))
        if pn is None:
            return
        if adapter:
            port.backshell_adapter = pn
        else:
            port.backshell = pn
            takes = [x.part_number for x in adapters_for(pn, libs)]
            if not pn or port.backshell_adapter not in takes:
                port.backshell_adapter = ""
        self.scene.refresh_all()
        self._on_changed()
        self._update_port_preview()

    def _show_inner_connector(self, b: SystemBlock, port) -> None:
        """Campo del conector crimpado adentro, solo para un prensaestopas
        de una caja (se arma de nuevo por puerto: el buscador del combo
        queda atado a él)."""
        if self.b_inner is not None:
            self.b_inner.hide()
            self.b_inner.deleteLater()
            self.b_inner = None
        if port.kind != PORT_GLAND or b.kind != BLOCK_ENCLOSURE:
            self.b_inner_box.hide()
            return
        cb = QComboBox()
        cb.setEditable(True)
        self.fill_connectors(
            cb, self.list_connectors(),
            on_pick=lambda pn, p=port: self._set_inner(p, pn))
        cb.setEditText(port.mate)
        cb.lineEdit().setPlaceholderText(QCoreApplication.translate("SystemModeWidget", "loose conductors"))
        cb.setToolTip(QCoreApplication.translate("SystemModeWidget", 
            "Connector crimped on the cable inside the enclosure "
            "(empty = loose conductors landed on terminals)"))
        cb.activated.connect(
            lambda _=0, p=port, w=cb: self._set_inner(p, w.currentText().strip()))
        cb.lineEdit().editingFinished.connect(
            lambda p=port, w=cb: self._set_inner(p, self.combo_pn(w)))
        self.b_inner = cb
        self.b_inner_box.layout().addWidget(cb)
        # el mismo selector con dibujos del menú del puerto
        self.b_inner_pick.clicked.disconnect()
        self.b_inner_pick.clicked.connect(
            lambda _=False, blk=b, p=port: self.change_connector(blk, p))
        self.b_inner_box.show()

    def _set_inner(self, port, pn: str) -> None:
        if self._loading or pn == port.mate:
            return
        self._set_port(port, mate=pn)
        b = getattr(self, "_ports_block", None)
        if isinstance(b, SystemBlock):
            r = self.b_ports.currentRow()
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
            if 0 <= r < self.b_ports.rowCount():
                self.b_ports.setCurrentCell(r, 0)
        self.status.emit(
            QCoreApplication.translate("SystemModeWidget", "{0}: the cable gets {1} inside the enclosure").format(
                port.name, pn) if pn else
            QCoreApplication.translate("SystemModeWidget", "{0}: loose conductors inside the enclosure").format(
                port.name))

    def fill_connectors(self, combo: QComboBox, parts,
                         on_pick=None) -> None:
        """Conectores con su dibujo (visto de lado, como se ve en el
        esquema) y un buscador: al escribir se filtra por número de parte,
        nombre, categoría o fabricante."""
        combo.setIconSize(QSize(44, 20))
        combo.addItem("")
        cache = self.__dict__.setdefault("_side_icons", {})
        search = QStandardItemModel(combo)
        combo._search_keys = keys = {}
        # el auxiliar primero: es el punto de partida
        for c in sorted(parts, key=lambda c: (not is_placeholder(
                c.part_number), c.category, c.part_number)):
            pn = c.part_number
            icon = cache.get(pn)
            if icon is None:
                icon = cache[pn] = QIcon(side_pixmap(
                    face_of(c), pn, 44, 20, placeholder=is_placeholder(pn)))
            combo.addItem(icon, pn)
            tip = " · ".join(t for t in (c.description, c.category,
                                         c.manufacturer) if t)
            combo.setItemData(combo.count() - 1, tip, Qt.ToolTipRole)
            it = QStandardItem(icon, f"{pn} — {c.description}"
                               if c.description else pn)
            it.setData(pn, Qt.UserRole)
            # se busca también por categoría y fabricante
            it.setData(f"{pn} {c.description} {c.category} "
                       f"{c.manufacturer}", Qt.UserRole + 1)
            keys[it.text()] = pn
            it.setToolTip(tip)
            search.appendRow(it)
        # filtro por palabras, en cualquier orden («han hembra», «dt 4»)
        proxy = QSortFilterProxyModel(combo)
        proxy.setSourceModel(search)
        proxy.setFilterRole(Qt.UserRole + 1)
        proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        comp = QCompleter(proxy, combo)
        comp.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setMaxVisibleItems(14)
        pop = comp.popup()
        pop.setIconSize(QSize(44, 20))
        pop.setMinimumWidth(460)
        combo.setCompleter(comp)
        comp.popup().setIconSize(QSize(44, 20))
        le = combo.lineEdit()
        if le is not None:
            le.setPlaceholderText(QCoreApplication.translate("SystemModeWidget", "Search by part number or name…"))

            def typed(text, proxy=proxy, comp=comp):
                words = text.split()
                proxy.setFilterRegularExpression(QRegularExpression(
                    "".join(f"(?=.*(?<![\\w]){re.escape(w)})"
                            for w in words) + ".*",
                    QRegularExpression.CaseInsensitiveOption))
                if words and proxy.rowCount():
                    comp.complete()
                else:
                    comp.popup().hide()
            le.textEdited.connect(typed)

        def picked(index, combo=combo):
            pn = index.data(Qt.UserRole)
            if not pn:
                return
            # el completador escribe su clave: se cambia por el PN después
            QTimer.singleShot(0, lambda: (combo.setEditText(pn),
                                          on_pick(pn) if on_pick else None))
        comp.activated[QModelIndex].connect(picked)

    @staticmethod
    def combo_pn(combo: QComboBox) -> str:
        """Número de parte escrito en el combo (si quedó el texto de
        búsqueda del completador, el PN que le corresponde)."""
        t = combo.currentText().strip()
        return getattr(combo, "_search_keys", {}).get(t, t)

    def _fill_glands(self, combo: QComboBox) -> None:
        """Prensaestopas agrupados por tipo de rosca, con su rango de
        sujeción del cable y su dibujo a escala."""
        titles = {"PG": QCoreApplication.translate("SystemModeWidget", "PG thread (DIN 40430)"),
                  "M": QCoreApplication.translate("SystemModeWidget", "Metric thread (EN 62444)"),
                  "NPT": QCoreApplication.translate("SystemModeWidget", "NPT thread (conduit)")}
        combo.setIconSize(QSize(30, 22))
        model = combo.model()
        for fam, sizes in GLAND_TYPES.items():
            combo.addItem("— " + titles.get(fam, fam) + " —")
            if isinstance(model, QStandardItemModel):
                model.item(combo.count() - 1).setEnabled(False)
            for name, lo, hi in sizes:
                combo.addItem(QIcon(gland_pixmap(name, fam)), name)
                combo.setItemData(
                    combo.count() - 1,
                    QCoreApplication.translate("SystemModeWidget", "Clamps cables of {0}–{1} mm").format(
                        f"{lo:g}", f"{hi:g}"), Qt.ToolTipRole)

    def _set_port(self, port, **kw) -> None:
        if self._loading:
            return
        if port.kind != PORT_GLAND and kw.get("part_number") == "":
            kw["part_number"] = PLACEHOLDER_PN
        changed_kind = "kind" in kw and kw["kind"] != port.kind
        old_pn, old_mate = port.part_number, port.mate
        for k, v in kw.items():
            if v is not None and (v or k in ("part_number", "mate")):
                setattr(port, k, v)
        if changed_kind:
            port.part_number = ("PG13.5" if port.kind == PORT_GLAND
                                else PLACEHOLDER_PN)
            port.mate = ""
        # en un extremo al aire no hay equipo: el conector es el del cable
        owner = next((b for b in self.design.blocks if port in b.ports), None)
        if owner is not None and "side" in kw and straighten_inline(
                owner, port):
            changed_kind = True          # recarga la tabla con el otro lado
        if owner is not None and owner.kind == BLOCK_INLINE \
                and len(owner.ports) == 2:
            # cada lado de la unión: el conector de su cable (mate) es el
            # que tiene enfrente el otro lado (part_number)
            other = owner.ports[1] if port is owner.ports[0] \
                else owner.ports[0]
            if "mate" in kw:
                other.part_number = port.mate
            if "part_number" in kw:
                other.mate = port.part_number
            changed_kind = True
        elif owner is not None and owner.kind == BLOCK_FREE:
            port.mate = ""
        # al cambiar el conector del bloque se propone su pareja
        elif "part_number" in kw and port.kind != PORT_GLAND \
                and port.part_number != old_pn \
                and (not old_mate
                     or old_mate == suggest_mate(old_pn, self.find_mates)):
            port.mate = suggest_mate(port.part_number, self.find_mates)
            changed_kind = True          # recarga la tabla para mostrarla
        # el conector del puerto define los hilos del cable que llega
        self.scene.refresh_all()
        self._on_changed()
        if changed_kind and isinstance(self._sel, SystemBlock):
            self._loading = True
            try:
                self._load_ports(self._sel)
            finally:
                self._loading = False

    def _apply_block(self, *_) -> None:
        b = self._sel
        if self._loading or not isinstance(b, SystemBlock):
            return
        b.ref = self.b_ref.text().strip() or b.ref
        b.name = self.b_name.text().strip()
        old_pn = b.part_number
        if b.kind == BLOCK_ENCLOSURE:
            b.part_number = (self.b_size.currentData()
                             if self.b_size.currentText()
                             == self.b_size.itemText(
                                 self.b_size.currentIndex())
                             else self.b_size.currentText().strip()) or ""
        else:
            b.part_number = self.b_size.currentText().strip()
        if self.b_w.isEnabled():
            b.w, b.h = self.b_w.value(), self.b_h.value()
        size = enclosure_block_size(b.part_number) \
            if b.kind == BLOCK_ENCLOSURE and b.part_number != old_pn else None
        if size:
            # otro tipo de gabinete: el bloque toma su tamaño a escala
            resize_block(self.design, b, *size)
            self._loading = True
            try:
                self.b_w.setValue(b.w)
                self.b_h.setValue(b.h)
            finally:
                self._loading = False
        dev = find_device(b.part_number) \
            if b.kind == BLOCK_DEVICE and b.part_number != old_pn else None
        if dev is not None:
            apply_device(self.design, b, dev, self.find_mates)
            self._loading = True
            try:
                self._load_block(b)
            finally:
                self._loading = False
        enc = find_enclosure(b.part_number) \
            if b.kind == BLOCK_ENCLOSURE and b.part_number != old_pn else None
        if enc is not None:
            # sus salidas de cable, donde las define la librería
            apply_enclosure(self.design, b, enc)
            self._loading = True
            try:
                self._load_ports(b)
            finally:
                self._loading = False
        self.scene.refresh_all()
        self._on_changed()

    def _load_link(self, ln: SystemLink) -> None:
        self.l_title.setText(f"<b>{ln.ref}</b><br>{self.design.describe(ln)}")
        self.l_ref.setText(ln.ref)
        self.l_part.setText(
            (f"{ln.part_number} · {ln.cable_type}" if ln.cable_type
             else ln.part_number) + " …" if ln.part_number
            else QCoreApplication.translate("SystemModeWidget", "Not defined yet — assign…"))
        self.l_len.setValue(ln.length_mm / 1000.0)
        self.l_od.setSpecialValueText(QCoreApplication.translate("SystemModeWidget", "≈ {0} mm (estimated)").format(
            f"{estimated_od(ln):g}"))
        self.l_od.setValue(getattr(ln, "od_mm", 0.0))
        if ln.assembly:
            self.l_asm.setText(QCoreApplication.translate("SystemModeWidget", "Assembly: {0}").format(ln.assembly))
            self.l_open.setText(QCoreApplication.translate("SystemModeWidget", "Open cable assembly ▸"))
        else:
            self.l_asm.setText(QCoreApplication.translate("SystemModeWidget", 
                "No assembly yet: it is created with the cable and the "
                "connectors of each end when you open it."))
            self.l_open.setText(QCoreApplication.translate("SystemModeWidget", "Create and open assembly ▸"))

    def _apply_link(self, *_) -> None:
        ln = self._sel
        if self._loading or not isinstance(ln, SystemLink):
            return
        ln.ref = self.l_ref.text().strip() or ln.ref
        ln.length_mm = self.l_len.value() * 1000.0
        ln.od_mm = self.l_od.value()
        self.scene.refresh_all()
        self._on_changed()
        self._loading = True
        try:
            self._load_link(ln)
        finally:
            self._loading = False
