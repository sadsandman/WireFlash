"""Exportar desde la ventana principal.

PDF y SVG de la hoja, del proyecto y del manual de instalación, sus
vistas previas y los CSV de los reportes. El dibujo de las páginas está
en ``pdf_export.py``; aquí se piden las opciones, la ruta y se avisa.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QFileDialog, QMessageBox
from . import pdf_export as pdfexport
from .modes import Mode
from ..model import reports
from ..view import theme
from ..view.project_dialogs import PdfExportDialog
from ..view.templates import FrameTemplate


class ExportActionsMixin:
    """Exportación de MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    def _export(self, func, default_name):
        path, _ = QFileDialog.getSaveFileName(self, QCoreApplication.translate("MainWindow", "Export CSV"),
                                              f"{default_name}.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(func(self.harness))
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Exported to {0}").format(path), 4000)

    def export_project_pdf(self):
        self._do_pdf(self.project.assemblies, f"{self.project.name}.pdf")

    def export_assembly_pdf(self):
        self._do_pdf([self.harness], f"{self.harness.name}.pdf")

    def export_assembly_svg(self):
        self._do_svg([self.harness], f"{self.harness.name}.svg")

    def export_project_svg(self):
        self._do_svg(self.project.assemblies, f"{self.project.name}.svg")

    # ----- cada modo por separado --------------------------------------
    def export_view(self, kind: str) -> None:
        """Exporta (``kind``: "pdf" o "svg") lo del modo en pantalla."""
        mode = self._mode()
        if mode is Mode.SYSTEM:
            self.export_system(kind)
        elif mode is Mode.INSTALL:
            self._do_install(kind)
        elif mode is Mode.BUILD:
            self.export_sheets(kind, "build")
        elif mode is Mode.CRIMP:
            self.export_sheets(kind, "crimp")
        elif kind == "pdf":
            self.export_assembly_pdf()
        else:
            self.export_assembly_svg()

    def export_sheets(self, kind: str, what: str) -> None:
        """Solo las hojas de un tipo del ensamblaje activo: "diagram",
        "build" (armado) o "crimp" (crimpado)."""
        names = {"diagram": QCoreApplication.translate("MainWindow", "diagram"),
                 "build": QCoreApplication.translate("MainWindow", "build"),
                 "crimp": QCoreApplication.translate("MainWindow", "crimping")}
        empty = (what == "build" and not reports.build_sheets(self.harness)
                 or what == "crimp" and not reports.crimp_sheets(self.harness))
        if empty:
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Export"),
                QCoreApplication.translate("MainWindow", "The assembly {0} has no sheets of this kind.")
                .format(self.harness.name))
            return
        only = {"include_bom": False, "include_cut": False,
                "include_diagram": what == "diagram",
                "include_build": what == "build",
                "include_crimp": what == "crimp"}
        name = f"{self.harness.name} - {names[what]}.{kind}"
        (self._do_pdf if kind == "pdf" else self._do_svg)(
            [self.harness], name, only)

    def export_system(self, kind: str) -> None:
        """El esquema del modo Sistema en una hoja."""
        if self.project.system.is_empty():
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Export"),
                QCoreApplication.translate("MainWindow", "The system is empty: there is nothing to export."))
            return
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        path, _ = QFileDialog.getSaveFileName(
            self, QCoreApplication.translate("MainWindow", "Export system diagram"),
            f"{self.project.name} - {QCoreApplication.translate('MainWindow', 'system')}.{kind}",
            QCoreApplication.translate("MainWindow", "PDF (*.pdf)") if kind == "pdf"
            else QCoreApplication.translate("MainWindow", "SVG (*.svg)"))
        if not path:
            return
        try:
            pdfexport.export_system(
                self.project.system, path, self._pdf_fields_base(),
                svg=kind == "svg", page_name=o["page_name"],
                landscape=o["landscape"], template=template,
                **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(
                self, QCoreApplication.translate("MainWindow", "Error"),
                QCoreApplication.translate("MainWindow", "Could not export the system diagram:\n{0}")
                .format(exc))
            return
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "System diagram exported: {0}").format(path), 6000)

    def _do_svg(self, harnesses, suggested_name, only=None):
        """Exporta las mismas hojas que el PDF pero en SVG (si hay varias
        hojas se generan archivos numerados)."""
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        path, _ = QFileDialog.getSaveFileName(
            self, QCoreApplication.translate("MainWindow", "Export to SVG"), suggested_name,
            QCoreApplication.translate("MainWindow", "SVG (*.svg)"))
        if not path:
            return
        try:
            files = pdfexport.export_svg(
                harnesses, path, self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **{**self._pdf_text_opts(), **(only or {})})
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not export the SVG:\n{0}")
                                 .format(exc))
            return
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "SVG exported ({0} sheet/s): {1}")
            .format(len(files), files[0]), 6000)

    def _pdf_fields_base(self) -> dict:
        return {"project": self.project.name, "author": self.project.author,
                "version": self.project.version, "logo": self.project.logo}

    def _pdf_text_opts(self) -> dict:
        """Opciones de impresión configurables: tamaños de texto y qué hojas
        se incluyen (BOM inicial / tabla de corte). Las usan el PDF, el SVG
        y las dos vistas previas."""
        return {
            "bom_pt": theme.saved_pdf_bom_pt(),
            "title_scale": theme.saved_pdf_title_pct() / 100.0,
            "diagram_scale": theme.saved_pdf_diagram_pct() / 100.0,
            "include_bom": theme.saved_pdf_include_bom(),
            "include_cut": theme.saved_pdf_include_cut(),
            "include_build": theme.saved_pdf_include_build(),
            "include_crimp": theme.saved_pdf_include_crimp(),
        }

    def _pdf_options(self):
        """Muestra el diálogo de opciones (tamaño/orientación/plantilla) y
        devuelve ``(opciones, template)`` o ``None`` si se cancela."""
        opt = PdfExportDialog(self, page_name=self.page_name,
                              landscape=self.landscape)
        if not opt.exec():
            return None
        o = opt.result_options()
        if o["svg_path"]:
            try:
                template = FrameTemplate.from_svg(o["svg_path"])
            except Exception as exc:
                QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                     QCoreApplication.translate("MainWindow", "Could not read the SVG "
                                             "template:\n{0}").format(exc))
                return None
        else:
            template = FrameTemplate.generic(self.project.logo)
        return o, template

    def _do_pdf(self, harnesses, suggested_name, only=None):
        # el PDF hereda el tamaño/orientación de hoja configurados
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        path, _ = QFileDialog.getSaveFileName(
            self, QCoreApplication.translate("MainWindow", "Export to PDF"), suggested_name,
            QCoreApplication.translate("MainWindow", "PDF (*.pdf)"))
        if not path:
            return
        try:
            pdfexport.export_pdf(
                harnesses, path, self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **{**self._pdf_text_opts(), **(only or {})})
        except Exception as exc:
            QMessageBox.critical(
                self, QCoreApplication.translate("MainWindow", "Error"),
                QCoreApplication.translate("MainWindow", "Could not export the PDF:\n{0}").format(exc))
            return
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "PDF exported ({0} assembly/ies): {1}")
            .format(len(harnesses), path), 6000)

    # ----- manual de instalación (modo Instalación) -------------------
    def _install_panels(self):
        panels = [p for p in self.project.panels
                  if p.devices or p.wires or p.cables]
        if not panels:
            QMessageBox.information(
                self, QCoreApplication.translate("MainWindow", "Installation manual"),
                QCoreApplication.translate("MainWindow", "The project has no panel with devices or wiring "
                        "yet. Create one in Installation mode (F6)."))
        return panels

    def _do_install(self, kind: str) -> None:
        """Manual de fabricación de las planchas: vista general + BOM y una
        hoja por paso de cableado (PDF, SVG o vista previa)."""
        panels = self._install_panels()
        if not panels:
            return
        if kind != "preview" and not self._drc_gate(panels):
            return
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        kw = dict(page_name=o["page_name"], landscape=o["landscape"],
                  template=template, **self._pdf_text_opts())
        kw["term_wires"] = lambda pn: (self._terminal_spec(pn).wires
                                       if self._terminal_spec(pn) else 1)
        try:
            if kind == "preview":
                pdfexport.preview_install_pdf(self, panels,
                                              self._pdf_fields_base(), **kw)
                return
            ext = ".pdf" if kind == "pdf" else ".svg"
            flt = QCoreApplication.translate("MainWindow", "PDF (*.pdf)") if kind == "pdf" else \
                QCoreApplication.translate("MainWindow", "SVG (*.svg)")
            path, _ = QFileDialog.getSaveFileName(
                self, QCoreApplication.translate("MainWindow", "Export installation manual"),
                f"{self.project.name} - {QCoreApplication.translate("MainWindow", 'installation')}{ext}", flt)
            if not path:
                return
            if kind == "pdf":
                pdfexport.export_install_pdf(panels, path,
                                             self._pdf_fields_base(), **kw)
                msg = path
            else:
                files = pdfexport.export_install_svg(
                    panels, path, self._pdf_fields_base(), **kw)
                msg = QCoreApplication.translate("MainWindow", "{0} sheet/s: {1}").format(len(files), files[0])
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not export the installation "
                                         "manual:\n{0}").format(exc))
            return
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Installation manual exported: {0}").format(msg), 6000)

    def preview_install_manual(self) -> None:
        self._do_install("preview")

    def export_install_pdf(self) -> None:
        self._do_install("pdf")

    def export_install_svg(self) -> None:
        self._do_install("svg")

    def preview_assembly_pdf(self):
        """Vista previa de impresión del ensamblaje activo (mismas páginas que
        el PDF). Desde el diálogo se puede imprimir o guardar como PDF."""
        res = self._pdf_options()
        if not res:
            return
        o, template = res
        try:
            pdfexport.preview_pdf(
                self, [self.harness], self._pdf_fields_base(),
                page_name=o["page_name"], landscape=o["landscape"],
                template=template, **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(self, QCoreApplication.translate("MainWindow", "Error"),
                                 QCoreApplication.translate("MainWindow", "Could not generate the "
                                         "preview:\n{0}").format(exc))
