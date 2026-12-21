"""Reportes y vista previa del Diagrama.

Las tablas de BOM, corte y netlist del ensamblaje activo, el tamaño de su
letra, y la vista previa del PDF con su paginado.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from . import pdf_export as pdfexport
from ..model import fields, reports
from ..view import theme
from ..view.templates import FrameTemplate
from .modes import Mode


class ReportsDockMixin:
    """Reportes y vista previa del Diagrama en MainWindow.

    Solo se usa mezclada en MainWindow, cuyo estado usa (proyecto,
    ensamblaje activo, escenas…). Los textos se traducen en el contexto
    "MainWindow" para que valgan las traducciones existentes."""

    def _build_reports_dock(self) -> None:
        self.tabs = QTabWidget()
        self.bom_table = QTableWidget()
        self.cut_table = QTableWidget()
        self.net_table = QTableWidget()
        for t in (self.bom_table, self.cut_table, self.net_table):
            t.setEditTriggers(QTableWidget.NoEditTriggers)
            t.horizontalHeader().setStretchLastSection(True)
        self.tabs.addTab(self.bom_table, QCoreApplication.translate("MainWindow", "BOM"))
        self.tabs.addTab(self.cut_table, QCoreApplication.translate("MainWindow", "Cut list"))
        self.tabs.addTab(self.net_table, QCoreApplication.translate("MainWindow", "Netlist"))

        # barra superior: control de tamaño de letra de los reportes (sobre todo
        # para el BOM, donde a veces el texto no se alcanza a leer).
        bar = QWidget()
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(6, 2, 6, 2)
        hb.addWidget(QLabel(QCoreApplication.translate("MainWindow", "Text:")))
        self.report_pt_spin = QSpinBox()
        self.report_pt_spin.setRange(theme.MIN_REPORT_PT, theme.MAX_REPORT_PT)
        self.report_pt_spin.setValue(self._report_pt)
        self.report_pt_spin.setSuffix(" pt")
        self.report_pt_spin.setToolTip(
            QCoreApplication.translate("MainWindow", "Font size of the report tables"))
        self.report_pt_spin.valueChanged.connect(self._set_report_pt)
        hb.addWidget(self.report_pt_spin)
        hb.addStretch(1)

        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(self.tabs)

        dock = QDockWidget(QCoreApplication.translate("MainWindow", "Reports"), self)
        dock.setWidget(wrap)
        self._reports_dock = dock
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self._apply_report_font()

    # ----- vista previa de PDF (panel a la derecha) -------------------
    def _build_preview_dock(self) -> None:
        """Panel de vista previa del PDF (mismas páginas que la exportación),
        con navegación por hojas, a la derecha. Se abre con Ctrl+P."""
        from PySide6.QtPrintSupport import QPrinter, QPrintPreviewWidget

        self._preview_printer = QPrinter(QPrinter.HighResolution)
        self._preview = QPrintPreviewWidget(self._preview_printer)
        self._preview.setSinglePageViewMode()
        self._preview.paintRequested.connect(self._render_preview)
        self._preview.previewChanged.connect(self._update_preview_pagelabel)

        bar = QWidget(); hb = QHBoxLayout(bar)
        hb.setContentsMargins(6, 3, 6, 3); hb.setSpacing(4)
        b_prev = QPushButton("◀"); b_prev.setFixedWidth(30)
        b_prev.setToolTip(QCoreApplication.translate("MainWindow", "Previous sheet")); b_prev.clicked.connect(self._preview_prev)
        b_next = QPushButton("▶"); b_next.setFixedWidth(30)
        b_next.setToolTip(QCoreApplication.translate("MainWindow", "Next sheet")); b_next.clicked.connect(self._preview_next)
        self._pv_page = QLabel("—")
        b_zout = QPushButton("－"); b_zout.setFixedWidth(30)
        b_zout.clicked.connect(self._preview.zoomOut)
        b_zin = QPushButton("＋"); b_zin.setFixedWidth(30)
        b_zin.clicked.connect(self._preview.zoomIn)
        b_fit = QPushButton(QCoreApplication.translate("MainWindow", "Fit")); b_fit.clicked.connect(self._preview.fitInView)
        b_ref = QPushButton("⟳"); b_ref.setFixedWidth(30)
        b_ref.setToolTip(QCoreApplication.translate("MainWindow", "Refresh the preview"))
        b_ref.clicked.connect(self.refresh_preview)
        self._pv_all = QCheckBox(QCoreApplication.translate("MainWindow", "Whole project"))
        self._pv_all.toggled.connect(lambda _=False: self.refresh_preview())
        b_pdf = QPushButton(QCoreApplication.translate("MainWindow", "Save PDF…")); b_pdf.clicked.connect(self._preview_save_pdf)
        for wdg in (b_prev, b_next, self._pv_page):
            hb.addWidget(wdg)
        hb.addSpacing(10)
        for wdg in (b_zout, b_zin, b_fit, b_ref):
            hb.addWidget(wdg)
        hb.addStretch(1)
        hb.addWidget(self._pv_all); hb.addWidget(b_pdf)

        wrap = QWidget(); v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        v.addWidget(bar); v.addWidget(self._preview, 1)

        dock = QDockWidget(QCoreApplication.translate("MainWindow", "PDF preview"), self)
        dock.setWidget(wrap)
        self._preview_dock = dock
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self.tabifyDockWidget(self._reports_dock, dock)
        self._reports_dock.raise_()   # arranca mostrando Reportes

    def _render_preview(self, printer) -> None:
        """Callback de QPrintPreviewWidget: pinta las páginas (idénticas al PDF)."""
        assemblies = (self.project.assemblies if self._pv_all.isChecked()
                      else [self.harness])
        try:
            pdfexport.render_to_device(
                printer, assemblies, self._pdf_fields_base(),
                page_name=self.page_name, landscape=self.landscape,
                template=FrameTemplate.generic(self.project.logo),
                **self._pdf_text_opts())
        except Exception as exc:
            self.statusBar().showMessage(
                QCoreApplication.translate("MainWindow", "Could not generate the preview: {0}").format(exc), 5000)

    def refresh_preview(self) -> None:
        if not hasattr(self, "_preview"):
            return
        pdfexport.apply_page(self._preview_printer, self.page_name, self.landscape)
        self._preview.updatePreview()
        self._update_preview_pagelabel()

    def _update_preview_pagelabel(self) -> None:
        try:
            self._pv_page.setText(
                f"{self._preview.currentPage()} / {self._preview.pageCount()}")
        except Exception:
            self._pv_page.setText("—")

    def _preview_prev(self) -> None:
        self._preview.setCurrentPage(max(1, self._preview.currentPage() - 1))

    def _preview_next(self) -> None:
        self._preview.setCurrentPage(
            min(self._preview.pageCount(), self._preview.currentPage() + 1))

    def toggle_preview(self) -> None:
        """Muestra/enfoca el panel de vista previa y lo regenera (Ctrl+P)."""
        self._preview_dock.show()
        self._preview_dock.raise_()
        self.refresh_preview()

    def _preview_save_pdf(self) -> None:
        whole = self._pv_all.isChecked()
        assemblies = self.project.assemblies if whole else [self.harness]
        name = f"{self.project.name if whole else self.harness.name}.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, QCoreApplication.translate("MainWindow", "Save PDF"), name, QCoreApplication.translate("MainWindow", "PDF (*.pdf)"))
        if not path:
            return
        try:
            pdfexport.export_pdf(
                assemblies, path, self._pdf_fields_base(),
                page_name=self.page_name, landscape=self.landscape,
                template=FrameTemplate.generic(self.project.logo),
                **self._pdf_text_opts())
        except Exception as exc:
            QMessageBox.critical(
                self, QCoreApplication.translate("MainWindow", "Error"),
                QCoreApplication.translate("MainWindow", "Could not export the PDF:\n{0}").format(exc))
            return
        self.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "PDF exported: {0}").format(path), 6000)

    def _apply_report_font(self) -> None:
        f = QFont()
        f.setPointSize(self._report_pt)
        for t in (self.bom_table, self.cut_table, self.net_table):
            t.setFont(f)
            t.resizeColumnsToContents()
            t.resizeRowsToContents()

    def _set_report_pt(self, pt: int) -> None:
        self._report_pt = int(pt)
        theme.save_report_pt(self._report_pt)
        self._apply_report_font()

    def refresh_reports(self):
        if self._mode() is Mode.BUILD:
            self.build_widget.set_harness(self.harness)
        elif self._mode() is Mode.CRIMP:
            self.crimp_widget.set_harness(self.harness)
        self._fill_bom(self.bom_table, reports.bill_of_materials(self.harness))
        self._fill(self.cut_table,
                   [QCoreApplication.translate("MainWindow", "Cable"), QCoreApplication.translate("MainWindow", "Signal"), "AWG",
                    QCoreApplication.translate("MainWindow", "Color"), "mm", QCoreApplication.translate("MainWindow", "From"), QCoreApplication.translate("MainWindow", "To"),
                    QCoreApplication.translate("MainWindow", "Strip (mm)")],
                   [[r.cable, r.signal, r.gauge, r.color, f"{r.length_mm:g}",
                     r.from_end, r.to_end, r.strip_text]
                    for r in reports.cut_list(self.harness)])
        self._fill(self.net_table, ["Net", QCoreApplication.translate("MainWindow", "Pins")],
                   [[name, " , ".join(labels)]
                    for name, labels in reports.netlist(self.harness)])
        n, w, cab = (len(self.harness.connectors), len(self.harness.wires),
                     len(self.harness.cables))
        title_parts = [QCoreApplication.translate("MainWindow", "{0} connectors").format(n),
                       QCoreApplication.translate("MainWindow", "{0} cables").format(cab),
                       QCoreApplication.translate("MainWindow", "{0} wires").format(w)]
        self.setWindowTitle(
            f"WireFlash — {self.project.name}"
            f"{'*' if self.current_path is None else ''}"
            f"  ▸  {self.harness.name}  [{' · '.join(title_parts)}]")
        # mantiene fresca la etiqueta del ensamblaje activo en el dock
        if hasattr(self, "assembly_list"):
            it = self.assembly_list.item(self._active)
            if it is not None:
                it.setText(f"{self.harness.name}  ({n}c · {w}h)")
        self._update_project_label()

    def _fill(self, table, headers, rows):
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, val in enumerate(row):
                table.setItem(i, j, QTableWidgetItem(val))
        table.resizeColumnsToContents()
        table.resizeRowsToContents()

    def _fill_bom(self, table, rows):
        # campos de usuario (precio, proveedor…) como columnas extra
        keys = reports.bom_field_names(
            rows, fields.templates(getattr(self, "project", None)))
        headers = [QCoreApplication.translate("MainWindow", "Category"), QCoreApplication.translate("MainWindow", "Item"),
                   QCoreApplication.translate("MainWindow", "Description"), QCoreApplication.translate("MainWindow", "Qty"), QCoreApplication.translate("MainWindow", "Unit")] + keys
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        sub_fg = QBrush(QColor("#78909c"))
        sub_bg = QBrush(QColor(255, 255, 255, 8))
        for i, r in enumerate(rows):
            data = [r.category, r.item, r.description, str(r.qty), r.unit] \
                + [r.fields.get(k, "") for k in keys]
            for j, val in enumerate(data):
                it = QTableWidgetItem(val)
                if r.level == 1:
                    it.setForeground(sub_fg)
                    it.setBackground(sub_bg)
                table.setItem(i, j, it)
        table.resizeColumnsToContents()
        table.resizeRowsToContents()
