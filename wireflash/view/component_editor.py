"""Editor de componentes (conector o cable) para las librerías de archivos, con
su selector de terminales."""

from __future__ import annotations

import os
from PySide6.QtCore import Qt, QT_TRANSLATE_NOOP
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QAbstractItemView,
                               QHeaderView, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)
from ..model import fields
from ..model.harness import AWG_SIZES
from ..model.library import CablePart, ComponentLibrary, Part, TerminalPart
from ..model.terminals import (STUD_TERMS, TERM_BARE, TERM_BLADE, TERM_CONTACT,
                               TERM_FERRULE, TERM_FORK, TERM_PIN, TERM_RING)
from .footprint_editor import (STUD_SIZES, FootprintEditorWidget,
                               pick_image_file)
from .formwidgets import wrap_layout
from .interface_rules import InterfaceRulesDialog

# Campos fijos descriptivos que viven en la tabla de campos del editor:
# (atributo del modelo, etiqueta por defecto). El nombre es renombrable.
# Las etiquetas se traducen al mostrarse (contexto ComponentEditorDialog).
_FIELD_DEFS = [
    ("manufacturer", QT_TRANSLATE_NOOP("ComponentEditorDialog", "Manufacturer")),
    ("description", QT_TRANSLATE_NOOP("ComponentEditorDialog", "Description")),
]

# colores de aislante habituales de terminales (combo editable)
_TERM_COLORS = ["", "RD", "BU", "YE", "BK", "WH", "GY", "GN", "OR", "VT",
                "BN", "PK"]


class TerminalPickerDialog(QDialog):
    """Buscador para elegir terminales de la librería (multi-selección)."""

    def __init__(self, choices: list[tuple[str, str]],
                 preselected: set[str], parent=None, title: str = "",
                 hint: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title or self.tr("Select compatible terminals"))
        self.resize(440, 480)
        lay = QVBoxLayout(self)

        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Search by PN or description…"))
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)

        self.list = QListWidget()
        for pn, label in choices:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, pn)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if pn in preselected else Qt.Unchecked)
            self.list.addItem(it)
        lay.addWidget(self.list)

        hint = QLabel(hint or self.tr("Check the terminals valid for this "
                                      "connector."))
        hint.setStyleSheet("color:#90a4ae;")
        lay.addWidget(hint)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(needle) and needle not in it.text().lower())

    def selected(self) -> list[str]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out


