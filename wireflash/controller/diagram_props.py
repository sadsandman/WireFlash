"""Panel de propiedades del Diagrama.

Muestra y edita lo que esté seleccionado en la hoja: conector, cable,
hilo, empalme, cajetín o texto. Incluye los terminales que se ofrecen por
pin, el cable de origen de un hilo suelto y los campos generales del
proyecto.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QSize, Qt, QT_TRANSLATE_NOOP
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDockWidget,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from ..model import AWG_SIZES, Cable, Connector, Note, Splice, TextNote, Wire
from ..model import fields as _fields
from ..model.harness import WIRE_COLOR_CODES
from ..model.library import adapters_for, backshells_for

# etiquetas en el idioma fuente; se traducen al mostrarse (contexto MainWindow)
SIDE_LABELS = [(QT_TRANSLATE_NOOP("MainWindow", "Right"), "right"),
               (QT_TRANSLATE_NOOP("MainWindow", "Left"), "left"),
               (QT_TRANSLATE_NOOP("MainWindow", "Top"), "top"),
               (QT_TRANSLATE_NOOP("MainWindow", "Bottom"), "bottom")]
_SIDE_VALUES = [v for _, v in SIDE_LABELS]


def backshell_label(b) -> str:
    """«1011-227-0205 · 180° · Ø 6–10 mm · alivio de tracción»."""
    t = QCoreApplication.translate
    bits = [b.part_number, f"{b.angle}°"]
    if b.tubing_mm:
        bits.append(f"Ø {min(b.tubing_mm):g}–{max(b.tubing_mm):g} mm")
    if b.strain_relief:
        bits.append(t("MainWindow", "strain relief"))
    return " · ".join(bits)


def _all_backshells(libraries, adapters: bool) -> list:
    seen, out = set(), []
    for lib in libraries:
        for b in getattr(lib, "backshells", []):
            if b.is_adapter == adapters and b.part_number not in seen:
                seen.add(b.part_number)
                out.append(b)
    return out


class DiagramPropsMixin:
    """Panel de propiedades del Diagrama en MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    def _build_props_dock(self) -> None:
        self.props = QWidget()
        self.props_layout = QVBoxLayout(self.props)
        self.props_layout.setAlignment(Qt.AlignTop)
        self.show_properties(None)
        dock = QDockWidget(QCoreApplication.translate("MainWindow", "Properties"), self)
        dock.setWidget(self.props)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self._props_dock = dock

    # ----- propiedades -----------------------------------------------
    def _clear_props(self):
        while self.props_layout.count():
            w = self.props_layout.takeAt(0).widget()
            if w:
                w.hide()            # si no, se ve hasta que Qt lo borra
                w.deleteLater()

    def _form(self):
        wrap = QWidget(); form = QFormLayout(wrap)
        self.props_layout.addWidget(wrap)
        return form

    def show_properties(self, obj):
        self._clear_props()
        if obj is None:
            lbl = QLabel(QCoreApplication.translate("MainWindow", "No selection.\nSelect a connector, a "
                                 "cable or a wire."))
            lbl.setStyleSheet("color:#90a4ae;")
            self.props_layout.addWidget(lbl)
        elif isinstance(obj, Connector):
            self._props_connector(obj)
        elif isinstance(obj, Cable):
            self._props_cable(obj)
        elif isinstance(obj, Splice):
            self._props_splice(obj)
        elif isinstance(obj, Wire):
            self._props_wire(obj)
        elif isinstance(obj, Note):
            self._props_note(obj)
        elif isinstance(obj, TextNote):
            self._props_text(obj)

    def _terminal_options(self) -> list[str]:
        """PNs de terminales disponibles en todas las librerías cargadas."""
        seen: set[str] = set()
        result: list[str] = []
        for lib in self.libraries:
            for t in getattr(lib, "terminals", []):
                if t.part_number and t.part_number not in seen:
                    seen.add(t.part_number)
                    result.append(t.part_number)
        for lib in self.libraries:
            for conn in getattr(lib, "connectors", []):
                if conn.terminal and conn.terminal not in seen:
                    seen.add(conn.terminal)
                    result.append(conn.terminal)
        return sorted(result)

    def _connector_terminal_options(self, part_number: str,
                                    pin: str | None = None) -> list[str]:
        """Terminales compatibles para este conector (definidos en su entrada
        de librería), o los del grupo de contactos de ese pin. Si no tiene
        lista propia, devuelve todos los terminales de la librería."""
        for lib in self.libraries:
            part = lib.find_connector(part_number)
            if part is None:
                continue
            if pin is not None and hasattr(part, "terminals_for_pin"):
                own = part.terminals_for_pin(pin)
                if own:
                    return own
            if getattr(part, "compatible_terminals", []):
                return list(part.compatible_terminals)
        return self._terminal_options()

    def _terminal_descs(self) -> dict[str, str]:
        """Mapa PN de terminal -> descripción (de TerminalPart o del conector)."""
        desc: dict[str, str] = {}
        for lib in self.libraries:
            for t in getattr(lib, "terminals", []):
                if t.part_number and t.description and not desc.get(t.part_number):
                    desc[t.part_number] = t.description
            for conn in getattr(lib, "connectors", []):
                if conn.terminal and conn.terminal_desc and not desc.get(conn.terminal):
                    desc[conn.terminal] = conn.terminal_desc
        return desc

    def _terminal_choices(self, part_number: str,
                          pin: str | None = None) -> list[tuple[str, str]]:
        """Terminales válidos para este conector (o para ese pin) como (PN,
        etiqueta legible)."""
        desc = self._terminal_descs()
        out: list[tuple[str, str]] = []
        for pn in self._connector_terminal_options(part_number, pin):
            d = desc.get(pn, "")
            out.append((pn, f"{pn} — {d}" if d else pn))
        return out

    def _stock_cables(self) -> list[tuple[str, str]]:
        """Cables de stock como (part_number, etiqueta tipo) para el combo."""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for lib in self.libraries:
            for cp in sorted(lib.cables, key=lambda x: x.type_label()):
                if cp.part_number and cp.part_number not in seen:
                    seen.add(cp.part_number)
                    out.append((cp.part_number, f"{cp.type_label()} · {cp.part_number}"))
        for cab in self.harness.cables:
            if cab.part_number and cab.part_number not in seen:
                seen.add(cab.part_number)
                out.append((cab.part_number, f"{cab.type_label()} · {cab.part_number}"))
        return out

    def _source_cable_colors(self, pn: str) -> list[str]:
        """Códigos de color de conductor disponibles en el cable de origen."""
        for lib in self.libraries:
            cp = lib.find_cable(pn)
            if cp:
                return list(cp.conductor_colors)
        for cab in self.harness.cables:
            if cab.part_number == pn:
                return list(cab.conductor_colors)
        return []

    def _set_wire_source(self, w, combo):
        pn = combo.currentData()
        if pn:
            colors = self._source_cable_colors(pn)
            if colors and w.color not in colors:
                QMessageBox.warning(
                    self, QCoreApplication.translate("MainWindow", "Color not available"),
                    QCoreApplication.translate("MainWindow", "You cannot cut this jumper from the “{0}” "
                            "cable:\nit has no conductor of color {1}.\n\n"
                            "Available colors: {2}.")
                    .format(pn, w.color, ", ".join(colors)))
                idx = combo.findData(w.source_cable)
                combo.blockSignals(True)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
                combo.blockSignals(False)
                return
        w.source_cable = pn
        self.refresh_reports()

    def _find_library_part(self, kind, pn):
        for lib in self.libraries:
            part = lib.find_part(kind, pn)
            if part:
                return lib, part
        return None, None

    def _edit_in_library_row(self, kind, pn):
        wrap = QWidget(); row = QHBoxLayout(wrap); row.setContentsMargins(0, 0, 0, 0)
        lib, part = self._find_library_part(kind, pn)
        if part is None:
            lbl = QLabel(QCoreApplication.translate("MainWindow", "(not in a loaded library)"))
            lbl.setStyleSheet("color:#90a4ae;")
            row.addWidget(lbl)
        else:
            btn = QPushButton(QCoreApplication.translate("MainWindow", "Edit “{0}” in {1}…").format(pn, lib.name))
            btn.clicked.connect(lambda: self.edit_library_component(lib, part))
            row.addWidget(btn)
        return wrap

    # ----- backshell y adaptador del conector --------------------------
    def _shell_button(self, c, pn: str, choose) -> QPushButton:
        """Botón con la miniatura del backshell puesto; abre el selector."""
        from ..view.librarypanel import thumbnail
        part = next((b for lib in self.libraries
                     for b in [lib.find_backshell(pn)] if b), None) \
            if pn else None
        btn = QPushButton(backshell_label(part) if part is not None
                          else (pn or QCoreApplication.translate(
                              "MainWindow", "None")))
        if part is not None:
            btn.setIcon(QIcon(thumbnail(part, "backshell", 32,
                                        btn.devicePixelRatioF() or 1.0)))
            btn.setIconSize(QSize(32, 32))
        btn.setToolTip(QCoreApplication.translate("MainWindow", "Choose…"))
        btn.setStyleSheet("text-align:left; padding:3px 6px;")
        btn.clicked.connect(lambda: choose(c))
        return btn

    def _pick_shell(self, compatible, others, current: str, title: str):
        """Selector visual; devuelve el PN elegido ("" = ninguno) o None."""
        from ..model.library import connectors_for_backshell
        from ..view.backshellpicker import BackshellPickerDialog
        dlg = BackshellPickerDialog(
            compatible, current, self, title, others,
            lambda pn: connectors_for_backshell(pn, self.libraries))
        return dlg.choice() if dlg.exec() == QDialog.Accepted else None

    def _choose_backshell(self, c) -> None:
        pn = self._pick_shell(
            backshells_for(c.part_number, self.libraries),
            _all_backshells(self.libraries, False), c.backshell,
            QCoreApplication.translate("MainWindow", "Backshell of {0}").format(c.ref))
        if pn is not None:
            self._apply_backshell(c, pn)

    def _choose_adapter(self, c) -> None:
        pn = self._pick_shell(
            adapters_for(c.backshell, self.libraries) if c.backshell else [],
            _all_backshells(self.libraries, True), c.backshell_adapter,
            QCoreApplication.translate("MainWindow", "Backshell adapter of {0}").format(c.ref))
        if pn is not None:
            self._apply_adapter(c, pn)

    def _apply_backshell(self, c, pn: str) -> None:
        c.backshell = pn
        takes = [b.part_number for b in adapters_for(pn, self.libraries)]
        if not pn or c.backshell_adapter not in takes:
            c.backshell_adapter = ""
        self._shell_changed(c)

    def _apply_adapter(self, c, pn: str) -> None:
        c.backshell_adapter = pn
        self._shell_changed(c)

    def _shell_changed(self, c) -> None:
        # conector generado del sistema: el puerto queda igual
        system = getattr(getattr(self, "project", None), "system", None)
        if system is not None and (c.origin or "").startswith("port:"):
            _, port = system.port_by_tag(c.origin)
            if port is not None:
                port.backshell = c.backshell
                port.backshell_adapter = c.backshell_adapter
                c.origin_shell = f"{c.backshell}|{c.backshell_adapter}"
        item = self.scene.node_items.get(c.id)
        if item is not None and hasattr(item, "relayout"):
            item.relayout()
        self.scene.changed_model.emit()
        self.scene.update()
        self.show_properties(c)

    def _props_connector(self, c: Connector):
        self.props_layout.addWidget(QLabel(
            QCoreApplication.translate("MainWindow", "<b>Connector {0}</b>").format(c.ref)))
        form = self._form()
        ref = QLineEdit(c.ref)
        ref.editingFinished.connect(lambda: (setattr(c, "ref", ref.text()), self._repaint()))
        form.addRow(QCoreApplication.translate("MainWindow", "Reference"), ref)
        form.addRow(QCoreApplication.translate("MainWindow", "Part number"), QLabel(c.part_number or "—"))
        form.addRow(QCoreApplication.translate("MainWindow", "Manufacturer"), QLabel(c.manufacturer or "—"))
        form.addRow(QCoreApplication.translate("MainWindow", "Description"), QLabel(c.description or "—"))
        if c.location:
            form.addRow(QCoreApplication.translate("MainWindow", "Goes on"), QLabel(c.location))
        side = QComboBox()
        for label, val in SIDE_LABELS:
            side.addItem(QCoreApplication.translate("MainWindow", label), val)
        side.setCurrentIndex(_SIDE_VALUES.index(c.side) if c.side in _SIDE_VALUES else 0)
        side.currentIndexChanged.connect(lambda: self._set_side(c, side.currentData()))
        form.addRow(QCoreApplication.translate("MainWindow", "Cable exit side"), side)
        if c.terminal or c.terminal_desc:
            t_info = c.terminal
            if c.terminal_desc:
                t_info = f"{t_info}  ({c.terminal_desc})" if t_info else c.terminal_desc
            lbl = QLabel(t_info)
            lbl.setStyleSheet("color:#90a4ae;")
            form.addRow(QCoreApplication.translate("MainWindow", "Terminal (library)"), lbl)
        if backshells_for(c.part_number, self.libraries) or c.backshell:
            form.addRow(QCoreApplication.translate("MainWindow", "Backshell"),
                        self._shell_button(c, c.backshell, self._choose_backshell))
            if c.backshell_adapter or (c.backshell and adapters_for(
                    c.backshell, self.libraries)):
                form.addRow(
                    QCoreApplication.translate("MainWindow", "Backshell adapter"),
                    self._shell_button(c, c.backshell_adapter,
                                       self._choose_adapter))
        form.addRow(QCoreApplication.translate("MainWindow", "Library"),
                    self._edit_in_library_row("connector", c.part_number))
        self._general_fields_rows(form, c)

        self.props_layout.addWidget(QLabel(
            QCoreApplication.translate("MainWindow", "<b>Pins</b>  (signal · terminal):")))
        inherit_lbl = (QCoreApplication.translate("MainWindow", "(inherits: {0})").format(c.terminal)
                       if c.terminal
                       else QCoreApplication.translate("MainWindow", "(inherits — connector without terminal)"))
        for pin in c.pins:
            wrap = QWidget(); row = QHBoxLayout(wrap); row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(QLabel(f"  {pin.number}"))
            sig_edit = QLineEdit(pin.name)
            sig_edit.setPlaceholderText(QCoreApplication.translate("MainWindow", "signal…"))
            sig_edit.editingFinished.connect(
                lambda e=sig_edit, p=pin: (setattr(p, "name", e.text()), self._repaint()))
            row.addWidget(sig_edit, 2)

            # selector restringido a la lista de la librería (sin texto libre)
            term_combo = QComboBox()
            term_combo.addItem(inherit_lbl, "")     # vacío = hereda del conector
            term_combo.addItem(QCoreApplication.translate("MainWindow", "No terminal"), "-")  # explícitamente sin terminal
            for pn, label in self._terminal_choices(c.part_number,
                                                    pin.number):
                term_combo.addItem(label, pn)
            cur = pin.terminal.strip()
            idx = term_combo.findData(cur)
            if idx < 0 and cur not in ("", "-"):
                # PN heredado de un proyecto previo que ya no está en la librería
                term_combo.addItem(
                    QCoreApplication.translate("MainWindow", "{0}  (not in library)").format(cur), cur)
                idx = term_combo.count() - 1
            term_combo.setCurrentIndex(max(idx, 0))
            term_combo.setToolTip(QCoreApplication.translate("MainWindow", 
                "Terminal for this pin (library options only).\n"
                "  inherits  →  uses the connector's default terminal\n"
                "  no terminal  →  this pin carries no contact\n"
                "  PN  →  specific terminal for this pin"
            ))

            def _update_terminal(idx, p=pin, combo=term_combo):
                p.terminal = (combo.currentData() or "").strip()
                self.refresh_reports()
                self._repaint()

            term_combo.activated.connect(_update_terminal)
            row.addWidget(term_combo, 2)
            self.props_layout.addWidget(wrap)

    def _props_cable(self, c: Cable):
        self.props_layout.addWidget(QLabel(
            QCoreApplication.translate("MainWindow", "<b>Cable {0}</b>").format(c.ref)))
        form = self._form()
        ref = QLineEdit(c.ref)
        ref.editingFinished.connect(lambda: (setattr(c, "ref", ref.text()), self._repaint()))
        form.addRow(QCoreApplication.translate("MainWindow", "Reference"), ref)
        form.addRow(QCoreApplication.translate("MainWindow", "Type"), QLabel(f"<b>{c.type_label()}</b>"))
        form.addRow(QCoreApplication.translate("MainWindow", "Part number"), QLabel(c.part_number or "—"))
        form.addRow(QCoreApplication.translate("MainWindow", "Manufacturer"), QLabel(c.manufacturer or "—"))
        form.addRow(QCoreApplication.translate("MainWindow", "Gauge"), QLabel(f"AWG {c.gauge}"))
        form.addRow(QCoreApplication.translate("MainWindow", "Conductors"), QLabel(
            ", ".join(f"{i+1}:{col}" for i, col in enumerate(c.conductor_colors))))
        length = QDoubleSpinBox(); length.setRange(0, 100000); length.setSuffix(" mm")
        length.setValue(c.length_mm)
        length.valueChanged.connect(lambda v: (setattr(c, "length_mm", v), self._repaint()))
        form.addRow(QCoreApplication.translate("MainWindow", "Length"), length)
        form.addRow(QCoreApplication.translate("MainWindow", "Library"),
                    self._edit_in_library_row("cable", c.part_number))
        self._general_fields_rows(form, c)

    def _general_fields_rows(self, form, comp) -> None:
        """Filas editables de los campos generales del proyecto (vacíos por
        defecto); el valor por instancia se guarda en ``comp.params``."""
        names = _fields.templates(self.project)
        if not names:
            return
        for name in names:
            edit = QLineEdit((comp.params or {}).get(name, ""))
            edit.setPlaceholderText("—")
            edit.editingFinished.connect(
                lambda e=edit, c=comp, n=name:
                self._set_general_field(c, n, e.text()))
            form.addRow(name, edit)

    def _set_general_field(self, comp, name: str, value: str) -> None:
        value = value.strip()
        params = comp.params or {}
        if value:
            params[name] = value
        else:
            params.pop(name, None)   # vacío = no se guarda (queda "sin valor")
        comp.params = params
        self.scene.changed_model.emit()   # dirty + reportes + undo
        self.scene.update()               # cajetines con esa columna

    def _props_note(self, n: Note):
        self.props_layout.addWidget(QLabel(
            QCoreApplication.translate("MainWindow", "<b>Title block: {0}</b>").format(n.title)))
        lbl = QLabel(QCoreApplication.translate("MainWindow", "Terminal↔connector table placeable on the "
                             "sheet (printed with the diagram)."))
        lbl.setStyleSheet("color:#90a4ae;"); lbl.setWordWrap(True)
        self.props_layout.addWidget(lbl)
        btn = QPushButton(QCoreApplication.translate("MainWindow", "Edit title block…"))
        btn.clicked.connect(lambda: self.edit_note(n))
        self.props_layout.addWidget(btn)
        self.props_layout.addStretch(1)

    def _props_text(self, t: TextNote):
        self.props_layout.addWidget(QLabel(QCoreApplication.translate("MainWindow", "<b>Free text</b>")))
        lbl = QLabel(QCoreApplication.translate("MainWindow", "Annotation placeable on the sheet (printed "
                             "with the diagram)."))
        lbl.setStyleSheet("color:#90a4ae;"); lbl.setWordWrap(True)
        self.props_layout.addWidget(lbl)
        btn = QPushButton(QCoreApplication.translate("MainWindow", "Edit text…"))
        btn.clicked.connect(lambda: self.edit_text_note(t))
        self.props_layout.addWidget(btn)
        self.props_layout.addStretch(1)

    def _props_splice(self, s: Splice):
        self.props_layout.addWidget(QLabel(
            QCoreApplication.translate("MainWindow", "<b>Splice {0}</b>").format(s.ref)))
        form = self._form()
        ref = QLineEdit(s.ref)
        ref.editingFinished.connect(
            lambda: (setattr(s, "ref", ref.text()), self._repaint()))
        form.addRow(QCoreApplication.translate("MainWindow", "Reference"), ref)
        label = QLineEdit(s.label)
        label.setPlaceholderText(QCoreApplication.translate("MainWindow", "e.g. soldered · heat-shrink"))
        label.editingFinished.connect(
            lambda: (setattr(s, "label", label.text()), self._repaint()))
        form.addRow(QCoreApplication.translate("MainWindow", "Detail"), label)
        wires = self.harness.wires_on_node(s.id)
        form.addRow(QCoreApplication.translate("MainWindow", "Joined wires"), QLabel(str(len(wires))))
        hint = QLabel(QCoreApplication.translate("MainWindow", "All wires reaching this point are electrically "
                              "joined. It is drawn in the Crimping view as "
                              "part of the splice zone."))
        hint.setStyleSheet("color:#90a4ae;"); hint.setWordWrap(True)
        self.props_layout.addWidget(hint)

    def _props_wire(self, w: Wire):
        self.props_layout.addWidget(QLabel(QCoreApplication.translate("MainWindow", "<b>Wire / connection</b>")))
        form = self._form()
        form.addRow(QCoreApplication.translate("MainWindow", "From"), QLabel(self.harness.endpoint_label(w.a)))
        form.addRow(QCoreApplication.translate("MainWindow", "To"), QLabel(self.harness.endpoint_label(w.b)))
        on_cable = w.a.kind == "cable" or w.b.kind == "cable"
        sig = QLineEdit(w.signal)
        sig.editingFinished.connect(lambda: (setattr(w, "signal", sig.text()), self.refresh_reports()))
        form.addRow(QCoreApplication.translate("MainWindow", "Signal"), sig)
        g, col = self.harness.wire_style(w)
        if on_cable:
            form.addRow("AWG", QLabel(
                QCoreApplication.translate("MainWindow", "{0}  (inherited from the cable)").format(g)))
            form.addRow(QCoreApplication.translate("MainWindow", "Color"), QLabel(
                QCoreApplication.translate("MainWindow", "{0}  (inherited from the cable)").format(col)))
        else:
            gauge = QComboBox(); gauge.addItems(AWG_SIZES); gauge.setCurrentText(w.gauge)
            gauge.currentTextChanged.connect(lambda v: (setattr(w, "gauge", v), self._refresh_styles()))
            form.addRow("AWG", gauge)
            color = QComboBox(); color.addItems(WIRE_COLOR_CODES); color.setCurrentText(w.color)
            color.currentTextChanged.connect(lambda v: (setattr(w, "color", v), self._refresh_styles()))
            form.addRow(QCoreApplication.translate("MainWindow", "Color"), color)
            length = QDoubleSpinBox(); length.setRange(0, 100000); length.setSuffix(" mm")
            length.setValue(w.length_mm)
            length.valueChanged.connect(lambda v: (setattr(w, "length_mm", v), self._repaint()))
            form.addRow(QCoreApplication.translate("MainWindow", "Length"), length)

            # ----- puenteo / cable de origen -----
            jumper = QCheckBox(QCoreApplication.translate("MainWindow", "Is a jumper (goes out and comes back)"))
            jumper.setChecked(w.is_jumper)
            form.addRow(QCoreApplication.translate("MainWindow", "Jumper"), jumper)
            extra = QDoubleSpinBox(); extra.setRange(0, 100000); extra.setSuffix(" mm")
            extra.setValue(w.extra_length_mm)
            extra.setToolTip(QCoreApplication.translate("MainWindow", "Extra wire to route the jumper "
                                     "(added to the BOM/cut list)"))
            extra.valueChanged.connect(lambda v: (setattr(w, "extra_length_mm", v), self._repaint()))
            form.addRow(QCoreApplication.translate("MainWindow", "Extra length"), extra)
            jumper.toggled.connect(
                lambda on: (setattr(w, "is_jumper", on),
                            extra.setEnabled(on), self._repaint()))
            extra.setEnabled(w.is_jumper)

            source = QComboBox()
            source.addItem(QCoreApplication.translate("MainWindow", "— loose (no source) —"), "")
            for pn, label in self._stock_cables():
                source.addItem(label, pn)
            if w.source_cable and source.findData(w.source_cable) < 0:
                source.addItem(w.source_cable, w.source_cable)
            source.setCurrentIndex(max(0, source.findData(w.source_cable)))
            source.setToolTip(QCoreApplication.translate("MainWindow", "Stock cable this wire is cut from "
                                      "(accumulated in the BOM)"))
            source.currentIndexChanged.connect(
                lambda: self._set_wire_source(w, source))
            form.addRow(QCoreApplication.translate("MainWindow", "Cut from cable"), source)

            cut = QLineEdit(w.cut_group)
            cut.setPlaceholderText(
                QCoreApplication.translate("MainWindow", "empty = same cut as the rest of that cable"))
            cut.setToolTip(QCoreApplication.translate("MainWindow", 
                "Conductors from the same source cable and same cut group "
                "count as ONE cut (the maximum). Leave empty if everything "
                "comes from the same cut; use labels (1, 2…) for separate "
                "cuts."))
            cut.editingFinished.connect(
                lambda: (setattr(w, "cut_group", cut.text().strip()),
                         self.refresh_reports()))
            form.addRow(QCoreApplication.translate("MainWindow", "Cut group"), cut)

    # ----- handlers ---------------------------------------------------
    def _set_side(self, c, side):
        c.side = side
        self.scene.relayout_connector(c.id)

    def _refresh_styles(self):
        self.scene.refresh_styles()
        self.refresh_reports()

    def _repaint(self):
        self.scene.update()
        self.refresh_reports()
