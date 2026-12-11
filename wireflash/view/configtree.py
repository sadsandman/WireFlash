"""Árbol de configuraciones (como el administrador de configuraciones de un
CAD): arriba las variantes de la plancha o del ensamblaje, abajo las piezas
de la variante activa con una casilla para suprimirlas o activarlas."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..model import configs as C
from .configbar import ConfigTableDialog

_CFG = Qt.UserRole            # nombre de la configuración del ítem
_ID = Qt.UserRole + 1         # id de la pieza del ítem


class ConfigTree(QWidget):
    """``get_obj()`` da la plancha o el ensamblaje; ``selected_ids()`` lo
    seleccionado en el lienzo; ``resolve(item, pn)`` los campos de la pieza
    que reemplaza a otra (o ValueError)."""

    changed = Signal()            # se cambió de configuración o se editó
    status = Signal(str)
    select_requested = Signal(str)

    def __init__(self, get_obj, selected_ids, resolve=None, parent=None):
        super().__init__(parent)
        self._get_obj = get_obj
        self._selected_ids = selected_ids
        self.resolve = resolve
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        split = QSplitter(Qt.Vertical)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(QLabel("<b>" + self.tr("Configurations") + "</b>"))
        self.cfg_tree = QTreeWidget()
        self.cfg_tree.setColumnCount(2)
        self.cfg_tree.setHeaderLabels([self.tr("Configuration"),
                                       self.tr("Part number")])
        self.cfg_tree.setRootIsDecorated(True)
        self.cfg_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cfg_tree.customContextMenuRequested.connect(self._cfg_menu)
        self.cfg_tree.itemDoubleClicked.connect(self._on_cfg_double)
        self.cfg_tree.itemChanged.connect(self._on_cfg_edited)
        self.cfg_tree.setToolTip(self.tr(
            "Double click: activate · right click: new, rename, properties, "
            "delete"))
        tl.addWidget(self.cfg_tree, 1)
        row = QHBoxLayout()
        b_new = QPushButton(self.tr("+ New"))
        b_new.setToolTip(self.tr("New configuration (copy of the active "
                                 "one)"))
        b_new.clicked.connect(lambda: self.new_config())
        b_tab = QPushButton(self.tr("Table…"))
        b_tab.setToolTip(self.tr(
            "Configuration table: one row per variant, one column per part; "
            "exports and imports CSV"))
        b_tab.clicked.connect(self.open_table)
        row.addWidget(b_new)
        row.addWidget(b_tab)
        tl.addLayout(row)
        split.addWidget(top)

        bot = QWidget()
        bl = QVBoxLayout(bot)
        bl.setContentsMargins(0, 0, 0, 0)
        self.parts_title = QLabel()
        bl.addWidget(self.parts_title)
        self.parts = QTreeWidget()
        self.parts.setColumnCount(2)
        self.parts.setHeaderLabels([self.tr("Part"), self.tr("Part number")])
        self.parts.setContextMenuPolicy(Qt.CustomContextMenu)
        self.parts.customContextMenuRequested.connect(self._part_menu)
        self.parts.itemChanged.connect(self._on_part_checked)
        self.parts.itemClicked.connect(self._on_part_clicked)
        self.parts.setToolTip(self.tr(
            "Untick to suppress in the active configuration · click to "
            "select it in the drawing · right click: replace, length"))
        bl.addWidget(self.parts, 1)
        b_sup = QPushButton(self.tr("Suppress selection"))
        b_sup.setToolTip(self.tr(
            "Suppress what is selected in the drawing, only in the active "
            "configuration"))
        b_sup.clicked.connect(self.suppress_selection)
        bl.addWidget(b_sup)
        split.addWidget(bot)
        split.setSizes([200, 360])
        lay.addWidget(split, 1)
        self.refresh()

    # ----------------------------------------------------------------
    def obj(self):
        return self._get_obj()

    def default_name(self) -> str:
        return self.tr("Default")

    def _emit(self) -> None:
        self.refresh()
        self.changed.emit()

    def refresh(self) -> None:
        self._filling = True
        try:
            self._fill_configs()
            self._fill_parts()
        finally:
            self._filling = False

    def _fill_configs(self) -> None:
        o = self.obj()
        t = self.cfg_tree
        t.clear()
        if o is None:
            return
        root = QTreeWidgetItem([o.name, ""])
        f = QFont()
        f.setBold(True)
        root.setFont(0, f)
        t.addTopLevelItem(root)
        configs = o.configs or [C.Config(self.default_name())]
        for cfg in configs:
            on = not o.configs or cfg.name == o.active_config
            it = QTreeWidgetItem([("✔ " if on else "    ") + cfg.name,
                                  cfg.part_number])
            it.setData(0, _CFG, cfg.name if o.configs else "")
            if cfg.description:
                it.setToolTip(0, cfg.description)
                it.setToolTip(1, cfg.description)
            if on:
                it.setFont(0, f)
            if o.configs:
                it.setFlags(it.flags() | Qt.ItemIsEditable)
            root.addChild(it)
        root.setExpanded(True)
        t.resizeColumnToContents(0)
        t.setColumnWidth(0, min(t.columnWidth(0), 170))

    def _groups(self, o) -> list:
        if C.is_panel(o):
            return [(self.tr("Devices"), "devices", "ref"),
                    (self.tr("DIN rails and ducts"), "rails", None),
                    (self.tr("Cables"), "cables", "ref"),
                    (self.tr("Jumpers"), "jumpers", None)]
        return [(self.tr("Connectors"), "connectors", "ref"),
                (self.tr("Cables"), "cables", "ref"),
                (self.tr("Splices"), "splices", "ref")]

    def _part_text(self, o, kind, it) -> tuple[str, str]:
        if kind == "rails":
            return ((self.tr("DIN rail") if it.kind == "din"
                     else self.tr("Duct")), f"{it.length:g} mm"
                    if hasattr(it, "length") else "")
        if kind == "jumpers":
            return it.label(), it.part_number
        if kind == "cables" and not C.is_panel(o):
            return it.ref, f"{it.length_mm:g} mm  ·  {it.part_number}"
        return getattr(it, "ref", "?"), getattr(it, "part_number", "")

    def _fill_parts(self) -> None:
        o = self.obj()
        t = self.parts
        t.clear()
        if o is None:
            self.parts_title.setText("")
            return
        name = o.active_config if o.configs else self.default_name()
        self.parts_title.setText("<b>" + self.tr("Parts in «{0}»").format(
            name) + "</b>")
        grey = QBrush(QColor("#7f8c97"))
        bold, ital = QFont(), QFont()
        bold.setBold(True)
        ital.setItalic(True)
        for title, kind, _ in self._groups(o):
            items = C.all_items(o, kind)
            if not items:
                continue
            g = QTreeWidgetItem([f"{title} ({len(items)})", ""])
            g.setFlags(g.flags() & ~Qt.ItemIsSelectable)
            t.addTopLevelItem(g)
            for it in items:
                a, b = self._part_text(o, kind, it)
                sup = C.is_suppressed(o, it.id)
                if sup:
                    a = a + "  " + self.tr("(suppressed)")
                row = QTreeWidgetItem([a, b])
                row.setData(0, _ID, it.id)
                row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
                row.setCheckState(0, Qt.Unchecked if sup else Qt.Checked)
                if sup:
                    for c in (0, 1):
                        row.setForeground(c, grey)
                        row.setFont(c, ital)
                elif any(C.overridden(o, it.id, k) for k in
                         ("part_number", "length_mm")):
                    row.setFont(1, bold)
                    row.setToolTip(1, self.tr(
                        "Changed in this configuration"))
                row.setToolTip(0, f"{a}\n{b}")
                if not row.toolTip(1):
                    row.setToolTip(1, b)
                g.addChild(row)
            g.setExpanded(True)
        t.resizeColumnToContents(0)

    # ----- configuraciones -------------------------------------------
    def _ensure_configs(self, o) -> None:
        if not o.configs:
            o.configs.append(C.Config(self.default_name()))
            C.apply(o, o.configs[0].name)

    def activate(self, name: str) -> None:
        o = self.obj()
        if o is None or not name or name == o.active_config:
            return
        C.apply(o, name)
        self.status.emit(self.tr("Configuration {0} active").format(name))
        self._emit()

    def _on_cfg_double(self, it: QTreeWidgetItem, col: int) -> None:
        name = it.data(0, _CFG)
        if name and col == 0:
            self.activate(name)

    def _on_cfg_edited(self, it: QTreeWidgetItem, col: int) -> None:
        if self._filling:
            return
        o = self.obj()
        name = it.data(0, _CFG)
        cfg = C.config(o, name) if (o is not None and name) else None
        if cfg is None:
            return
        if col == 1:
            cfg.part_number = it.text(1).strip()
        else:
            new = it.text(0).replace("✔", "").strip()
            if new != name and not C.rename_config(o, name, new):
                QMessageBox.warning(self, self.tr("Rename configuration"),
                                    self.tr("The name is empty or already "
                                            "used."))
        self._emit()

    def new_config(self, from_name: str | None = None) -> None:
        o = self.obj()
        if o is None:
            return
        if from_name and o.configs and from_name != o.active_config:
            C.apply(o, from_name)
        n = len(o.configs) if o.configs else 1
        name, ok = QInputDialog.getText(
            self, self.tr("New configuration"),
            self.tr("Name of the new configuration (it starts as a copy of "
                    "«{0}»):").format(o.active_config or self.default_name()),
            text=f"-{n:02d}")
        if not ok or not name.strip():
            self._emit()
            return
        c = C.add_config(o, name, self.default_name())
        self.status.emit(self.tr("Configuration {0} created").format(c.name))
        self._emit()

    def properties(self, name: str) -> None:
        o = self.obj()
        self._ensure_configs(o)
        cfg = C.config(o, name) or C.active(o)
        dlg = QDialog(self)
        dlg.setWindowTitle(self.tr("Configuration properties"))
        form = QFormLayout(dlg)
        e_name = QLineEdit(cfg.name)
        e_pn = QLineEdit(cfg.part_number)
        e_desc = QLineEdit(cfg.description)
        form.addRow(self.tr("Name"), e_name)
        form.addRow(self.tr("Part number"), e_pn)
        form.addRow(self.tr("Description"), e_desc)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        cfg.part_number = e_pn.text().strip()
        cfg.description = e_desc.text().strip()
        if e_name.text().strip() != cfg.name and not C.rename_config(
                o, cfg.name, e_name.text()):
            QMessageBox.warning(self, self.tr("Rename configuration"),
                                self.tr("The name is empty or already used."))
        self._emit()

    def delete(self, name: str) -> None:
        o = self.obj()
        if o is None or not o.configs:
            return
        last = len(o.configs) == 1
        msg = (self.tr("Delete configuration '{0}'? It is the only one: the "
                       "drawing goes back to a single variant with "
                       "everything in it.") if last else
               self.tr("Delete configuration '{0}'?")).format(name)
        if QMessageBox.question(self, self.tr("Delete configuration"),
                                msg) != QMessageBox.Yes:
            return
        C.remove_config(o, name)
        self._emit()

    def open_table(self) -> None:
        o = self.obj()
        if o is None:
            return
        ConfigTableDialog(o, self.resolve, self.default_name(), self).exec()
        self._emit()

    def _cfg_menu(self, pos) -> None:
        o = self.obj()
        if o is None:
            return
        it = self.cfg_tree.itemAt(pos)
        name = it.data(0, _CFG) if it is not None else None
        m = QMenu(self)
        if it is not None and it.parent() is not None:
            if name:
                a = m.addAction(self.tr("Activate"),
                                lambda: self.activate(name))
                a.setEnabled(name != o.active_config)
            m.addAction(self.tr("New configuration from this one…"),
                        lambda: self.new_config(name or None))
            m.addAction(self.tr("Properties…"),
                        lambda: self.properties(name or ""))
            if name:
                m.addAction(self.tr("Rename"),
                            lambda: self.cfg_tree.editItem(it, 0))
                m.addSeparator()
                m.addAction(self.tr("Delete"), lambda: self.delete(name))
        else:
            m.addAction(self.tr("New configuration…"),
                        lambda: self.new_config())
        m.addSeparator()
        m.addAction(self.tr("Configuration table…"), self.open_table)
        m.exec(self.cfg_tree.viewport().mapToGlobal(pos))

    # ----- piezas ------------------------------------------------------
    def _set_suppressed(self, ids, on: bool) -> None:
        o = self.obj()
        if o is None or not ids:
            return
        if not o.configs:
            if not on:
                return
            C.add_config(o, self.tr("Variant 1"), self.default_name())
            self.status.emit(self.tr(
                "Created configurations '{0}' (everything) and '{1}' "
                "(without the selection)").format(o.configs[0].name,
                                                  o.active_config))
        C.set_suppressed(o, ids, on)
        self._emit()

    def suppress_selection(self) -> None:
        ids = [i for i in self._selected_ids() if i]
        if not ids:
            self.status.emit(self.tr("Select what to suppress first"))
            return
        self._set_suppressed(ids, True)

    def _on_part_checked(self, it: QTreeWidgetItem, col: int) -> None:
        if self._filling or col != 0:
            return
        oid = it.data(0, _ID)
        if oid:
            self._set_suppressed([oid], it.checkState(0) == Qt.Unchecked)

    def _on_part_clicked(self, it: QTreeWidgetItem, _col: int) -> None:
        oid = it.data(0, _ID)
        o = self.obj()
        if oid and o is not None and not C.is_suppressed(o, oid):
            self.select_requested.emit(oid)

    def _column_for(self, o, oid: str):
        return next((c for c in C.table_columns(o) if c.key == oid), None)

    def _part_menu(self, pos) -> None:
        o = self.obj()
        it = self.parts.itemAt(pos)
        oid = it.data(0, _ID) if it is not None else None
        if o is None or not oid:
            return
        sup = C.is_suppressed(o, oid)
        col = self._column_for(o, oid)
        m = QMenu(self)
        m.addAction(self.tr("Unsuppress") if sup else self.tr("Suppress"),
                    lambda: self._set_suppressed([oid], not sup))
        if col is not None and not sup:
            if col.field == "part_number":
                m.addAction(self.tr("Replace part in this configuration…"),
                            lambda: self._ask_value(o, col))
            elif col.field == "length_mm":
                m.addAction(self.tr("Length in this configuration…"),
                            lambda: self._ask_value(o, col))
            if C.overridden(o, oid, col.field):
                m.addAction(self.tr("Back to the common value"),
                            lambda: self._write(o, col, ""))
        m.exec(self.parts.viewport().mapToGlobal(pos))

    def _ask_value(self, o, col) -> None:
        self._ensure_configs(o)
        cur = C.cell(o, C.active(o), col)
        label = (self.tr("Part number for {0} in «{1}» (from the "
                         "libraries):") if col.field == "part_number" else
                 self.tr("Length of {0} in «{1}» (mm):")).format(
                     col.title, o.active_config)
        text, ok = QInputDialog.getText(self, self.tr("Configuration"),
                                        label, text=cur)
        if ok:
            self._write(o, col, text)

    def _write(self, o, col, text: str) -> None:
        self._ensure_configs(o)
        err = C.set_cell(o, o.active_config, col, text, self.resolve)
        if err:
            QMessageBox.warning(self, self.tr("Configuration"), err)
        self._emit()
