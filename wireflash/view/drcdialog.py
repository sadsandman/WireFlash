"""Diálogo DRC (verificación de reglas), en el estilo de KiCad.

No modal: se deja abierto mientras se corrige. Pestaña de violaciones con
filtros por severidad, agrupadas por ensamblaje/plancha; clic = ir al
problema; clic derecho = excluir / cambiar la severidad de la regla. Pestaña
de severidades por regla (error / aviso / información / ignorar). Las
exclusiones y severidades se guardan en el proyecto. Informe en texto.
"""

from __future__ import annotations

import datetime

from PySide6.QtCore import QCoreApplication, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model import drc as R

_ROLE = Qt.UserRole

_SEV_COLOR = {R.ERROR: "#d50000", R.WARNING: "#ff9100", R.INFO: "#1e88e5",
              "excluded": "#9e9e9e"}


def _tr_drc(text: str) -> str:
    return QCoreApplication.translate("drc", text)


def _dot(color: str) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QColor(color).darker(140))
    p.setBrush(QColor(color))
    p.drawEllipse(2, 2, 10, 10)
    p.end()
    return QIcon(pm)


class DrcDialog(QDialog):
    """``run_checks()`` lo inyecta la ventana: devuelve la lista de
    :class:`Issue` del proyecto. ``navigate`` pide ir al problema."""

    navigate = Signal(object)       # Issue
    results_changed = Signal(list)  # issues vigentes (para marcadores)
    settings_changed = Signal()     # severidades/exclusiones (proyecto sucio)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Design Rules Checker"))
        self.setModal(False)
        self.resize(760, 560)
        self.run_checks = None          # callable() -> list[Issue]
        self.project = None
        self.issues: list[R.Issue] = []

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # --- violaciones ------------------------------------------------
        vw = QWidget()
        v = QVBoxLayout(vw)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemClicked.connect(self._on_click)
        self.tree.itemDoubleClicked.connect(self._on_click)
        v.addWidget(self.tree, 1)
        flt = QHBoxLayout()
        flt.addWidget(QLabel(self.tr("Show:")))
        self.f_err = QCheckBox()
        self.f_warn = QCheckBox()
        self.f_info = QCheckBox()
        self.f_excl = QCheckBox()
        for cb, on in ((self.f_err, True), (self.f_warn, True),
                       (self.f_info, False), (self.f_excl, False)):
            cb.setChecked(on)
            cb.toggled.connect(self._populate)
            flt.addWidget(cb)
        flt.addStretch(1)
        v.addLayout(flt)
        self.tabs.addTab(vw, self.tr("Violations"))

        # --- severidades -------------------------------------------------
        sw = QWidget()
        s = QVBoxLayout(sw)
        s.addWidget(QLabel(self.tr(
            "Severity of each rule for this project. Ignored rules are not "
            "checked.")))
        self.rules = QTableWidget(0, 2)
        self.rules.setHorizontalHeaderLabels([self.tr("Rule"),
                                              self.tr("Severity")])
        self.rules.verticalHeader().setVisible(False)
        self.rules.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        s.addWidget(self.rules, 1)
        b_reset = QPushButton(self.tr("Restore defaults"))
        b_reset.clicked.connect(self._reset_severities)
        s.addWidget(b_reset, 0, Qt.AlignLeft)
        self.tabs.addTab(sw, self.tr("Rule Severities"))

        # --- botones --------------------------------------------------------
        bottom = QHBoxLayout()
        self.summary = QLabel()
        bottom.addWidget(self.summary, 1)
        b_save = QPushButton(self.tr("Save report…"))
        b_save.clicked.connect(self.save_report)
        b_run = QPushButton(self.tr("Run DRC"))
        b_run.setDefault(True)
        b_run.clicked.connect(self.run)
        b_close = QPushButton(self.tr("Close"))
        b_close.clicked.connect(self.close)
        bottom.addWidget(b_save)
        bottom.addWidget(b_run)
        bottom.addWidget(b_close)
        root.addLayout(bottom)
        self._update_filters()

    # ----- proyecto / ajustes --------------------------------------------
    def set_project(self, project) -> None:
        self.project = project
        self.issues = []
        self._fill_rules()
        self._populate()

    def _settings(self) -> dict:
        if self.project is None:
            return {"severities": {}, "exclusions": []}
        st = getattr(self.project, "drc_settings", None)
        if not isinstance(st, dict):
            st = {"severities": {}, "exclusions": []}
            self.project.drc_settings = st
        st.setdefault("severities", {})
        st.setdefault("exclusions", [])
        return st

    def _fill_rules(self) -> None:
        sev = self._settings()["severities"]
        self.rules.setRowCount(len(R.RULES))
        names = [(R.ERROR, self.tr("Error")), (R.WARNING, self.tr("Warning")),
                 (R.INFO, self.tr("Info")), (R.IGNORE, self.tr("Ignore"))]
        for row, (code, (default, desc)) in enumerate(R.RULES.items()):
            it = QTableWidgetItem(_tr_drc(desc))
            it.setFlags(Qt.ItemIsEnabled)
            it.setToolTip(code)
            self.rules.setItem(row, 0, it)
            cb = QComboBox()
            for key, label in names:
                cb.addItem(label, key)
            cb.setCurrentIndex(max(0, cb.findData(sev.get(code, default))))
            cb.currentIndexChanged.connect(
                lambda _=0, code=code, cb=cb: self._set_severity(
                    code, cb.currentData()))
            self.rules.setCellWidget(row, 1, cb)
        self.rules.resizeColumnToContents(1)

    def _set_severity(self, code: str, sev: str) -> None:
        st = self._settings()["severities"]
        if sev == R.RULES.get(code, (None,))[0]:
            st.pop(code, None)
        else:
            st[code] = sev
        self.settings_changed.emit()
        if self.issues:
            self.run()

    def _reset_severities(self) -> None:
        self._settings()["severities"].clear()
        self._fill_rules()
        self.settings_changed.emit()
        if self.issues:
            self.run()

    # ----- ejecución -------------------------------------------------------
    def run(self) -> None:
        if self.run_checks is None:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.issues = R.apply_settings(self.run_checks(), self._settings())
        finally:
            QApplication.restoreOverrideCursor()
        self._populate()
        self.results_changed.emit(self.active_issues())

    def excluded(self, issue: R.Issue) -> bool:
        return issue.key() in set(self._settings()["exclusions"])

    def active_issues(self) -> list[R.Issue]:
        return [i for i in self.issues if not self.excluded(i)]

    def _update_filters(self) -> None:
        act = self.active_issues()
        e, w, i = R.summary(act)
        x = len(self.issues) - len(act)
        self.f_err.setText(self.tr("Errors ({0})").format(e))
        self.f_warn.setText(self.tr("Warnings ({0})").format(w))
        self.f_info.setText(self.tr("Info ({0})").format(i))
        self.f_excl.setText(self.tr("Exclusions ({0})").format(x))
        if not self.issues:
            self.summary.setText(self.tr("Press “Run DRC” to check the "
                                         "project."))
        elif not e and not w:
            self.summary.setText("<span style='color:#2e7d32'><b>"
                                 + self.tr("No errors or warnings.")
                                 + "</b></span>")
        else:
            self.summary.setText(self.tr("{0} errors · {1} warnings").format(
                e, w))

    def _populate(self) -> None:
        self._update_filters()
        self.tree.clear()
        show = {R.ERROR: self.f_err.isChecked(),
                R.WARNING: self.f_warn.isChecked(),
                R.INFO: self.f_info.isChecked()}
        groups: dict = {}
        for issue in self.issues:
            exc = self.excluded(issue)
            if exc and not self.f_excl.isChecked():
                continue
            if not exc and not show.get(issue.severity, True):
                continue
            key = (issue.scope_kind, issue.scope)
            parent = groups.get(key)
            if parent is None:
                label = self._scope_label(issue)
                parent = QTreeWidgetItem([label])
                f = parent.font(0)
                f.setBold(True)
                parent.setFont(0, f)
                self.tree.addTopLevelItem(parent)
                groups[key] = parent
            sev_label = {R.ERROR: self.tr("Error"),
                         R.WARNING: self.tr("Warning"),
                         R.INFO: self.tr("Info")}.get(issue.severity, "")
            text = issue.text(_tr_drc)
            if exc:
                text = self.tr("[excluded] ") + text
            it = QTreeWidgetItem([f"{sev_label}: {text}"])
            it.setIcon(0, _dot(_SEV_COLOR["excluded" if exc
                                          else issue.severity]))
            it.setToolTip(0, _tr_drc(R.RULES.get(issue.code, ("", ""))[1]))
            if exc:
                it.setForeground(0, QBrush(QColor("#9e9e9e")))
            it.setData(0, _ROLE, issue)
            parent.addChild(it)
        self.tree.expandAll()

    # ----- interacción -----------------------------------------------------
    def _on_click(self, it: QTreeWidgetItem, _col: int = 0) -> None:
        issue = it.data(0, _ROLE)
        if issue is not None:
            self.navigate.emit(issue)

    def _context_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        issue = it.data(0, _ROLE) if it is not None else None
        if issue is None:
            return
        m = QMenu(self)
        if self.excluded(issue):
            m.addAction(self.tr("Remove exclusion"),
                        lambda: self._set_excluded(issue, False))
        else:
            m.addAction(self.tr("Exclude this violation"),
                        lambda: self._set_excluded(issue, True))
        m.addSeparator()
        rule = _tr_drc(R.RULES.get(issue.code, ("", issue.code))[1])
        for sev, label in ((R.ERROR, self.tr("Error")),
                           (R.WARNING, self.tr("Warning")),
                           (R.INFO, self.tr("Info")),
                           (R.IGNORE, self.tr("Ignore"))):
            a = m.addAction(self.tr("Change severity of “{0}” to {1}").format(
                rule, label))
            a.triggered.connect(lambda _=False, s=sev: self._rule_to(
                issue.code, s))
        m.addSeparator()
        m.addAction(self.tr("Copy"), lambda: QApplication.clipboard().setText(
            issue.text(_tr_drc)))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _rule_to(self, code: str, sev: str) -> None:
        self._set_severity(code, sev)
        self._fill_rules()

    def _set_excluded(self, issue: R.Issue, on: bool) -> None:
        exc = self._settings()["exclusions"]
        k = issue.key()
        if on and k not in exc:
            exc.append(k)
        elif not on and k in exc:
            exc.remove(k)
        self.settings_changed.emit()
        self._populate()
        self.results_changed.emit(self.active_issues())

    # ----- informe ---------------------------------------------------------
    def _scope_label(self, issue) -> str:
        if issue.scope_kind == "system":
            return self.tr("System")
        return (self.tr("Panel: {0}") if issue.scope_kind == "panel"
                else self.tr("Assembly: {0}")).format(issue.scope)

    def report_text(self) -> str:
        name = getattr(self.project, "name", "") if self.project else ""
        act = self.active_issues()
        e, w, i = R.summary(act)
        lines = [f"** {self.tr('DRC report')} — {name} **",
                 f"** {datetime.datetime.now():%Y-%m-%d %H:%M} **", "",
                 self.tr("{0} errors · {1} warnings · {2} info · {3} "
                         "excluded").format(e, w, i, len(self.issues)
                                            - len(act)), ""]
        for issue in self.issues:
            tag = "excluded" if self.excluded(issue) else issue.severity
            scope = self._scope_label(issue)
            lines.append(f"[{issue.code}] ({tag}) {scope}")
            lines.append(f"    {issue.text(_tr_drc)}")
        lines += ["", "** " + self.tr("End of report") + " **"]
        return "\n".join(lines)

    def save_report(self) -> None:
        if not self.issues:
            self.run()
        name = getattr(self.project, "name", "") or "drc"
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save DRC report"), f"{name}-drc.rpt",
            self.tr("DRC report (*.rpt);;Text (*.txt)"))
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.report_text())
