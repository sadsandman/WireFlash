"""Elección visual de una pieza de la librería: el backshell (o el
adaptador a 90°) de un conector, o un terminal. Los que calzan, con su
miniatura, buscador y filtro por categoría."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel,
                               QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QSplitter, QVBoxLayout,
                               QWidget)

from . import favorites
from .librarypanel import details, thumbnail

ICON = 76
_NONE = "__none__"


def _none_pixmap(size: int = ICON) -> QPixmap:
    """El conector sin nada atrás: un recuadro punteado vacío."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor("#90a4ae"), 2.0, Qt.DashLine))
    p.drawRoundedRect(QRectF(size * 0.18, size * 0.28, size * 0.64,
                             size * 0.44), 5, 5)
    p.end()
    return pm


class BackshellPickerDialog(QDialog):
    """``compatible``: los que calzan; ``others``: el resto, que se ven solo
    al marcar «Mostrar todos». :meth:`choice` da el número de parte elegido
    ("" = ninguno)."""

    def __init__(self, compatible, current: str = "", parent=None,
                 title: str = "", others=(), uses=None,
                 kind: str = "backshell") -> None:
        super().__init__(parent)
        self._kind = kind
        self.setWindowTitle(title or (
            self.tr("Choose terminal") if kind == "terminal"
            else self.tr("Choose backshell")))
        self.resize(820, 560)
        self._choice = current
        self._uses = uses or (lambda pn: [])
        ok_pns = {b.part_number for b in compatible}
        parts = list(compatible) + [b for b in others
                                    if b.part_number not in ok_pns]

        self.search = QLineEdit()
        self.search.setPlaceholderText(
            self.tr("Search by part number, description, type, AWG…")
            if kind == "terminal" else
            self.tr("Search by part number, description, angle…"))
        self.search.setClearButtonEnabled(True)
        self.show_all = QCheckBox(
            self.tr("Show the ones for other wire gauges")
            if kind == "terminal" else
            self.tr("Show the ones that do not fit"))
        self.show_all.setVisible(len(parts) > len(compatible))

        self.cats = QListWidget()
        self.cats.setMaximumWidth(210)
        it = QListWidgetItem(self.tr("All"))
        it.setData(Qt.UserRole, "")
        self.cats.addItem(it)
        for cat in sorted({b.category or "" for b in parts} - {""}):
            it = QListWidgetItem(cat)
            it.setData(Qt.UserRole, cat)
            self.cats.addItem(it)
        self.cats.setCurrentRow(0)

        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setIconSize(QSize(ICON, ICON))
        self.grid.setGridSize(QSize(150, ICON + 54))
        self.grid.setWordWrap(True)
        self.grid.setSpacing(6)
        none = QListWidgetItem(QIcon(_none_pixmap()), self.tr("None"))
        none.setData(Qt.UserRole, _NONE)
        self.grid.addItem(none)
        select = none
        ratio = self.devicePixelRatioF() or 1.0
        for b in parts:
            it = QListWidgetItem(QIcon(thumbnail(b, kind, ICON, ratio)),
                                 f"{b.part_number}\n{self._sub(b)}")
            it.setData(Qt.UserRole, b)
            it.setData(Qt.UserRole + 1, b.part_number in ok_pns)
            it.setToolTip(b.description or b.part_number)
            if b.part_number not in ok_pns:
                it.setForeground(Qt.gray)
            self.grid.addItem(it)
            if b.part_number == current:
                select = it
        favorites.install(self.grid)
        favorites.prepare(self.grid, lambda it: getattr(
            self._part(it), "part_number", None))
        self.grid.setCurrentItem(select)
        if select is not none and select.data(Qt.UserRole + 1) is False:
            self.show_all.setChecked(True)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(70)
        self.info.setTextFormat(Qt.RichText)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.grid, 1)
        rv.addWidget(self.info)
        split = QSplitter()
        split.addWidget(self.cats)
        split.addWidget(right)
        split.setStretchFactor(1, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = bb.button(QDialogButtonBox.Ok)
        self.ok.setText(self.tr("Assign"))
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)

        v = QVBoxLayout(self)
        v.addWidget(self.search)
        v.addWidget(self.show_all)
        v.addWidget(split, 1)
        v.addWidget(bb)

        self.search.textChanged.connect(self._filter)
        self.cats.currentRowChanged.connect(self._filter)
        self.show_all.toggled.connect(self._filter)
        self.grid.currentItemChanged.connect(self._show_info)
        self.grid.itemDoubleClicked.connect(lambda _it: self._accept())
        self._filter()
        self._show_info(self.grid.currentItem())
        self.search.setFocus()

    def _sub(self, b) -> str:
        """Dato clave bajo el número de parte."""
        if self._kind == "terminal":
            awg = "–".join(x for x in (b.awg_from, b.awg_to) if x)
            return " · ".join(x for x in (
                b.term_type, f"{awg} AWG" if awg else "", b.stud) if x)
        return self.tr("90° adapter") if b.is_adapter else f"{b.angle}°"

    def _part(self, item):
        if item is None:
            return None
        b = item.data(Qt.UserRole)
        return None if b == _NONE else b

    def _filter(self, *_) -> None:
        words = self.search.text().lower().split()
        ci = self.cats.currentItem()
        cat = ci.data(Qt.UserRole) if ci else ""
        every = self.show_all.isChecked()
        for row in range(self.grid.count()):
            it = self.grid.item(row)
            b = self._part(it)
            if b is None:
                hide = bool(words) or bool(cat)
            else:
                hay = " ".join((b.part_number, b.description, b.manufacturer,
                                b.category, self._sub(b),
                                getattr(b, "term_color", ""))).lower()
                hide = (not every and not it.data(Qt.UserRole + 1)) \
                    or bool(cat and b.category != cat) \
                    or any(w not in hay for w in words)
            it.setHidden(bool(hide))
        cur = self.grid.currentItem()
        if cur is None or cur.isHidden():
            first = next((self.grid.item(r) for r in range(self.grid.count())
                          if not self.grid.item(r).isHidden()), None)
            self.grid.setCurrentItem(first)
        self.ok.setEnabled(any(not self.grid.item(r).isHidden()
                               for r in range(self.grid.count())))

    def _show_info(self, item, *_) -> None:
        b = self._part(item)
        if item is None:
            self.info.setText("")
            return
        if b is None:
            self.info.setText("<b>" + self.tr("None") + "</b><br>" + (
                self.tr("Bare wire end, without a terminal.")
                if self._kind == "terminal" else
                self.tr("The connector goes without a backshell.")))
            return
        text = details(b, self._kind, self._uses(b.part_number))
        if self._kind == "terminal":
            text += "<br>" + self._sub(b)
        if not item.data(Qt.UserRole + 1):
            text += "<br><span style='color:#e65100'>" + (
                self.tr("Not made for this wire gauge.")
                if self._kind == "terminal" else
                self.tr("Not made for this connector.")) + "</span>"
        self.info.setText(text)

    def _accept(self) -> None:
        it = self.grid.currentItem()
        if it is None or it.isHidden():
            return
        b = self._part(it)
        self._choice = b.part_number if b is not None else ""
        self.accept()

    def choice(self) -> str:
        return self._choice
