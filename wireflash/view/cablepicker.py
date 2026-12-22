"""Elección visual del cable de una conexión del modo Sistema: cada cable de
las librerías con su corte (conductores con sus colores, pantalla y
chaqueta), buscador y filtro por categoría."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QIcon, QPainter, QPainterPath,
                           QPen, QPixmap)
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QSplitter,
                               QVBoxLayout, QWidget)

from . import favorites
from ..model.system import PLACEHOLDER_COLOR
from .wirecolor import fill_shape

ICON = 76
_UNDEFINED = "__undefined__"


def cable_section_pixmap(part, size: int = ICON) -> QPixmap:
    """Corte del cable: chaqueta, pantalla (lámina y/o malla) y los
    conductores con sus colores. ``part`` None = cable sin definir."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = QPointF(size / 2, size / 2)
    r = size * 0.44
    if part is None:
        p.setPen(QPen(QColor(PLACEHOLDER_COLOR), 2.0, Qt.DashLine))
        p.setBrush(QColor(255, 111, 0, 28))
        p.drawEllipse(c, r, r)
        f = p.font()
        f.setPixelSize(int(size * 0.42))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(PLACEHOLDER_COLOR))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, "?")
        p.end()
        return pm
    colors = list(getattr(part, "conductor_colors", []) or []) or ["GY"]
    shield = (getattr(part, "shield", "") or "").lower()
    # chaqueta
    p.setPen(QPen(QColor("#263238"), 1.2))
    p.setBrush(QColor("#455a64"))
    p.drawEllipse(c, r, r)
    inner = r * 0.84
    p.setBrush(QColor("#eceff1"))
    p.setPen(Qt.NoPen)
    p.drawEllipse(c, inner, inner)
    if "braid" in shield:
        pen = QPen(QColor("#b0bec5"), r * 0.09, Qt.DotLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, inner - r * 0.05, inner - r * 0.05)
        inner -= r * 0.1
    if "foil" in shield:
        p.setPen(QPen(QColor("#90a4ae"), r * 0.04))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, inner - r * 0.03, inner - r * 0.03)
        inner -= r * 0.06
    # conductores en círculo (uno solo, al centro)
    n = len(colors)
    if n == 1:
        cr, ring = inner * 0.55, 0.0
    else:
        s = math.sin(math.pi / n)
        cr = min(inner * s / (1 + s), inner * 0.5) * 0.92
        ring = inner - cr / 0.92
    for i, code in enumerate(colors):
        a = -math.pi / 2 + 2 * math.pi * i / n
        q = QPointF(c.x() + ring * math.cos(a), c.y() + ring * math.sin(a))
        path = QPainterPath()
        path.addEllipse(q, cr, cr)
        fill_shape(p, path, str(code))
        p.setPen(QPen(QColor(0, 0, 0, 120), 0.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    p.end()
    return pm


class CablePickerDialog(QDialog):
    """Devuelve con :meth:`choice` el cable elegido, o None para dejar la
    conexión con el cable sin definir."""

    def __init__(self, cables, current: str = "", parent=None, title=""):
        super().__init__(parent)
        self.setWindowTitle(title or self.tr("Assign cable"))
        self.resize(820, 560)
        self._cables = list(cables)
        self._choice = None
        icons: dict = {}

        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr(
            "Search by part number, description, maker, conductors…"))
        self.search.setClearButtonEnabled(True)

        self.cats = QListWidget()
        self.cats.setMaximumWidth(210)
        all_item = QListWidgetItem(self.tr("All cables"))
        all_item.setData(Qt.UserRole, "")
        self.cats.addItem(all_item)
        for cat in sorted({(c.category or self.tr("Cables"))
                           for c in self._cables}):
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
        und = QListWidgetItem(QIcon(cable_section_pixmap(None)),
                              self.tr("Not defined yet"))
        und.setData(Qt.UserRole, _UNDEFINED)
        und.setToolTip(self.tr("Keep the generic cable: choose the real one "
                               "later"))
        self.grid.addItem(und)
        select = und
        for i, cab in enumerate(self._cables):
            key = (cab.part_number, len(cab.conductor_colors), cab.shield)
            icon = icons.get(key)
            if icon is None:
                icon = icons[key] = QIcon(cable_section_pixmap(cab))
            it = QListWidgetItem(icon, f"{cab.part_number}\n"
                                       f"{cab.type_label()}")
            it.setData(Qt.UserRole, i)
            it.setToolTip(" · ".join(t for t in (
                cab.description, cab.manufacturer, cab.category) if t))
            self.grid.addItem(it)
            if current and cab.part_number == current:
                select = it
        favorites.install(self.grid)
        favorites.prepare(self.grid, lambda it: getattr(
            self._part(it), "part_number", None))
        self.grid.setCurrentItem(select)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(54)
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
        clear = QPushButton(self.tr("Leave undefined"))
        bb.addButton(clear, QDialogButtonBox.ResetRole)
        clear.clicked.connect(self._leave_undefined)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)

        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        v.addLayout(top)
        v.addWidget(split, 1)
        v.addWidget(bb)

        self.search.textChanged.connect(self._filter)
        self.cats.currentRowChanged.connect(self._filter)
        self.grid.currentItemChanged.connect(self._show_info)
        self.grid.itemDoubleClicked.connect(lambda _it: self._accept())
        self._show_info(self.grid.currentItem())
        self.search.setFocus()

    # ----- filtro y detalle -------------------------------------------
    def _part(self, item):
        if item is None:
            return None
        k = item.data(Qt.UserRole)
        return None if k == _UNDEFINED else self._cables[k]

    def _filter(self, *_):
        words = self.search.text().lower().split()
        ci = self.cats.currentItem()
        cat = ci.data(Qt.UserRole) if ci else ""
        first = None
        for row in range(self.grid.count()):
            it = self.grid.item(row)
            cab = self._part(it)
            if cab is None:
                hide = bool(words) or bool(cat)
            else:
                hay = " ".join((cab.part_number, cab.description,
                                cab.manufacturer, cab.category,
                                cab.type_label(), f"{cab.gauge}awg",
                                f"{len(cab.conductor_colors)}h",
                                cab.shield)).lower()
                hide = (cat and (cab.category or "") != cat) or \
                    any(w not in hay for w in words)
            it.setHidden(bool(hide))
            if not hide and first is None:
                first = it
        cur = self.grid.currentItem()
        if (cur is None or cur.isHidden()) and first is not None:
            self.grid.setCurrentItem(first)
        self.ok.setEnabled(first is not None)

    def _show_info(self, item, *_):
        cab = self._part(item)
        if item is None:
            self.info.setText("")
            return
        if cab is None:
            self.info.setText("<b>" + self.tr("Not defined yet") + "</b><br>"
                              + self.tr("Generic cable: the connection is "
                                        "kept and the real cable is chosen "
                                        "later."))
            return
        shield = {"": self.tr("unshielded"), "foil": self.tr("foil shield"),
                  "braid": self.tr("braid shield"),
                  "foil+braid": self.tr("foil + braid shield")}.get(
            cab.shield, cab.shield)
        od = (self.tr("Ø {0:.1f} mm").format(cab.od_mm) if cab.od_mm
              else self.tr("Ø not set"))
        self.info.setText(
            f"<b>{cab.part_number}</b> · {cab.manufacturer or '—'}<br>"
            f"{cab.description or ''}<br>"
            + self.tr("{0} conductors · AWG {1} · {2} · {3}").format(
                len(cab.conductor_colors), cab.gauge, shield, od))

    # ----- resultado ---------------------------------------------------
    def _accept(self):
        it = self.grid.currentItem()
        if it is None or it.isHidden():
            return
        self._choice = self._part(it)
        self.accept()

    def _leave_undefined(self):
        self._choice = None
        self.accept()

    def choice(self):
        return self._choice
