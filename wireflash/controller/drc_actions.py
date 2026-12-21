"""Verificador de reglas (DRC) en la ventana principal.

Correr las reglas sobre ensamblajes y planchas, abrir el diálogo, marcar
los problemas en los lienzos, ir a la pieza de cada aviso y frenar la
exportación si hay errores. Las reglas están en ``model/drc.py``.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, QTimer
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
            lambda pn: mates_of(pn, self.libraries),
            lambda pn: next((b for b in (lib.find_backshell(pn)
                                         for lib in self.libraries) if b),
                            None))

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
        self._push_drc_arrows()

    # ----- flechas del DRC en los lienzos (como los marcadores de KiCad) ---
    def _drc_points(self, issue) -> list:
        """[(escena, QPointF)] donde señalar la violación: el puerto, el pin
        o el borne si se conoce; si no, la pieza."""
        out = []
        ids = [(k, t) for k, t in issue.targets]
        if issue.scope_kind == "system":
            sw = self.system_widget
            d = sw.design
            ports = [t for k, t in ids if k == "port"]
            for t in ports:
                bid, _, pid = t.partition(":")
                b = d.block(bid)
                p = b.port(pid) if b is not None else None
                if p is not None:
                    out.append((sw.scene, QPointF(*b.port_pos(p))))
            if out:
                return out
            from ..view.systemscene import link_path
            for k, t in ids:
                if k == "link":
                    ln = next((x for x in d.links if x.id == t), None)
                    pts = link_path(d, ln) if ln is not None else []
                    if len(pts) >= 2:
                        m = len(pts) // 2
                        (x0, y0), (x1, y1) = pts[m - 1], pts[m]
                        out.append((sw.scene, QPointF((x0 + x1) / 2,
                                                      (y0 + y1) / 2)))
                elif k == "block":
                    b = d.block(t)
                    if b is not None:
                        out.append((sw.scene, QPointF(b.x + b.w * 0.85,
                                                      b.y)))
            return out
        if issue.scope_kind == "panel":
            iw = self.install_widget
            if iw.panel is None or iw.panel.name != issue.scope:
                return out
            for did, pin in issue.pads:
                pos = iw.panel.pad_pos(PadRef(did, pin))
                if pos is not None:
                    out.append((iw.scene, QPointF(*pos)))
            if out:
                return out
            for _, t in ids:
                it = iw.scene.item_for(t)
                if it is not None:
                    r = it.sceneBoundingRect()
                    out.append((iw.scene, QPointF(r.center().x(), r.top())))
            return out
        if issue.scope_kind == "assembly" and self.harness is not None \
                and self.harness.name == issue.scope:
            want = {t for _, t in ids}
            for it in self.scene.items():
                if it.data(0) == "drc-marker":
                    continue
                for attr in ("connector", "cable", "splice", "wire"):
                    obj = getattr(it, attr, None)
                    if obj is not None and getattr(obj, "id", None) in want:
                        r = it.sceneBoundingRect()
                        out.append((self.scene,
                                    QPointF(r.center().x(), r.top())))
                        break
        return out

    def _push_drc_arrows(self) -> None:
        from ..view.drcmarker import set_markers
        tr = lambda t: QCoreApplication.translate("drc", t)  # noqa: E731
        per_scene = {id(sc): (sc, []) for sc in (
            self.system_widget.scene, self.install_widget.scene, self.scene)}
        for i in getattr(self, "_drc_marks", []):
            if i.severity not in (drcmod.ERROR, drcmod.WARNING):
                continue
            for sc, pt in self._drc_points(i):
                per_scene[id(sc)][1].append((pt, i, i.text(tr)))
        for sc, marks in per_scene.values():
            set_markers(sc, marks, self._drc_marker_clicked)

    def _drc_marker_clicked(self, issue) -> None:
        dlg = getattr(self, "_drc_dialog", None)
        if dlg is None:
            self.open_drc()
            dlg = self._drc_dialog
        dlg.show()
        dlg.raise_()
        dlg.select_issue(issue)

    def _drc_live_refresh(self) -> None:
        # las flechas siguen a las piezas (la escena se rehízo)
        if getattr(self, "_drc_marks", None):
            QTimer.singleShot(0, self._push_drc_arrows)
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
        issues = []
        for p in panels:
            issues += drcmod.check_panel(p, self._find_terminal)
        issues = [i for i in drcmod.apply_settings(issues, settings)
                  if i.severity == drcmod.ERROR
                  and not drcmod.is_excluded(i, settings)]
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
