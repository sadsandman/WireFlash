"""Piezas de formulario compartidas por el modo Instalación y su panel de
propiedades: combos de colores y de terminales, la pila de páginas que
toma el ancho de la página visible y el editor de títulos de los pasos."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QStackedWidget, QStyledItemDelegate

from ..model.harness import WIRE_COLOR_CODES
from .wirecolor import swatch_pixmap


def term_value(cb: QComboBox) -> str:
    """PN elegido en un combo de terminales (o el texto libre escrito)."""
    text = cb.currentText().strip()
    i = cb.findText(text)
    if i >= 0 and cb.itemData(i) is not None:
        return str(cb.itemData(i))
    return text


def color_swatch_icon(code: str):
    from PySide6.QtGui import QIcon
    return QIcon(swatch_pixmap(code))


def fill_color_combo(cb: QComboBox) -> None:
    for code in WIRE_COLOR_CODES:
        cb.addItem(color_swatch_icon(code), code, code)
    cb.setEditable(True)        # admite códigos propios (p.ej. "GN/YE")


def set_combo(cb: QComboBox, value: str) -> None:
    i = cb.findData(value)
    if i < 0:
        i = cb.findText(value)
    if i >= 0:
        cb.setCurrentIndex(i)
    elif cb.isEditable():
        cb.setEditText(value)


def combo_value(cb: QComboBox) -> str:
    if cb.isEditable():
        txt = cb.currentText().strip()
        i = cb.findText(txt)
        if i >= 0 and cb.itemData(i):
            return str(cb.itemData(i))
        return txt
    return str(cb.currentData() if cb.currentData() is not None
               else cb.currentText())


class PageStack(QStackedWidget):
    """Páginas de propiedades: el ancho lo pide la página visible, no la
    más ancha de todas (si no, el panel recorta los campos)."""

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self):
        w = self.currentWidget()
        return (w.minimumSizeHint() if w is not None
                else super().minimumSizeHint())


ITEM_ROLE = Qt.UserRole
STEP_TITLE_ROLE = Qt.UserRole + 1     # título del paso sin el prefijo "N. "


class StepDelegate(QStyledItemDelegate):
    """Edita solo el título del paso (la lista muestra "N. título")."""

    def setEditorData(self, editor, index):
        title = index.data(STEP_TITLE_ROLE)
        if title is not None and hasattr(editor, "setText"):
            editor.setText(title)
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if hasattr(editor, "text"):
            model.setData(index, editor.text().strip(), STEP_TITLE_ROLE)
        super().setModelData(editor, model, index)
