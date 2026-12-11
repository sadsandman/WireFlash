"""Verificador de reglas (DRC) en la ventana principal.

Correr las reglas sobre ensamblajes y planchas, abrir el diálogo, marcar
los problemas en los lienzos, ir a la pieza de cada aviso y frenar la
exportación si hay errores. Las reglas están en ``model/drc.py``.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QRectF, Qt, QTimer
from PySide6.QtWidgets import QMessageBox
from ..view.drcdialog import DrcDialog
from ..model import drc as drcmod
from ..model.terminals import TermSpec
from ..model.install import PadRef
from ..model.library import mates_of
from .modes import Mode


class DrcActionsMixin:
    """DRC de MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    # ----- terminales / DRC ---------------------------------------------
    def _all_terminals(self) -> list:
        seen, out = set(), []
        for lib in self.libraries:
            for t in lib.terminals:
                if t.part_number not in seen:
                    seen.add(t.part_number)
                    out.append(t)
        return out

    def _find_terminal(self, pn: str):
        for lib in self.libraries:
            t = lib.find_terminal(pn)
            if t is not None:
                return t
        return None

    def _terminal_spec(self, pn: str):
        t = self._find_terminal(pn)
        return TermSpec.from_part(t) if t is not None else None

    def _run_drc(self) -> list:
        return drcmod.check_project(
            self.project, self._find_terminal,
            lambda c: self._find_part_for("connector", c.library,
                                          c.part_number),
            lambda pn: self._find_part_for("connector", "", pn),
            lambda pn: mates_of(pn, self.libraries))

    def open_drc(self) -> None:
        """Verificación de reglas (DRC) en un diálogo no modal, como KiCad."""
        if self._drc_dialog is None:
            dlg = DrcDialog(self)
            dlg.run_checks = self._run_drc
            dlg.navigate.connect(self._drc_navigate)
            dlg.results_changed.connect(self._on_drc_results)
            dlg.settings_changed.connect(self._mark_dirty)
            self._drc_dialog = dlg
        dlg = self._drc_dialog
        if dlg.project is not self.project:
            dlg.set_project(self.project)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        dlg.run()

    def _on_drc_results(self, issues: list) -> None:
        self._drc_marks = issues
        self._push_drc_marks()

    def _push_drc_marks(self) -> None:
        iw = self.install_widget
        panel = iw.panel
        marks = []
        for i in getattr(self, "_drc_marks", []):
            if (panel is not None and i.scope_kind == "panel"
                    and i.scope == panel.name
                    and i.severity in (drcmod.ERROR, drcmod.WARNING)):
                marks += [(tuple(k), i.severity) for k in i.pads]
        iw.scene.set_drc_marks(marks)

    def _drc_live_refresh(self) -> None:
        # con el diálogo abierto, los resultados siguen a los cambios
        dlg = getattr(self, "_drc_dialog", None)
        if dlg is not None and dlg.isVisible() and dlg.issues:
            QTimer.singleShot(400, dlg.run)

    def _drc_navigate(self, issue) -> None:
        ids = {tid for _, tid in issue.targets}
        if issue.scope_kind == "system":
            self.set_mode(Mode.SYSTEM)
            sw = self.system_widget
            sw.scene.clearSelection()
            for i in ids:
                it = sw.scene.item_for(i)
                if it is not None:
                    it.setSelected(True)
                    sw.view.centerOn(it)
            return
        if issue.scope_kind == "panel":
            idx = next((k for k, p in enumerate(self.project.panels)
                        if p.name == issue.scope), -1)
            if idx < 0:
                return
            self.set_mode(Mode.INSTALL)
            iw = self.install_widget
            if iw.panel_combo.currentIndex() != idx:
                iw.panel_combo.setCurrentIndex(idx)
            iw.step_list.setCurrentRow(0)          # vista general
            iw.scene.clearSelection()
            rect = None
            for i in ids:
                it = iw.scene.item_for(i)
                if it is not None:
                    it.setSelected(True)
                    r = it.sceneBoundingRect()
                    rect = r if rect is None else rect.united(r)
            for did, pin in issue.pads:
                pos = iw.panel.pad_pos(PadRef(did, pin))
                if pos is not None:
                    r = QRectF(pos[0] - 15, pos[1] - 15, 30, 30)
                    rect = r if rect is None else rect.united(r)
            if rect is not None:
                iw.view.fitInView(rect.adjusted(-40, -40, 40, 40),
                                  Qt.KeepAspectRatio)
            self._push_drc_marks()
            return
        idx = next((k for k, h in enumerate(self.project.assemblies)
                    if h.name == issue.scope), -1)
        if idx < 0:
            return
        self.set_mode(Mode.DIAGRAM)
        if idx != self._active:
            self._switch_assembly(idx)
            self._refresh_assembly_list()
        self.scene.clearSelection()
        rect = None
        for it in self.scene.items():
            for attr in ("connector", "cable", "splice", "wire"):
                obj = getattr(it, attr, None)
                if obj is not None and getattr(obj, "id", None) in ids:
                    it.setSelected(True)
                    r = it.sceneBoundingRect()
                    rect = r if rect is None else rect.united(r)
        if rect is not None:
            self.view.ensureVisible(rect, 60, 60)

    def _drc_gate(self, panels) -> bool:
        """Antes de exportar el manual: si el DRC de las planchas tiene
        errores, avisa (como el DRC previo a fabricar en KiCad)."""
        settings = getattr(self.project, "drc_settings", {}) or {}
        excl = set(settings.get("exclusions", []))
        issues = []
        for p in panels:
            issues += drcmod.check_panel(p, self._find_terminal)
        issues = [i for i in drcmod.apply_settings(issues, settings)
                  if i.severity == drcmod.ERROR and i.key() not in excl]
        if not issues:
            return True
        first = "\n".join("• " + i.text(lambda t: QCoreApplication.translate(
            "drc", t)) for i in issues[:6])
        more = "\n…" if len(issues) > 6 else ""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(QCoreApplication.translate("MainWindow", "Design Rules Checker"))
        box.setText(QCoreApplication.translate("MainWindow", "The DRC found {0} error(s) in the panels:")
                    .format(len(issues)))
        box.setInformativeText(first + more)
        b_open = box.addButton(QCoreApplication.translate("MainWindow", "Open DRC"), QMessageBox.AcceptRole)
        b_go = box.addButton(QCoreApplication.translate("MainWindow", "Export anyway"),
                             QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is b_open:
            self.open_drc()
            return False
        return box.clickedButton() is b_go
