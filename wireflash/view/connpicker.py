"""Elección visual de un conector del modo Sistema (de un puerto, del
extremo de un cable o de cada lado de una unión en línea): cada conector
de las librerías dibujado de lado, buscador, filtro por categoría y, si se
sabe con qué se va a enchufar, los compatibles primero y la vista previa
de los dos acoplados."""

from __future__ import annotations

import re

from PySide6.QtCore import QCoreApplication, QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QSplitter,
                               QVBoxLayout, QWidget)

from ..model.compat import (MOUNT_CABLE, MOUNT_PANEL, MOUNT_SURFACE,
                            PLACE_ANY, PLACE_CABLE, PLACE_PANEL, mount_class)
from ..model.system import PLACEHOLDER_PN, is_placeholder
from .connface import face_of
from .connside import mated_pixmap, pair_coupling, side_pixmap

ICON_W, ICON_H = 120, 46
_MATES = "__mates__"
_GROUP = {MOUNT_PANEL: "@panel", MOUNT_SURFACE: "@surface",
          MOUNT_CABLE: "@cable"}
_PANEL, _CABLE = _GROUP[MOUNT_PANEL], _GROUP[MOUNT_CABLE]
_BY_KEY = {v: k for k, v in _GROUP.items()}
_EMPTY = "__empty__"


# series de TE que se conocen por la marca Deutsch
_DEUTSCH = ("DT", "DTM", "DTP", "HD", "HDP")


def _brand(maker: str) -> str:
    """Marca corta del fabricante; vacía en los genéricos."""
    m = (maker or "").strip()
    if not m or m.lower().startswith(("genérico", "generico", "generic")):
        return ""
    if "deutsch" in m.lower():
        return "Deutsch"
    if m.startswith("TE "):
        return "TE"
    return re.split(r"[\s(/]", m)[0]


def type_label(part) -> str:
    """Qué es el conector, para elegirlo: «M12 5P Male A», «Deutsch DTM 4P
    Male»… (serie, vías, género y codificación). El número de parte va en
    la ficha y en el texto emergente."""
    iface = (getattr(part, "interface", "") or "").strip()
    ways = len(getattr(part, "pins", []) or [])
    series, coding, with_ways = iface, "", True
    base, _, last = iface.rpartition("-")
    m = re.fullmatch(r"(\d+)([A-Z]?)", last) if base else None
    if m:
        series, coding = base, m.group(2)
        ways = ways or int(m.group(1))
        head, _, mid = base.rpartition("-")
        if head and re.fullmatch(r"[A-Z]", mid):      # M12-A-5
            series, coding = head, mid
        elif head and mid.isdigit():                  # HD-3-96: inserto
            series, coding = f"{head} {mid}-{last}", ""
    elif iface:
        with_ways = False          # CEE-16A-4P-6h, D-Sub DB9: ya lo dice
    if not series:
        series = getattr(part, "category", "") or \
            getattr(part, "part_number", "")
    brand = _brand(getattr(part, "manufacturer", ""))
    if series.split(" ")[0].split("-")[0] in _DEUTSCH:
        brand = "Deutsch"
    gender = {"male": QCoreApplication.translate("ConnectorPicker", "Male"),
              "female": QCoreApplication.translate("ConnectorPicker",
                                                   "Female"),
              "hermaphrodite": QCoreApplication.translate(
                  "ConnectorPicker", "Hermaphrodite")}.get(
        getattr(part, "gender", "") or "", "")
    bits = [brand if brand and not series.startswith(brand) else "",
            series, f"{ways}P" if with_ways and ways else "", gender,
            coding]
    return " ".join(b for b in bits if b)