class ComponentEditorDialog(QDialog):
    """Crea/edita un conector o un cable y lo guarda en su propio JSON."""

    def __init__(self, libraries: list[ComponentLibrary], parent=None,
                 component=None, edit_library: ComponentLibrary | None = None) -> None:
        super().__init__(parent)
        self.editing = component is not None and edit_library is not None
        self.setWindowTitle(self.tr("Edit component") if self.editing
                            else self.tr("New component"))
        self.libraries = libraries
        self.original = component
        self.edit_library = edit_library
        self.resize(460, 440)
        self.saved_library: ComponentLibrary | None = None
        self.saved_component = None

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.type_combo = QComboBox()
        self.type_combo.addItem(self.tr("Connector"), "connector")
        self.type_combo.addItem(self.tr("Cable"), "cable")
        self.type_combo.addItem(self.tr("Terminal"), "terminal")
        if component is not None:
            self.type_combo.setCurrentIndex(
                {"connector": 0, "cable": 1, "terminal": 2}[component.kind])
            self.type_combo.setEnabled(False)
        self.type_combo.currentIndexChanged.connect(self._update_visibility)
        form.addRow(self.tr("Type"), self.type_combo)

        self.lib_combo = QComboBox()
        for lib in libraries:
            self.lib_combo.addItem(lib.name, lib)
        if self.editing:
            idx = self.lib_combo.findData(edit_library)
            if idx >= 0:
                self.lib_combo.setCurrentIndex(idx)
            self.lib_combo.setEnabled(False)
        form.addRow(self.tr("Save to"), self.lib_combo)

        self.pn = QLineEdit(getattr(component, "part_number", "") if component else "")
        form.addRow(self.tr("Part number*"), self.pn)
        self.cat = QLineEdit(getattr(component, "category", "") if component else "General")
        self.cat.setPlaceholderText(
            self.tr('Use "/" for subcategories: Molex/MicroFit'))
        form.addRow(self.tr("Category"), self.cat)

        img_row = QHBoxLayout()
        self.image = QLineEdit(getattr(component, "image", "") if component else "")
        self.image.setPlaceholderText(self.tr("path to PNG/JPG (optional)"))
        ibtn = QPushButton(self.tr("Browse…")); ibtn.clicked.connect(self._pick_image)
        img_row.addWidget(self.image); img_row.addWidget(ibtn)
        form.addRow(self.tr("Image"), wrap_layout(img_row))

        # --- campos de conector ---
        color_row = QHBoxLayout()
        self.color = QLineEdit(getattr(component, "color", "#37474f")
                               if isinstance(component, Part) else "#37474f")
        cbtn = QPushButton(self.tr("Color…")); cbtn.clicked.connect(self._pick_color)
        color_row.addWidget(self.color); color_row.addWidget(cbtn)
        self.color_row_w = wrap_layout(color_row)
        self.color_label = QLabel(self.tr("Color"))
        form.addRow(self.color_label, self.color_row_w)
        self.pins = QLineEdit(
            " ".join(component.pins) if isinstance(component, Part) else "")
        self.pins.setPlaceholderText(
            self.tr('e.g. "1 2 3 4"  or a number like "8"'))
        self.pins_label = QLabel(self.tr("Pins"))
        form.addRow(self.pins_label, self.pins)
        # conectores pareja: los que se enchufan a éste (en ambos sentidos)
        self._mating: list[str] = list(
            getattr(component, "mating", []) if isinstance(component, Part)
            else [])
        mate_box = QVBoxLayout(); mate_box.setContentsMargins(0, 0, 0, 0)
        self.mate_view = QListWidget()
        self.mate_view.setMaximumHeight(56)
        self.mate_view.setToolTip(self.tr(
            "Connectors that plug into this one (e.g. DT04-4P ↔ DT06-4S, a "
            "CEE plug ↔ its socket). It is enough to declare it on one of "
            "the two: the pair is recognised both ways."))
        mate_box.addWidget(self.mate_view)
        mrow = QHBoxLayout()
        madd = QPushButton(self.tr("Add from library…"))
        madd.clicked.connect(self._pick_mates)
        mdel = QPushButton(self.tr("Remove"))
        mdel.clicked.connect(self._remove_mate)
        mrow.addWidget(madd); mrow.addWidget(mdel); mrow.addStretch(1)
        mate_box.addLayout(mrow)
        self.mate_w = wrap_layout(mate_box)
        self.mate_label = QLabel(self.tr("Extra mating"))
        self.mate_view.setToolTip(self.tr(
            "Special cases only: connectors that plug into this one although "
            "their interface is different. The usual ones come from the "
            "interface and the gender. It is enough to declare it on one of "
            "the two."))
        self._refresh_mate_view()

        # cara del conector: macho / hembra, forma y codificación (con esto
        # se dibuja como es en el modo Sistema)
        face_row = QHBoxLayout(); face_row.setContentsMargins(0, 0, 0, 0)
        self.gender = QComboBox()
        self.gender.addItem(self.tr("(auto)"), "")
        self.gender.addItem(self.tr("Male (pins)"), "male")
        self.gender.addItem(self.tr("Female (sockets)"), "female")
        self.gender.addItem(self.tr("Hermaphrodite"), "hermaphrodite")
        self.shape = QComboBox()
        self.shape.addItem(self.tr("(auto)"), "")
        self.shape.addItem(self.tr("Circular"), "circular")
        self.shape.addItem(self.tr("Rectangular"), "rect")
        self.coding = QLineEdit(getattr(component, "coding", "")
                                if isinstance(component, Part) else "")
        self.coding.setPlaceholderText(self.tr("coding: A, B, D, 6h…"))
        self.coding.setMaximumWidth(120)
        if isinstance(component, Part):
            self.gender.setCurrentIndex(
                max(0, self.gender.findData(component.gender)))
            self.shape.setCurrentIndex(
                max(0, self.shape.findData(component.shape)))
        face_row.addWidget(self.gender)
        face_row.addWidget(self.shape)
        face_row.addWidget(self.coding)
        self.face_w = wrap_layout(face_row)
        self.face_label = QLabel(self.tr("Face"))

        # interfaz: con ella y el género se sabe con qué se enchufa
        if_row = QVBoxLayout(); if_row.setContentsMargins(0, 0, 0, 0)
        if_top = QHBoxLayout(); if_top.setContentsMargins(0, 0, 0, 0)
        self.iface = QComboBox()
        self.iface.setEditable(True)
        self.iface.setInsertPolicy(QComboBox.NoInsert)
        known = sorted({c.interface for lib in libraries
                        for c in getattr(lib, "connectors", [])
                        if c.interface}, key=str.lower)
        self.iface.addItem("")
        self.iface.addItems(known)
        self.iface.setEditText(getattr(component, "interface", "")
                               if isinstance(component, Part) else "")
        self.iface.lineEdit().setPlaceholderText(
            self.tr("e.g. M12-A-4, DT-4, XLR-3"))
        self.iface.setToolTip(self.tr(
            "Normalised mating face. Connectors with the same interface and "
            "opposite gender plug together, from any library or maker "
            "(panel and cable ones alike)."))
        guess = QPushButton(self.tr("From part number"))
        guess.setToolTip(self.tr("Suggest the interface from the part "
                                 "number (M8/M12, 7/8\", Deutsch, AT, CEE, "
                                 "D-Sub…)"))
        guess.clicked.connect(self._guess_interface)
        rules = QPushButton(self.tr("Interface table…"))
        rules.setToolTip(self.tr("Exceptions: interfaces that are "
                                 "equivalent, or a female that accepts the "
                                 "male of another interface"))
        rules.clicked.connect(self._edit_rules)
        if_top.addWidget(self.iface, 1)
        if_top.addWidget(guess)
        if_top.addWidget(rules)
        if_row.addLayout(if_top)
        self.compat_info = QLabel()
        self.compat_info.setWordWrap(True)
        self.compat_info.setStyleSheet("color: palette(mid);")
        if_row.addWidget(self.compat_info)
        self.iface_w = wrap_layout(if_row)
        self.iface_label = QLabel(self.tr("Interface"))
        self._build_mating_tab(component)
        self.iface.editTextChanged.connect(self._refresh_compat_info)
        self.gender.currentIndexChanged.connect(self._refresh_compat_info)
        self.shape.currentIndexChanged.connect(self._refresh_preview)
        self.pn.textChanged.connect(self._refresh_compat_info)
        self.pn.textChanged.connect(self._refresh_auto_face)
        self.pins.textChanged.connect(self._refresh_preview)

        # --- campos de cable ---
        self.ctype = QLineEdit(getattr(component, "cable_type", "")
                               if isinstance(component, CablePart) else "")
        self.ctype.setPlaceholderText(
            self.tr("e.g. 4H 22AWG · 2+2AWG 120OHMS  (empty = auto)"))
        self.ctype_label = QLabel(self.tr("Type"))
        form.addRow(self.ctype_label, self.ctype)
        self.gauge = QLineEdit(getattr(component, "gauge", "22")
                               if isinstance(component, CablePart) else "22")
        self.gauge_label = QLabel(self.tr("AWG gauge"))
        form.addRow(self.gauge_label, self.gauge)
        self.conductors = QLineEdit(
            " ".join(component.conductor_colors)
            if isinstance(component, CablePart) else "")
        self.conductors.setPlaceholderText(
            self.tr("Color codes: RD BK WH GN …"))
        self.cond_label = QLabel(self.tr("Conductors"))
        form.addRow(self.cond_label, self.conductors)
        self.od = QDoubleSpinBox()
        self.od.setRange(0, 200)
        self.od.setDecimals(1)
        self.od.setSuffix(" mm")
        self.od.setSpecialValueText(self.tr("not set"))
        self.od.setValue(getattr(component, "od_mm", 0.0)
                         if isinstance(component, CablePart) else 0.0)
        self.od_label = QLabel(self.tr("Outer Ø"))
        form.addRow(self.od_label, self.od)
        self.core_od = QDoubleSpinBox()
        self.core_od.setRange(0, 50)
        self.core_od.setDecimals(2)
        self.core_od.setSingleStep(0.05)
        self.core_od.setSuffix(" mm")
        self.core_od.setSpecialValueText(self.tr("not set (by gauge)"))
        self.core_od.setValue(getattr(component, "core_od_mm", 0.0)
                              if isinstance(component, CablePart) else 0.0)
        self.core_od.setToolTip(self.tr(
            "Diameter of each conductor with its insulation, from the "
            "datasheet: it must fit the wire seals of the connectors."))
        self.core_od_label = QLabel(self.tr("Conductor Ø"))
        form.addRow(self.core_od_label, self.core_od)
        is_cab = isinstance(component, CablePart)
        self.shield = QComboBox()
        for label, val in ((self.tr("None"), ""), (self.tr("Foil"), "foil"),
                           (self.tr("Braid"), "braid"),
                           (self.tr("Foil + braid"), "foil+braid")):
            self.shield.addItem(label, val)
        self.shield.setCurrentIndex(max(0, self.shield.findData(
            component.shield if is_cab else "")))
        self.shield.setToolTip(self.tr(
            "Cable screen. Add an SH conductor for the drain wire or the "
            "braid pigtail if it is landed on a pin."))
        self.shield_label = QLabel(self.tr("Shield"))
        form.addRow(self.shield_label, self.shield)
        self.twist = QComboBox()
        for label, val in ((self.tr("Not twisted"), 0),
                           (self.tr("Twisted pairs"), 2),
                           (self.tr("Twisted triples"), 3),
                           (self.tr("Star quad"), 4)):
            self.twist.addItem(label, val)
        self.twist.setCurrentIndex(max(0, self.twist.findData(
            component.twist if is_cab else 0)))
        self.twist.setToolTip(self.tr(
            "Conductors are twisted in order: 1-2, 3-4… (SH is not counted)"))
        self.twist_label = QLabel(self.tr("Twisting"))
        form.addRow(self.twist_label, self.twist)

        # --- campos de terminal ---
        self.orient = QComboBox()
        self.orient.addItem(self.tr("Horizontal (⟷)"), "h")
        self.orient.addItem(self.tr("Vertical (↕)"), "v")
        if isinstance(component, TerminalPart):
            self.orient.setCurrentIndex(0 if component.orientation == "h" else 1)
        self.orient_label = QLabel(self.tr("Orientation"))
        form.addRow(self.orient_label, self.orient)
        self.elec_box = self._build_electrical_box(
            component if isinstance(component, TerminalPart) else None)

        # --- tabla de campos (estilo KiCad): nombre + valor editables ---
        # Filas fijas (SKU/Fabricante/Descripción): se puede renombrar su nombre
        # (se recuerda en field_labels) y editar su valor. Botón «+ Fila» agrega
        # parámetros personalizados. PN* y Categoría siguen como campos aparte
        # (son estructurales: identidad y agrupación del árbol).
        fbox = QVBoxLayout(); fbox.setContentsMargins(0, 0, 0, 0)
        self.fields_table = QTableWidget(0, 2)
        self.fields_table.setHorizontalHeaderLabels(
            [self.tr("Field"), self.tr("Value")])
        self.fields_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.fields_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.fields_table.verticalHeader().setVisible(False)
        self.fields_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.fields_table.setFixedHeight(160)
        fbox.addWidget(self.fields_table)
        frow = QHBoxLayout()
        addf = QPushButton(self.tr("+ Row"))
        addf.clicked.connect(lambda: self._add_field_row())
        delf = QPushButton(self.tr("Remove row"))
        delf.clicked.connect(self._remove_field_row)
        frow.addWidget(addf); frow.addWidget(delf); frow.addStretch(1)
        fbox.addLayout(frow)
        self.fields_w = wrap_layout(fbox)
        form.addRow(QLabel(self.tr("Fields\n(name / value)")), self.fields_w)
        flabels = getattr(component, "field_labels", {}) if component else {}
        for key, deflabel in _FIELD_DEFS:
            name = flabels.get(key, self.tr(deflabel))
            value = getattr(component, key, "") if component else ""
            self._add_field_row(name, value, key=key)
        own = dict(getattr(component, "params", {}) or {})
        for k, v in own.items():
            self._add_field_row(k, str(v), key="")
        # campos globales (estilo KiCad): aparecen vacíos para rellenarlos
        for k in fields.global_templates():
            if k not in own:
                self._add_field_row(k, "", key="")

        # pestañas: datos generales | huella física (solo conectores)
        self.tabs = QTabWidget()
        general = QWidget()
        glay = QVBoxLayout(general)
        glay.addLayout(form)
        glay.addWidget(self.elec_box)
        hint = QLabel(self.tr("Valid colors: BK RD BU GN YE WH OR VT GY BN PK"))
        hint.setStyleSheet("color:#90a4ae;")
        self.colors_hint = hint             # solo aplica a cables
        glay.addWidget(hint)
        glay.addStretch(1)
        self.tabs.addTab(general, self.tr("General"))
        self.mating_tab = self.tabs.addTab(self.mating_w, self.tr("Mating"))
        self.contacts_tab = self.tabs.addTab(
            self._build_contacts_tab(component), self.tr("Contacts"))

        # --- huella física para el modo Instalación ---
        self.fp_editor = FootprintEditorWidget()
        self.fp_editor.set_footprint(
            getattr(component, "footprint", {}) if isinstance(component, Part) else {},
            self._parse_list(self.pins.text()), self._image_base_dir())
        self.fp_tab = self.tabs.addTab(self.fp_editor,
                                       self.tr("Physical (installation)"))
        self.pins.textChanged.connect(
            lambda t: self.fp_editor.set_pins(self._parse_list(t)))
        self.lib_combo.currentIndexChanged.connect(
            lambda _i: self.fp_editor.set_image_base_dir(self._image_base_dir()))
        # «Va en» y el montaje de la pestaña Física son el mismo dato
        self._sync_goes_on()
        self.goes_on.currentIndexChanged.connect(self._goes_on_changed)
        self.fp_editor.mount_combo.currentIndexChanged.connect(
            self._sync_goes_on)
        self.pn.textChanged.connect(self._sync_goes_on)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        lay.addWidget(self.tabs)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._on_save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._update_visibility()
        self._refresh_compat_info()

    def _update_visibility(self):
        kind = self.type_combo.currentData()
        is_conn = kind == "connector"
        is_cable = kind == "cable"
        is_term = kind == "terminal"
        self.color_row_w.setVisible(is_conn); self.color_label.setVisible(is_conn)
        self.pins.setVisible(is_conn); self.pins_label.setVisible(is_conn)
        self.od.setVisible(is_cable); self.od_label.setVisible(is_cable)
        self.core_od.setVisible(is_cable)
        self.core_od_label.setVisible(is_cable)
        self.shield.setVisible(is_cable); self.shield_label.setVisible(is_cable)
        self.twist.setVisible(is_cable); self.twist_label.setVisible(is_cable)
        self.ctype.setVisible(is_cable); self.ctype_label.setVisible(is_cable)
        self.gauge.setVisible(is_cable); self.gauge_label.setVisible(is_cable)
        self.conductors.setVisible(is_cable)
        self.cond_label.setVisible(is_cable)
        if hasattr(self, "colors_hint"):
            self.colors_hint.setVisible(is_cable)
        self.orient.setVisible(is_term); self.orient_label.setVisible(is_term)
        self.elec_box.setVisible(is_term)
        self.tabs.setTabVisible(self.fp_tab, is_conn)
        self.tabs.setTabVisible(self.mating_tab, is_conn)
        self.tabs.setTabVisible(self.contacts_tab, is_conn)
        # la tabla de campos (SKU/Fabricante/Descripción + personalizados) aplica
        # a todos los tipos, así que siempre visible.
        # al crear un terminal nuevo, sugiere su categoría propia
        if is_term and not self.editing and self.cat.text().strip() in ("", "General"):
            self.cat.setText("Terminales")
        elif is_cable and not self.editing and self.cat.text().strip() in ("", "Terminales"):
            self.cat.setText("Cables")
        elif is_conn and not self.editing and self.cat.text().strip() in ("", "Terminales", "Cables"):
            self.cat.setText("General")

    def _build_electrical_box(self, tp: TerminalPart | None) -> QGroupBox:
        """Datos físicos del terminal que usa el DRC (tipo, AWG, perno…)."""
        box = QGroupBox(self.tr("Electrical data"))
        f = QFormLayout(box)
        self.term_type = QComboBox()
        for label, val in ((self.tr("None (bare wire)"), TERM_BARE),
                           (self.tr("Ferrule"), TERM_FERRULE),
                           (self.tr("Ring"), TERM_RING),
                           (self.tr("Fork"), TERM_FORK),
                           (self.tr("Pin"), TERM_PIN),
                           (self.tr("Faston (blade)"), TERM_BLADE),
                           (self.tr("Connector contact"), TERM_CONTACT)):
            self.term_type.addItem(label, val)
        f.addRow(self.tr("Type"), self.term_type)

        def awg_combo() -> QComboBox:
            cb = QComboBox(); cb.setEditable(True)
            cb.addItems([""] + list(AWG_SIZES))
            return cb
        self.term_awg_from = awg_combo()
        self.term_awg_to = awg_combo()
        awg_row = QHBoxLayout()
        awg_row.addWidget(self.term_awg_from, 1)
        awg_row.addWidget(QLabel("–"))
        awg_row.addWidget(self.term_awg_to, 1)
        f.addRow(self.tr("Wire range (AWG)"), wrap_layout(awg_row))

        self.term_stud = QComboBox(); self.term_stud.setEditable(True)
        self.term_stud.addItems(STUD_SIZES)
        self.term_stud.setToolTip(self.tr("Stud size for ring and fork terminals."))
        f.addRow(self.tr("Stud"), self.term_stud)

        self.term_wires = QComboBox()
        self.term_wires.addItem(self.tr("1 (single)"), 1)
        self.term_wires.addItem(self.tr("2 (twin)"), 2)
        self.term_wires.addItem(self.tr("3 (triple)"), 3)
        self.term_wires.setToolTip(
            self.tr("Wires crimped in one terminal (twin/triple ferrules)."))
        f.addRow(self.tr("Wires per terminal"), self.term_wires)

        self.term_color = QComboBox(); self.term_color.setEditable(True)
        self.term_color.addItems(_TERM_COLORS)
        f.addRow(self.tr("Insulation color"), self.term_color)

        self.term_strip = QDoubleSpinBox()
        self.term_strip.setRange(0, 100)
        self.term_strip.setDecimals(1)
        self.term_strip.setSingleStep(0.5)
        self.term_strip.setSuffix(" mm")
        self.term_strip.setSpecialValueText(self.tr("(not set)"))
        self.term_strip.setToolTip(self.tr(
            "How much insulation to strip from the wire for this terminal. "
            "It appears in the cut list, build and crimp sheets."))
        f.addRow(self.tr("Strip length"), self.term_strip)

        if tp is not None:
            i = self.term_type.findData(tp.term_type or TERM_BARE)
            self.term_type.setCurrentIndex(i if i >= 0 else 0)
            self.term_awg_from.setCurrentText(tp.awg_from)
            self.term_awg_to.setCurrentText(tp.awg_to)
            self.term_stud.setCurrentText(tp.stud)
            i = self.term_wires.findData(int(tp.wires or 1))
            self.term_wires.setCurrentIndex(i if i >= 0 else 0)
            self.term_color.setCurrentText(tp.term_color)
            self.term_strip.setValue(float(tp.strip_mm or 0))
        self.term_type.currentIndexChanged.connect(self._update_stud_enabled)
        self._update_stud_enabled()
        return box

    def _update_stud_enabled(self, *_a) -> None:
        self.term_stud.setEnabled(self.term_type.currentData() in STUD_TERMS)

    def _pick_color(self):
        col = QColorDialog.getColor()
        if col.isValid():
            self.color.setText(col.name())

    def _pick_image(self):
        path = pick_image_file(self)
        if path:
            self.image.setText(path)

    def _image_base_dir(self) -> str:
        """Carpeta contra la que se resuelven las imágenes relativas: la del
        archivo del componente (como ``Part.image_abs``) o la de la librería
        destino si aún no se ha guardado."""
        src = getattr(self.original, "source_path", "") if self.original else ""
        if src and self.editing:
            return os.path.dirname(src)
        lib = self.lib_combo.currentData()
        return lib.directory if lib is not None else ""

    def _on_tab_changed(self, idx: int) -> None:
        # la vista previa de la huella necesita más espacio que el formulario
        if idx == self.fp_tab:
            self.resize(max(self.width(), 680), max(self.height(), 620))

    # ----- interfaz y compatibilidad -----------------------------------
    def _guess_interface(self) -> None:
        from ..model.compat import interface_from_pn
        name = interface_from_pn(self.pn.text())
        if name:
            self.iface.setEditText(name)
        else:
            QMessageBox.information(
                self, self.tr("Interface"),
                self.tr("It cannot be deduced from this part number: choose "
                        "an existing interface or type a new one."))

    def _auto_face(self):
        from .connface import face_of
        return face_of(None, self.pn.text().strip())

    def _draft_part(self) -> Part:
        return Part(self.pn.text().strip() or "?",
                    gender=self.gender.currentData()
                    or self._auto_face().gender or "",
                    shape=self.shape.currentData() or "",
                    coding=self.coding.text().strip(),
                    color=self.color.text().strip() or "#37474f",
                    pins=self._parse_list(self.pins.text()),
                    coupling=self.coupling.currentData() or ""
                    if hasattr(self, "coupling") else "",
                    body=dict(getattr(self.original, "body", {}) or {})
                    if isinstance(self.original, Part) else {},
                    interface=self.iface.currentText().strip(),
                    mating=list(self._mating),
                    footprint=dict(getattr(self.original, "footprint", {})
                                   or {}) if isinstance(self.original, Part)
                    else {})

    def _refresh_compat_info(self, *_) -> None:
        if not hasattr(self, "compat_info") or not hasattr(self, "mates_list"):
            return
        from ..model.compat import Compatibility
        me = self._draft_part()
        prev = self.mates_list.currentItem()
        prev = prev.data(Qt.UserRole) if prev is not None else ""
        self.mates_list.clear()
        own = self.pn.text().strip()
        found: list[tuple[str, str]] = []
        if me.interface and me.gender:
            comp = Compatibility.from_libraries(self.libraries)
            for lib in self.libraries:
                for c in getattr(lib, "connectors", []):
                    if c.part_number != own and comp.compatible(me, c) \
                            and c.part_number not in {f for f, _ in found}:
                        found.append((c.part_number, self.tr("interface")))
        for pn in self._mating:
            if pn not in {f for f, _ in found}:
                found.append((pn, self.tr("extra")))
        for pn, why in found:
            part = self._find_connector(pn)
            desc = getattr(part, "description", "") if part else ""
            it = QListWidgetItem(f"{pn}  ·  {why}" + (f"  —  {desc}"
                                                       if desc else ""))
            it.setData(Qt.UserRole, pn)
            self.mates_list.addItem(it)
        if not me.interface and not self._mating:
            self.compat_info.setText(self.tr(
                "No interface: it only plugs into the extra mating "
                "connectors."))
        elif not me.gender:
            self.compat_info.setText(self.tr(
                "Choose the gender (face) to find what it plugs into."))
        elif not found:
            self.compat_info.setText(self.tr(
                "Plugs into: nothing in the libraries yet"))
        else:
            more = len(found) - 8
            text = ", ".join(pn for pn, _ in found[:8]) + (
                self.tr(" and {0} more").format(more) if more > 0 else "")
            self.compat_info.setText(self.tr("Plugs into: {0}").format(text))
        # con la lista a la vista, el resumen sólo hace falta si está vacía
        self.compat_info.setVisible(not found)
        self.mates_list.setVisible(bool(found))
        row = next((i for i in range(self.mates_list.count())
                    if self.mates_list.item(i).data(Qt.UserRole) == prev), 0)
        if self.mates_list.count():
            self.mates_list.setCurrentRow(row)
        self._refresh_preview()

    def _find_connector(self, pn: str):
        for lib in self.libraries:
            c = lib.find_connector(pn) if hasattr(lib, "find_connector") \
                else None
            if c is not None:
                return c
        return None

    # ----- pestaña Acople ------------------------------------------------
    def _build_mating_tab(self, component) -> None:
        from ..model.compat import (COUPLING_BUTT, COUPLING_FEMALE_IN,
                                    COUPLING_MALE_IN, COUPLING_THREAD)
        w = QWidget()
        v = QVBoxLayout(w)
        f = QFormLayout()
        self.goes_on = QComboBox()
        self.goes_on.addItem(self.tr("A cable (aerial connector)"), "cable")
        self.goes_on.addItem(self.tr("The wall of an enclosure (panel "
                                     "connector)"), "wall")
        self.goes_on.addItem(self.tr("A surface, with its own housing "
                                     "(fixed: CEE wall socket…)"), "surface")
        self.goes_on.setToolTip(self.tr(
            "Panel connectors go only on the wall of an enclosure; aerial "
            "ones only on cables. A field device can take either."))
        f.addRow(self.tr("Goes on"), self.goes_on)
        f.addRow(self.face_label, self.face_w)
        f.addRow(self.iface_label, self.iface_w)
        v.addLayout(f)
        v.addWidget(QLabel(self.tr(
            "<b>Plugs into</b> (same interface and opposite gender, plus "
            "the extra ones). Pick one to see them mated:")))
        self.mates_list = QListWidget()
        self.mates_list.setMinimumHeight(70)
        self.mates_list.setMaximumHeight(130)
        self.mates_list.currentItemChanged.connect(
            lambda *_: self._refresh_preview())
        v.addWidget(self.mates_list)
        g = QFormLayout()
        self.coupling = QComboBox()
        self.coupling.addItem(self.tr("Automatic (by family)"), "")
        self.coupling.addItem(self.tr("Threaded: the female's nut covers "
                                      "the male's thread (M8, M12, 7/8\")"),
                              COUPLING_THREAD)
        self.coupling.addItem(self.tr("Push-in: the female goes into the "
                                      "male's mouth (Deutsch DT, AT)"),
                              COUPLING_FEMALE_IN)
        self.coupling.addItem(self.tr("Push-in: the male goes into the "
                                      "female (CEE plug into socket)"),
                              COUPLING_MALE_IN)
        self.coupling.addItem(self.tr("Face to face, without overlapping"),
                              COUPLING_BUTT)
        cur = getattr(component, "coupling", "") \
            if isinstance(component, Part) else ""
        self.coupling.setCurrentIndex(max(0, self.coupling.findData(cur)))
        self.coupling.setToolTip(self.tr(
            "How this connector and its mate look plugged together in the "
            "System and Installation drawings. It is enough to set it on "
            "one of the two."))
        self.coupling.currentIndexChanged.connect(self._refresh_preview)
        g.addRow(self.tr("Coupling"), self.coupling)
        v.addLayout(g)
        self.fit_box = QGroupBox(self.tr("Cable it takes (aerial connector)"))
        ff = QFormLayout(self.fit_box)
        fit = getattr(component, "cable_fit", {}) \
            if isinstance(component, Part) else {}
        self.fit_spins = {}
        for key, label, tip in (
                ("cable_od_min", self.tr("Min. cable Ø"),
                 self.tr("Whole cable: the gland does not seal thinner "
                         "ones.")),
                ("cable_od_max", self.tr("Max. cable Ø"),
                 self.tr("Whole cable, through the boot or the gland of the "
                         "connector. Empty: it does not apply (individual "
                         "wire seals).")),
                ("wire_od_min", self.tr("Min. conductor Ø"),
                 self.tr("Each conductor with its insulation: thinner ones "
                         "are not sealed.")),
                ("wire_od_max", self.tr("Max. conductor Ø"),
                 self.tr("Each conductor with its insulation: thicker ones "
                         "do not go in."))):
            sp = QDoubleSpinBox()
            sp.setRange(0, 100)
            sp.setDecimals(2)
            sp.setSingleStep(0.05)
            sp.setSuffix(" mm")
            sp.setSpecialValueText(self.tr("not set"))
            try:
                sp.setValue(float(fit.get(key) or 0))
            except (TypeError, ValueError):
                pass
            sp.setToolTip(tip)
            ff.addRow(label, sp)
            self.fit_spins[key] = sp
        self.fit_source = QLineEdit(str(fit.get("source", "") or ""))
        self.fit_source.setPlaceholderText(self.tr(
            "Drawing and revision (e.g. AT04-2P-XXX rev A6)"))
        ff.addRow(self.tr("Source"), self.fit_source)
        v.addWidget(self.fit_box)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(110)
        self.preview.setStyleSheet(
            "background: #d6d6d6; border-radius: 4px;")
        v.addWidget(self.preview)
        self.preview_note = QLabel()
        self.preview_note.setWordWrap(True)
        self.preview_note.setStyleSheet("color: palette(mid);")
        v.addWidget(self.preview_note)
        box = QGroupBox(self.tr("Extra mating (special cases)"))
        bl = QVBoxLayout(box)
        bl.addWidget(self.mate_w)
        v.addWidget(box)
        v.addStretch(1)
        self.mating_w = w
        self._refresh_auto_face()

    def _cable_fit(self) -> dict:
        """Lo que entra en el conector aéreo (solo los datos cargados)."""
        out = {k: round(sp.value(), 2) for k, sp in self.fit_spins.items()
               if sp.value() > 0}
        if out and self.fit_source.text().strip():
            out["source"] = self.fit_source.text().strip()
        return out

    def set_goes_on(self, value: str) -> None:
        """"wall" = de panel; "surface" = fijo de superficie; "cable" =
        aéreo."""
        self.goes_on.setCurrentIndex(max(0, self.goes_on.findData(value)))

    def _goes_on_changed(self, *_) -> None:
        mc = self.fp_editor.mount_combo
        want = self.goes_on.currentData()
        cur = mc.currentData() or ""
        if want in ("wall", "surface") and cur != want:
            mc.setCurrentIndex(max(0, mc.findData(want)))
        elif want == "cable" and cur in ("wall", "surface"):
            mc.setCurrentIndex(max(0, mc.findData("")))
        self.fit_box.setVisible(want == "cable")

    def _sync_goes_on(self, *_) -> None:
        pnl = self.pn.text().strip().upper().startswith("PNL-")
        cur = self.fp_editor.mount_combo.currentData() or ""
        val = "wall" if pnl else (cur if cur in ("wall", "surface")
                                  else "cable")
        self.goes_on.blockSignals(True)
        self.goes_on.setCurrentIndex(self.goes_on.findData(val))
        self.goes_on.blockSignals(False)
        self.fit_box.setVisible(val == "cable")
        self.goes_on.setEnabled(not pnl)
        if pnl:
            self.goes_on.setToolTip(self.tr(
                "Its part number starts with PNL-: it is a panel connector."))

    def _refresh_auto_face(self, *_) -> None:
        """Muestra en «(auto)» lo que se deduce del número de parte."""
        spec = self._auto_face()
        names = {"male": self.tr("male"), "female": self.tr("female"),
                 "circular": self.tr("circular"),
                 "rect": self.tr("rectangular")}
        g = names.get(spec.gender, "")
        self.gender.setItemText(0, self.tr("(auto: {0})").format(g) if g
                                else self.tr("(auto)"))
        sh = names.get(spec.shape, "")
        self.shape.setItemText(0, self.tr("(auto: {0})").format(sh) if sh
                               else self.tr("(auto)"))
        self._refresh_preview()

    def _refresh_preview(self, *_) -> None:
        if not hasattr(self, "preview") or not hasattr(self, "mates_list"):
            return
        from .connface import face_of
        from .connside import coupling_of, mated_pixmap, pair_coupling
        me = self._draft_part()
        me_pn = me.part_number
        mine = face_of(me, me_pn)
        names = {"thread": self.tr("threaded"),
                 "female-in": self.tr("the female goes into the male"),
                 "male-in": self.tr("the male goes into the female"),
                 "butt": self.tr("face to face")}
        it = self.mates_list.currentItem()
        other_pn = it.data(Qt.UserRole) if it is not None else ""
        other = self._find_connector(other_pn) if other_pn else None
        ratio = self.devicePixelRatioF() or 1.0
        if other is None:
            pm = mated_pixmap(mine, me_pn, None, "", w=420, h=100,
                              ratio=ratio)
            self.preview.setPixmap(pm)
            self.preview_note.setText(self.tr(
                "Alone: {0}. Add a mate to see them plugged together.")
                .format(names.get(coupling_of(mine, me_pn), "")))
            return
        theirs = face_of(other, other_pn)
        kind = pair_coupling(mine, me_pn, theirs, other_pn)
        # el que recibe va a la izquierda (macho; en «macho entra» el hembra)
        a, a_pn, b, b_pn = mine, me_pn, theirs, other_pn
        recv = "female" if kind == "male-in" else "male"
        if mine.gender != recv and theirs.gender == recv:
            a, a_pn, b, b_pn = theirs, other_pn, mine, me_pn
        pm = mated_pixmap(a, a_pn, b, b_pn, w=420, h=100, ratio=ratio)
        self.preview.setPixmap(pm)
        note = self.tr("{0} with {1}: {2}.").format(
            me_pn, other_pn, names.get(kind, kind))
        if mine.gender and mine.gender == theirs.gender \
                and mine.gender != "hermaphrodite":
            note += " " + self.tr("Both have the same gender: check the "
                                  "face.")
        self.preview_note.setText(note)

    # ----- pestaña Contactos ---------------------------------------------
    def _build_contacts_tab(self, component) -> QWidget:
        self._term_desc = self._collect_terminal_descs()
        self._term_parts = {t.part_number: t for lib in self.libraries
                            for t in getattr(lib, "terminals", [])
                            if t.part_number}
        w = QWidget()
        v = QVBoxLayout(w)
        info = QLabel(self.tr(
            "Crimp contacts (or terminals) each pin takes. In a group the "
            "contacts are interchangeable, e.g. one per wire gauge: the "
            "default goes in the diagram, and the DRC warns if the wire "
            "does not fit and suggests another one of the group that does. "
            "Leave the pins empty for “all the others”; use several groups "
            "when some cavities take a different size."))
        info.setWordWrap(True)
        v.addWidget(info)
        self.groups_table = QTableWidget(0, 3)
        self.groups_table.setHorizontalHeaderLabels(
            [self.tr("Pins"), self.tr("Interchangeable contacts"),
             self.tr("Default")])
        hh = self.groups_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.groups_table.verticalHeader().setVisible(False)
        self.groups_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.groups_table.setWordWrap(True)
        self.groups_table.cellDoubleClicked.connect(
            lambda r, c: self._pick_group_terminals(r) if c == 1 else None)
        v.addWidget(self.groups_table, 1)
        row = QHBoxLayout()
        b_add = QPushButton(self.tr("+ Group"))
        b_add.clicked.connect(lambda: self._add_group_row())
        b_pick = QPushButton(self.tr("Choose contacts…"))
        b_pick.clicked.connect(
            lambda: self._pick_group_terminals(self.groups_table.currentRow()))
        b_del = QPushButton(self.tr("Remove group"))
        b_del.clicked.connect(self._remove_group_row)
        for b in (b_add, b_pick, b_del):
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        groups = component.groups() if isinstance(component, Part) else []
        for gr in groups or [{"pins": [], "terminals": [], "default": ""}]:
            self._add_group_row(gr)

        # backshells: como los terminales, la lista es del conector
        v.addWidget(QLabel("<b>" + self.tr("Backshells") + "</b>"))
        self._backshells = list(getattr(component, "compatible_backshells",
                                        []) or [])
        self.shell_view = QListWidget()
        self.shell_view.setMaximumHeight(110)
        self.shell_view.setToolTip(self.tr(
            "Backshells and boots that fit this connector; they are offered "
            "when the connector is placed in the diagram."))
        self.shell_view.itemDoubleClicked.connect(
            lambda _it: self._pick_backshells())
        v.addWidget(self.shell_view)
        row = QHBoxLayout()
        b_pick = QPushButton(self.tr("Choose backshells…"))
        b_pick.clicked.connect(self._pick_backshells)
        row.addWidget(b_pick)
        row.addStretch(1)
        v.addLayout(row)
        self._refresh_shell_view()
        return w

    def _backshell_parts(self) -> dict:
        out: dict = {}
        for lib in self.libraries:
            for b in getattr(lib, "backshells", []):
                if not b.is_adapter:
                    out.setdefault(b.part_number, b)
        return out

    def _refresh_shell_view(self) -> None:
        parts = self._backshell_parts()
        self.shell_view.clear()
        for pn in self._backshells:
            b = parts.get(pn)
            self.shell_view.addItem(f"{pn} — {b.description}"
                                    if b is not None and b.description
                                    else pn)

    def _pick_backshells(self) -> None:
        parts = self._backshell_parts()
        choices = [(pn, f"{pn} — {b.description}" if b.description else pn)
                   for pn, b in sorted(parts.items())]
        choices += [(pn, pn) for pn in self._backshells if pn not in parts]
        if not choices:
            QMessageBox.information(
                self, self.tr("No backshells"),
                self.tr("There are no backshells in the loaded libraries."))
            return
        dlg = TerminalPickerDialog(
            choices, set(self._backshells), self,
            title=self.tr("Compatible backshells"),
            hint=self.tr("Check the backshells and boots that fit this "
                         "connector."))
        if dlg.exec():
            self._backshells = dlg.selected()
            self._refresh_shell_view()

    def _pins_text(self, pins: list[str]) -> str:
        return " ".join(pins) if pins else self.tr("all the others")

    def _parse_group_pins(self, text: str) -> list[str]:
        t = text.strip()
        if not t or t == self.tr("all the others"):
            return []
        out: list[str] = []
        for tok in t.replace(",", " ").split():
            a, sep, b = tok.partition("-")
            if sep and a.isdigit() and b.isdigit() and int(a) <= int(b):
                out += [str(i) for i in range(int(a), int(b) + 1)]
            else:
                out.append(tok)
        return out

    def _terminal_label(self, pn: str) -> str:
        t = self._term_parts.get(pn) if hasattr(self, "_term_parts") else None
        d = self._term_desc.get(pn)
        if d is None and t is None:
            return self.tr("{0}  (not in library)").format(pn)
        rng = ""
        if t is not None and (t.awg_from or t.awg_to):
            lo, hi = t.awg_from or t.awg_to, t.awg_to or t.awg_from
            rng = f"{lo} AWG" if lo == hi else f"{lo}–{hi} AWG"
        base = f"{pn} — {d}" if d else pn
        return f"{base}  [{rng}]" if rng else base

    def _add_group_row(self, gr: dict | None = None) -> None:
        gr = gr or {"pins": [], "terminals": [], "default": ""}
        t = self.groups_table
        r = t.rowCount()
        t.insertRow(r)
        if r > 0 and not gr.get("pins") and gr is not None \
                and not gr.get("terminals"):
            gr = dict(gr, pins=[])
        pins_it = QTableWidgetItem(self._pins_text(list(gr.get("pins", []))))
        pins_it.setToolTip(self.tr("e.g. 1 2  ·  1-3  ·  empty = all the "
                                   "others"))
        t.setItem(r, 0, pins_it)
        terms = list(gr.get("terminals", []))
        it = QTableWidgetItem()
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setData(Qt.UserRole, terms)
        it.setToolTip(self.tr("Double-click to choose the contacts"))
        t.setItem(r, 1, it)
        combo = QComboBox()
        t.setCellWidget(r, 2, combo)
        self._fill_group_row(r, gr.get("default", ""))

    def _fill_group_row(self, r: int, default: str = None) -> None:
        t = self.groups_table
        terms = t.item(r, 1).data(Qt.UserRole) or []
        t.item(r, 1).setText("\n".join(self._terminal_label(x)
                                        for x in terms)
                             or self.tr("(none: double-click to choose)"))
        combo = t.cellWidget(r, 2)
        if default is None:
            default = combo.currentData() or ""
        combo.clear()
        combo.addItem(self.tr("(none)"), "")
        for x in terms:
            combo.addItem(x, x)
        i = combo.findData(default)
        if terms and (i < 0 or not default):
            i = 1                 # el primero de la lista, si no hay otro
        combo.setCurrentIndex(max(0, i))
        t.resizeRowToContents(r)

    def _pick_group_terminals(self, r: int) -> None:
        t = self.groups_table
        if r < 0 or r >= t.rowCount():
            return
        cur = list(t.item(r, 1).data(Qt.UserRole) or [])
        choices = [(pn, self._terminal_label(pn))
                   for pn in sorted(set(self._term_desc)
                                    | set(self._term_parts))]
        known = {pn for pn, _ in choices}
        choices += [(pn, self._terminal_label(pn)) for pn in cur
                    if pn not in known]
        if not choices:
            QMessageBox.information(
                self, self.tr("No terminals"),
                self.tr("There are no terminals in the loaded libraries.\n"
                        "Create components of type “Terminal” and try again."))
            return
        dlg = TerminalPickerDialog(
            choices, set(cur), self,
            title=self.tr("Interchangeable contacts"),
            hint=self.tr("Check every contact that fits these pins."))
        if dlg.exec():
            t.item(r, 1).setData(Qt.UserRole, dlg.selected())
            self._fill_group_row(r)

    def _remove_group_row(self) -> None:
        r = self.groups_table.currentRow()
        if r >= 0:
            self.groups_table.removeRow(r)

    def _collect_groups(self) -> list[dict]:
        t = self.groups_table
        out = []
        for r in range(t.rowCount()):
            pins = self._parse_group_pins(t.item(r, 0).text())
            terms = list(t.item(r, 1).data(Qt.UserRole) or [])
            default = t.cellWidget(r, 2).currentData() or ""
            if not terms and not default:
                continue
            out.append({"pins": pins, "terminals": terms, "default": default})
        return out

    def _check_groups(self, groups: list[dict], pins: list[str]) -> str:
        seen: dict[str, int] = {}
        rest = 0
        for i, g in enumerate(groups):
            if not g["pins"]:
                rest += 1
            for n in g["pins"]:
                if n not in pins:
                    return self.tr("Pin {0} of group {1} does not exist in "
                                   "the connector.").format(n, i + 1)
                if n in seen:
                    return self.tr("Pin {0} is in groups {1} and {2}: each "
                                   "pin goes in one group.").format(
                                       n, seen[n] + 1, i + 1)
                seen[n] = i
        if rest > 1:
            return self.tr("Only one group can be “all the others”.")
        return ""

    def _edit_rules(self) -> None:
        lib = self.lib_combo.currentData()
        dlg = InterfaceRulesDialog(self.libraries, lib, self)
        if dlg.exec() == QDialog.Accepted:
            self._refresh_compat_info()

    # ----- conectores pareja ------------------------------------------
    def _connector_choices(self) -> list[tuple[str, str]]:
        own = self.pn.text().strip()
        seen: dict[str, str] = {}
        for lib in self.libraries:
            for c in getattr(lib, "connectors", []):
                if c.part_number and c.part_number != own \
                        and c.part_number not in seen:
                    d = c.description or ""
                    seen[c.part_number] = (f"{c.part_number} — {d}" if d
                                           else c.part_number)
        return sorted(seen.items())

    def _refresh_mate_view(self) -> None:
        self.mate_view.clear()
        for pn in self._mating:
            it = QListWidgetItem(pn)
            it.setData(Qt.UserRole, pn)
            self.mate_view.addItem(it)

    def _pick_mates(self) -> None:
        choices = self._connector_choices()
        have = {pn for pn, _ in choices}
        choices += [(pn, pn) for pn in self._mating if pn not in have]
        dlg = TerminalPickerDialog(
            choices, set(self._mating), self,
            title=self.tr("Select mating connectors"),
            hint=self.tr("Check the connectors that plug into this one."))
        if dlg.exec() == QDialog.Accepted:
            self._mating = dlg.selected()
            self._refresh_mate_view()
            self._refresh_compat_info()

    def _remove_mate(self) -> None:
        it = self.mate_view.currentItem()
        if it is not None:
            self._mating.remove(it.data(Qt.UserRole))
            self._refresh_mate_view()

    # ----- terminales compatibles ------------------------------------
    def _collect_terminal_descs(self) -> dict[str, str]:
        """Mapa PN -> descripción de los terminales en las librerías."""
        desc: dict[str, str] = {}
        for lib in self.libraries:
            for t in getattr(lib, "terminals", []):
                if t.part_number and t.part_number not in desc:
                    desc[t.part_number] = t.description
        return desc

    def _parse_list(self, text: str) -> list[str]:
        raw = text.replace(",", " ").split()
        if len(raw) == 1 and raw[0].isdigit():
            return [str(i) for i in range(1, int(raw[0]) + 1)]
        return raw

    def _add_field_row(self, name: str = "", value: str = "", key: str = "") -> None:
        """Agrega una fila a la tabla de campos. ``key`` no vacío = campo fijo
        (sku/manufacturer/description), cuyo nombre es renombrable; vacío =
        parámetro personalizado (su nombre ES la clave)."""
        r = self.fields_table.rowCount()
        self.fields_table.insertRow(r)
        n_item = QTableWidgetItem(name)
        n_item.setData(Qt.UserRole, key)
        if key:
            f = n_item.font(); f.setBold(True); n_item.setFont(f)
        self.fields_table.setItem(r, 0, n_item)
        self.fields_table.setItem(r, 1, QTableWidgetItem(value))

    def _remove_field_row(self) -> None:
        rows = sorted({i.row() for i in self.fields_table.selectedItems()},
                      reverse=True)
        for r in rows:
            self.fields_table.removeRow(r)

    def _collect_fields(self):
        """Devuelve (builtin, params, field_labels) leyendo la tabla de campos."""
        # el SKU no se muestra por ahora: se conserva el que tenía
        builtin = {"sku": getattr(self.original, "sku", "") or "",
                   "manufacturer": "", "description": ""}
        params: dict = {}
        field_labels: dict = {}
        defmap = {k: self.tr(lbl) for k, lbl in _FIELD_DEFS}
        for r in range(self.fields_table.rowCount()):
            n_item = self.fields_table.item(r, 0)
            v_item = self.fields_table.item(r, 1)
            key = (n_item.data(Qt.UserRole) if n_item else "") or ""
            name = (n_item.text().strip() if n_item else "")
            val = (v_item.text().strip() if v_item else "")
            if key:                       # campo fijo: nombre renombrable
                builtin[key] = val
                if name and name != defmap.get(key):
                    field_labels[key] = name
            elif name and (val or name not in fields.global_templates()):
                params[name] = val        # parámetro personalizado
        return builtin, params, field_labels

    def _on_save(self):
        pn = self.pn.text().strip()
        if not pn:
            QMessageBox.warning(self, self.tr("Missing data"),
                                self.tr("The part number is required."))
            return
        lib: ComponentLibrary = self.lib_combo.currentData()
        if lib is None:
            QMessageBox.warning(self, self.tr("Missing library"),
                                self.tr("Select a library."))
            return
        # copia la imagen DENTRO de la librería (relativa, sin referencias externas)
        image = lib.import_image(self.image.text().strip())
        builtin, params, field_labels = self._collect_fields()
        common = dict(part_number=pn, sku=builtin["sku"],
                      manufacturer=builtin["manufacturer"],
                      description=builtin["description"],
                      category=self.cat.text().strip() or "General",
                      image=image)
        kind = self.type_combo.currentData()
        if kind == "connector":
            pins = self._parse_list(self.pins.text())
            if not pins:
                QMessageBox.warning(self, self.tr("Missing data"),
                                    self.tr("Enter at least one pin."))
                return
            groups = self._collect_groups()
            err = self._check_groups(groups, pins)
            if err:
                QMessageBox.warning(self, self.tr("Contacts"), err)
                self.tabs.setCurrentIndex(self.contacts_tab)
                return
            if len(groups) == 1 and not groups[0]["pins"]:
                compat, def_term = groups[0]["terminals"], groups[0]["default"]
                groups = []
            else:
                compat = []
                for g in groups:
                    compat += [t for t in g["terminals"] if t not in compat]
                rest = next((g for g in groups if not g["pins"]), None)
                def_term = (rest or (groups[0] if groups else
                                     {"default": ""}))["default"]
            # huella: su imagen frontal también se copia dentro de la librería
            footprint = self.fp_editor.footprint()
            if footprint.get("image"):
                footprint["image"] = lib.import_image(footprint["image"])
            comp = Part(color=self.color.text().strip() or "#37474f",
                        terminal=def_term,
                        terminal_desc=self._term_desc.get(def_term, ""),
                        compatible_terminals=compat,
                        compatible_backshells=list(self._backshells),
                        mating=list(self._mating),
                        gender=self.gender.currentData() or "",
                        shape=self.shape.currentData() or "",
                        coding=self.coding.text().strip(),
                        interface=self.iface.currentText().strip(),
                        coupling=self.coupling.currentData() or "",
                        contact_groups=groups,
                        pins=pins, params=params, field_labels=field_labels,
                        footprint=footprint,
                        body=dict(getattr(self.original, "body", {}) or {}),
                        cable_fit=self._cable_fit(),
                        url=getattr(self.original, "url", ""),
                        family=getattr(self.original, "family", ""),
                        **common)
        elif kind == "terminal":
            common["category"] = self.cat.text().strip() or "Terminales"
            ttype = self.term_type.currentData() or TERM_BARE
            comp = TerminalPart(orientation=self.orient.currentData(),
                                term_type=ttype,
                                awg_from=self.term_awg_from.currentText().strip(),
                                awg_to=self.term_awg_to.currentText().strip(),
                                stud=(self.term_stud.currentText().strip()
                                      if ttype in STUD_TERMS else ""),
                                wires=int(self.term_wires.currentData() or 1),
                                term_color=self.term_color.currentText().strip().upper(),
                                strip_mm=self.term_strip.value(),
                                params=params, field_labels=field_labels, **common)
        else:
            cond = self._parse_list(self.conductors.text())
            if not cond:
                QMessageBox.warning(self, self.tr("Missing data"),
                                    self.tr("Enter the conductors."))
                return
            comp = CablePart(cable_type=self.ctype.text().strip(),
                             gauge=self.gauge.text().strip() or "22",
                             conductor_colors=cond, od_mm=self.od.value(),
                             core_od_mm=self.core_od.value(),
                             shield=self.shield.currentData() or "",
                             twist=int(self.twist.currentData() or 0),
                             params=params,
                             field_labels=field_labels, **common)
        if self.editing:
            lib.update_component(self.original, comp)
        elif comp.kind == "connector":
            lib.add_connector(comp)
        elif comp.kind == "terminal":
            lib.add_terminal(comp)
        else:
            lib.add_cable(comp)
        self.saved_library = lib
        self.saved_component = comp
        self.accept()
