"""Pasos de cableado del modo Instalación.

La lista de pasos (vista general, pasos y lo que queda sin paso),
crearlos, agruparlos por conexiones, ordenarlos, renombrarlos, sus notas
y asignarles lo seleccionado. Los datos viven en ``Panel`` (model).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QListWidgetItem, QMessageBox
from ..model.install import PanelCable, PanelJumper, PanelWire
from .install_widgets import ITEM_ROLE, STEP_TITLE_ROLE


class InstallStepsMixin:
    """Pasos de cableado del modo Instalación (InstallModeWidget).

    Solo se usa mezclada en InstallModeWidget, cuyo estado usa. Los textos se
    traducen en el contexto "InstallModeWidget" para que valgan las traducciones
    existentes."""

    # ===============================================================
    #  Pasos
    # ===============================================================
    def refresh_steps(self, keep_row: bool = False) -> None:
        row = self.step_list.currentRow() if keep_row else 0
        self.step_list.blockSignals(True)
        self.step_list.clear()
        overview = QListWidgetItem(QCoreApplication.translate("InstallModeWidget", "Overview (all steps)"))
        overview.setData(ITEM_ROLE, None)
        self.step_list.addItem(overview)
        if self.panel is not None:
            for i, s in enumerate(self.panel.steps):
                ws, cs = self.panel.items_in_step(s.id)
                it = QListWidgetItem(s.title or QCoreApplication.translate("InstallModeWidget", "Step {0}").format(i + 1))
                it.setData(ITEM_ROLE, s.id)
                it.setFlags(it.flags() | Qt.ItemIsEditable)
                it.setToolTip(QCoreApplication.translate("InstallModeWidget", "Step {0} of {1} · {2} wires · {3} cables")
                              .format(i + 1, len(self.panel.steps),
                                      len(ws), len(cs)))
                it.setText(f"{i + 1}. {s.title}" if s.title
                           else QCoreApplication.translate("InstallModeWidget", "Step {0}").format(i + 1))
                it.setData(STEP_TITLE_ROLE, s.title)
                self.step_list.addItem(it)
            uw, uc = self.panel.unassigned()
            uj = self.panel.unassigned_jumpers()
            if uw or uc or uj:
                un = QListWidgetItem(QCoreApplication.translate("InstallModeWidget", "⚠ {0} without step").format(
                    len(uw) + len(uc) + len(uj)))
                un.setToolTip(QCoreApplication.translate("InstallModeWidget", "Click to select them on the panel"))
                un.setData(ITEM_ROLE, "__unassigned__")
                un.setFlags(Qt.ItemIsEnabled)
                un.setForeground(QColor("#e65100"))
                self.step_list.addItem(un)
        row = max(0, min(row, self.step_list.count() - 1))
        self.step_list.setCurrentRow(row)
        self.step_list.blockSignals(False)
        self._on_step_row(row)
        self._refresh_step_combos()

    def _current_step_id(self) -> str:
        it = self.step_list.currentItem()
        sid = it.data(ITEM_ROLE) if it is not None else None
        return sid if sid and sid != "__unassigned__" else ""

    def _on_step_clicked(self, it: QListWidgetItem) -> None:
        if it.data(ITEM_ROLE) != "__unassigned__" or self.panel is None:
            return
        # vista general + selección de todo lo que no tiene paso
        self.step_list.setCurrentRow(0)
        uw, uc = self.panel.unassigned()
        ids = {x.id for x in (*uw, *uc, *self.panel.unassigned_jumpers())}
        self.scene.clearSelection()
        for i in ids:
            item = self.scene.item_for(i)
            if item is not None:
                item.setSelected(True)
        self.status.emit(QCoreApplication.translate("InstallModeWidget", "{0} items without step selected: choose a "
                                 "step and use 'Assign selection', or "
                                 "right-click ▸ Move to step").format(len(ids)))

    def _on_step_row(self, row: int) -> None:
        sid = self._current_step_id()
        idx = self.panel.step_index(sid) if (self.panel and sid) else -1
        self.scene.set_step(idx if idx >= 0 else None)
        self.scene.default_step = sid
        self.step_note.blockSignals(True)
        step = self.panel.step(sid) if (self.panel and sid) else None
        self.step_note.setPlainText(step.note if step else "")
        self.step_note.setEnabled(step is not None)
        self.step_note.blockSignals(False)

    def _on_step_renamed(self, it: QListWidgetItem) -> None:
        sid = it.data(ITEM_ROLE)
        if sid == "__unassigned__":
            return
        step = self.panel.step(sid) if (self.panel and sid) else None
        if step is None:
            return
        # el delegado guarda el título limpio; si no (edición por código) se
        # quita SOLO el prefijo "N. " que pone la lista
        prefix = f"{self.panel.step_index(sid) + 1}. "
        title = it.data(STEP_TITLE_ROLE)
        text = it.text().strip()
        if title is None or text.removeprefix(prefix) != title:
            title = text.removeprefix(prefix)
        step.title = title.strip()
        self._on_scene_changed()

    def _on_step_note(self) -> None:
        sid = self._current_step_id()
        step = self.panel.step(sid) if (self.panel and sid) else None
        if step is not None:
            step.note = self.step_note.toPlainText()
            self._schedule_snapshot()
            self.changed.emit()

    def auto_steps(self) -> None:
        if self.panel is None:
            return
        if self.panel.steps and QMessageBox.question(
                self, QCoreApplication.translate("InstallModeWidget", "Group by connections"),
                QCoreApplication.translate("InstallModeWidget", "Regroup all wires and cables into steps by their "
                        "connections? Titles and notes stay with the step "
                        "that keeps most of their wires.")
        ) != QMessageBox.Yes:
            return
        self.panel.auto_steps()
        self.scene.apply_step()
        self.refresh_steps()
        self.step_list.setCurrentRow(1 if self.panel.steps else 0)
        self._on_scene_changed()
        self.status.emit(QCoreApplication.translate("InstallModeWidget", "{0} steps proposed").format(
            len(self.panel.steps)))

    def add_step(self) -> None:
        if self.ensure_panel() is None:
            return
        self.panel.add_step(QCoreApplication.translate("InstallModeWidget", "Step {0}").format(len(self.panel.steps) + 1))
        self.refresh_steps()
        self.step_list.setCurrentRow(len(self.panel.steps))
        self._on_scene_changed()

    def remove_step(self) -> None:
        sid = self._current_step_id()
        if not sid:
            return
        self.panel.remove_step(sid)
        self.scene.apply_step()
        self._on_scene_changed()

    def move_step(self, delta: int) -> None:
        sid = self._current_step_id()
        if not sid:
            return
        self.panel.move_step(sid, delta)
        self.refresh_steps()
        self.step_list.setCurrentRow(self.panel.step_index(sid) + 1)
        self.scene.apply_step()
        self._on_scene_changed()

    def assign_selection(self) -> None:
        sid = self._current_step_id()
        if not sid:
            self.status.emit(QCoreApplication.translate("InstallModeWidget", "Select a step first"))
            return
        n = self._move_to_step(self.scene.selected_objects(), sid)
        self.scene.apply_step()
        self._on_scene_changed()
        self.status.emit(QCoreApplication.translate("InstallModeWidget", "{0} items assigned to the step").format(n))

    def _move_to_step(self, objs, sid: str) -> int:
        n = 0
        for obj in objs:
            if isinstance(obj, (PanelWire, PanelCable, PanelJumper)):
                obj.step = sid
                n += 1
        return n

    def _refresh_step_combos(self) -> None:
        for cb in (self.w_step, self.c_step, self.j_step):
            cur = cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(QCoreApplication.translate("InstallModeWidget", "(none)"), "")
            for i, s in enumerate(self.panel.steps if self.panel else []):
                cb.addItem(f"{i + 1}. {s.title}", s.id)
            j = cb.findData(cur)
            cb.setCurrentIndex(max(0, j))
            cb.blockSignals(False)