class ConnectorPickerDialog(QDialog):
    """:meth:`choice` devuelve el número de parte elegido ("" si se eligió
    la opción vacía, p. ej. conductores sueltos)."""

    def __init__(self, parts, current: str = "", parent=None, title: str = "",
                 mate_with: str = "", find_mates=None, find_part=None,
                 empty_label: str = "", place: str = PLACE_ANY):
        super().__init__(parent)
        self.setWindowTitle(title or self.tr("Choose connector"))
        self.resize(900, 600)
        self._place = place
        # sólo los que van en ese lugar (el auxiliar va en cualquiera)
        want = {PLACE_PANEL: MOUNT_PANEL, PLACE_CABLE: MOUNT_CABLE}.get(place)
        self._parts = [c for c in parts if c.part_number and (
            is_placeholder(c.part_number) or want is None
            or mount_class(c) == want)]
        self._find_part = find_part or (lambda pn: None)
        self._mate_with = mate_with if mate_with and not is_placeholder(
            mate_with) else ""
        self._mates = set(find_mates(self._mate_with)) \
            if (find_mates and self._mate_with) else set()
        self._choice = None

        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr(
            "Search by part number, description, maker, category…"))
        self.search.setClearButtonEnabled(True)

        self.cats = QListWidget()
        self.cats.setMaximumWidth(220)
        if self._mates:
            it = QListWidgetItem(self.tr("Plug into {0}").format(
                self._mate_with))
            it.setData(Qt.UserRole, _MATES)
            f = it.font()
            f.setBold(True)
            it.setFont(f)
            self.cats.addItem(it)
        groups = []
        if place in (PLACE_ANY, PLACE_PANEL):
            groups.append((MOUNT_PANEL, self.tr("Panel connectors")))
        if place == PLACE_ANY:
            groups.append((MOUNT_SURFACE,
                           self.tr("Surface-mounted connectors (fixed)")))
        if place in (PLACE_ANY, PLACE_CABLE):
            groups.append((MOUNT_CABLE, self.tr("Cable connectors")))
        if place == PLACE_ANY:
            all_item = QListWidgetItem(self.tr("All connectors"))
            all_item.setData(Qt.UserRole, "")
            self.cats.addItem(all_item)
        for mount, label in groups:
            key = _GROUP[mount]
            cats = {c.category or "" for c in self._parts
                    if not is_placeholder(c.part_number)
                    and mount_class(c) == mount} - {""}
            if not cats and place == PLACE_ANY:
                continue
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, key)
            f = it.font()
            f.setBold(True)
            it.setFont(f)
            self.cats.addItem(it)
            for cat in sorted(cats, key=str.lower):
                it = QListWidgetItem("    " + cat)
                it.setData(Qt.UserRole, f"{key}|{cat}")
                self.cats.addItem(it)
        self.cats.setCurrentRow(0)
        self.hint = QLabel({
            PLACE_PANEL: self.tr(
                "Only panel connectors: they go on the wall of the "
                "enclosure. To use another one, create it in a library with "
                "mounting “Enclosure wall” (Physical tab)."),
            PLACE_CABLE: self.tr(
                "Only cable connectors: the panel ones go on the wall of an "
                "enclosure."),
        }.get(place, self.tr(
            "A device takes a panel connector (receptacle on its body) or a "
            "cable one (on a pigtail).")))
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: palette(mid);")

        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setIconSize(QSize(ICON_W, ICON_H))
        self.grid.setGridSize(QSize(ICON_W + 34, ICON_H + 50))
        self.grid.setWordWrap(True)
        self.grid.setSpacing(6)
        ratio = self.devicePixelRatioF() or 1.0
        select = None
        if empty_label:
            it = QListWidgetItem(empty_label)
            it.setData(Qt.UserRole, _EMPTY)
            self.grid.addItem(it)
            if not current:
                select = it
        # el auxiliar primero, después los compatibles con el otro lado
        order = sorted(range(len(self._parts)), key=lambda i: (
            not is_placeholder(self._parts[i].part_number),
            self._parts[i].part_number not in self._mates,
            [MOUNT_PANEL, MOUNT_SURFACE, MOUNT_CABLE].index(
                mount_class(self._parts[i])),
            self._parts[i].category or "", self._parts[i].part_number))
        for i in order:
            c = self._parts[i]
            pn = c.part_number
            ph = is_placeholder(pn)
            icon = QIcon(side_pixmap(face_of(c, pn), pn, ICON_W, ICON_H,
                                     placeholder=ph, ratio=ratio))
            label = self.tr("Auxiliary (not defined)") if ph \
                else type_label(c)
            if not ph and place == PLACE_ANY:
                label += "\n" + {MOUNT_PANEL: self.tr("panel"),
                                  MOUNT_SURFACE: self.tr("surface"),
                                  MOUNT_CABLE: self.tr("cable")}[
                    mount_class(c)]
            it = QListWidgetItem(icon, label)
            it.setData(Qt.UserRole, i)
            it.setToolTip(" · ".join(t for t in (
                pn, c.description, c.manufacturer, c.category) if t))
            self.grid.addItem(it)
            if current and pn == current:
                select = it
        if select is None and self.grid.count():
            select = self.grid.item(0)
        self.grid.setCurrentItem(select)

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedHeight(96)
        self.preview.setStyleSheet("background: #d6d6d6; border-radius: 4px;")
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(48)
        self.info.setTextFormat(Qt.RichText)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.grid, 1)
        rv.addWidget(self.preview)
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
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        v.addLayout(top)
        v.addWidget(self.hint)
        v.addWidget(split, 1)
        v.addWidget(bb)

        self.search.textChanged.connect(self._filter)
        self.cats.currentRowChanged.connect(self._filter)
        self.grid.currentItemChanged.connect(self._show_info)
        self.grid.itemDoubleClicked.connect(lambda _it: self._accept())
        self._filter()
        self._show_info(self.grid.currentItem())
        self.search.setFocus()

    # ----- filtro y detalle -------------------------------------------
    def _part(self, item):
        if item is None:
            return None
        k = item.data(Qt.UserRole)
        return None if k == _EMPTY else self._parts[k]

    def _filter(self, *_):
        words = self.search.text().lower().split()
        ci = self.cats.currentItem()
        cat = ci.data(Qt.UserRole) if ci else ""
        first = None
        for row in range(self.grid.count()):
            it = self.grid.item(row)
            c = self._part(it)
            if c is None:
                hide = bool(words) or cat == _MATES
            else:
                hay = " ".join((c.part_number, type_label(c),
                                c.description or "",
                                c.manufacturer or "", c.category or "",
                                getattr(c, "interface", "") or "")).lower()
                mount = mount_class(c)
                ph = is_placeholder(c.part_number)
                if cat == _MATES:
                    wrong = c.part_number not in self._mates
                elif cat in _BY_KEY:
                    wrong = not ph and mount != _BY_KEY[cat]
                elif cat:
                    grp, _, name = cat.partition("|")
                    wrong = ph or mount != _BY_KEY.get(grp) \
                        or (c.category or "") != name
                else:
                    wrong = False
                hide = wrong or any(w not in hay for w in words)
            it.setHidden(bool(hide))
            if not hide and first is None:
                first = it
        cur = self.grid.currentItem()
        if (cur is None or cur.isHidden()) and first is not None:
            self.grid.setCurrentItem(first)
        self.ok.setEnabled(first is not None)

    def _show_info(self, item, *_):
        c = self._part(item)
        if item is None:
            self.info.setText("")
            self.preview.clear()
            return
        if c is None:
            self.info.setText("<b>" + item.text() + "</b>")
            self.preview.clear()
            return
        pn = c.part_number
        ratio = self.devicePixelRatioF() or 1.0
        mine = face_of(c, pn)
        text = f"<b>{type_label(c)}</b><br>{pn} · " \
               f"{c.manufacturer or '—'}<br>{c.description or ''}"
        other = self._find_part(self._mate_with) if self._mate_with else None
        if self._mate_with and not is_placeholder(pn):
            theirs = face_of(other, self._mate_with)
            kind = pair_coupling(mine, pn, theirs, self._mate_with)
            recv = "female" if kind == "male-in" else "male"
            a, a_pn, b, b_pn = mine, pn, theirs, self._mate_with
            if mine.gender != recv and theirs.gender == recv:
                a, a_pn, b, b_pn = theirs, self._mate_with, mine, pn
            self.preview.setPixmap(mated_pixmap(a, a_pn, b, b_pn, w=440,
                                                h=90, ratio=ratio))
            if pn in self._mates:
                text += "<br>" + self.tr("Plugs into {0}.").format(
                    self._mate_with)
            else:
                text += "<br><span style='color:#e65100'>" + self.tr(
                    "Does not plug into {0}.").format(
                        self._mate_with) + "</span>"
        else:
            self.preview.setPixmap(side_pixmap(
                mine, pn, 300, 80, placeholder=is_placeholder(pn),
                ratio=ratio))
        self.info.setText(text)

    # ----- resultado ---------------------------------------------------
    def _accept(self):
        it = self.grid.currentItem()
        if it is None or it.isHidden():
            return
        c = self._part(it)
        self._choice = "" if c is None else c.part_number
        self.accept()

    def choice(self):
        return self._choice


__all__ = ["ConnectorPickerDialog", "PLACEHOLDER_PN", "PLACE_CABLE"]
