"""Diálogo de revisiones de un ensamblaje o de una plancha.

Tabla editable Rev | Fecha | Descripción | Autor. «Nueva revisión» agrega la
letra siguiente con la fecha de hoy; la última fila es la revisión vigente
que sale en el cajetín. Trabaja sobre una copia y solo escribe en el objeto
al aceptar.
"""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..model import revisions as R


class RevisionsDialog(QDialog):
    def __init__(self, obj, title: str, author: str = "", parent=None) -> None:
        super().__init__(parent)
        self.obj = obj
        self.author = author
        self.setWindowTitle(self.tr("Revisions — {0}").format(title))
        self.resize(640, 360)

        lay = QVBoxLayout(self)
        hint = QLabel(self.tr(
            "The last revision is the current one: it is printed in the "
            "title block of every sheet, with the most recent ones."))
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [self.tr("Rev."), self.tr("Date"), self.tr("Description"),
             self.tr("Author")])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.b_add = QPushButton(self.tr("+ New revision"))
        self.b_add.clicked.connect(self.add_revision)
        self.b_del = QPushButton(self.tr("Remove"))
        self.b_del.clicked.connect(self.remove_selected)
        row.addWidget(self.b_add)
        row.addWidget(self.b_del)
        row.addStretch(1)
        lay.addLayout(row)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        for r in getattr(obj, "revisions", []):
            self._append(r)
        self._update_buttons()

    # ----- filas ------------------------------------------------------
    def _append(self, r: R.Revision) -> None:
        i = self.table.rowCount()
        self.table.insertRow(i)
        for c, text in enumerate((r.rev, r.date, r.description, r.author)):
            self.table.setItem(i, c, QTableWidgetItem(text))

    def _rows(self) -> list[R.Revision]:
        out = []
        for i in range(self.table.rowCount()):
            vals = [(self.table.item(i, c).text().strip()
                     if self.table.item(i, c) else "") for c in range(4)]
            if vals[0]:
                out.append(R.Revision(*vals))
        return out

    def _update_buttons(self) -> None:
        self.b_del.setEnabled(self.table.rowCount() > 0)

    def add_revision(self) -> None:
        rev = R.add_revision(SimpleNamespace(revisions=self._rows()),
                             author=self.author)
        self._append(rev)
        last = self.table.rowCount() - 1
        self.table.setCurrentCell(last, 2)
        self.table.editItem(self.table.item(last, 2))
        self._update_buttons()

    def remove_selected(self) -> None:
        i = self.table.currentRow()
        if i < 0:
            i = self.table.rowCount() - 1
        if i >= 0:
            self.table.removeRow(i)
        self._update_buttons()

    # ----- resultado --------------------------------------------------
    def accept(self) -> None:
        self.obj.revisions = self._rows()
        super().accept()
