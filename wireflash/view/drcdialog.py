"""Diálogo DRC (verificación de reglas), en el estilo de KiCad.

No modal: se deja abierto mientras se corrige. Pestaña de violaciones con
filtros por severidad, agrupadas por tipo de regla (o por ensamblaje /
plancha); clic = ir al problema, que en el lienzo lleva una flecha del
color de su severidad. Clic derecho: excluir esa violación o todas las de
su tipo, con un comentario, o cambiar la severidad de la regla. Pestañas
de severidades por regla (error / aviso / información / ignorar) y de
pruebas ignoradas y tipos excluidos. Todo se guarda en el proyecto.
Informe en texto.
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
    QInputDialog,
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
        top = QHBoxLayout()
        top.addWidget(QLabel(self.tr("Group by:")))
        self.group_by = QComboBox()
        self.group_by.addItem(self.tr("Type of violation"), "type")
        self.group_by.addItem(self.tr("Location"), "scope")
        self.group_by.currentIndexChanged.connect(self._populate)
        top.addWidget(self.group_by)
        top.addStretch(1)
        v.addLayout(top)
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

        # --- pruebas ignoradas y tipos excluidos --------------------------
        iw = QWidget()
        iv = QVBoxLayout(iw)
        iv.addWidget(QLabel(self.tr(
            "Rules set to “Ignore” are not checked. Excluded types are "
            "checked but their violations are listed as exclusions, with "
            "your comment.")))
        self.ignored = QTreeWidget()
        self.ignored.setHeaderLabels([self.tr("Rule"), self.tr("State"),
                                      self.tr("Comment")])
        self.ignored.setRootIsDecorated(False)
        self.ignored.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.ignored.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ignored.customContextMenuRequested.connect(self._ignored_menu)
        iv.addWidget(self.ignored, 1)
        b_restore = QPushButton(self.tr("Check it again"))
        b_restore.clicked.connect(self._restore_selected_rule)
        iv.addWidget(b_restore, 0, Qt.AlignLeft)
        self.tabs.addTab(iw, self.tr("Ignored Tests"))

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
            self._loose = R.normalize_settings(getattr(self, "_loose", None))
            return self._loose
        st = getattr(self.project, "drc_settings", None)
        if not isinstance(st, dict):
            st = {}
            self.project.drc_settings = st
        return R.normalize_settings(st)

    def _fill_rules(self) -> None:
        sev = self._settings()["severities"]
        names = [(R.ERROR, self.tr("Error")), (R.WARNING, self.tr("Warning")),
                 (R.INFO, self.tr("Info")), (R.IGNORE, self.tr("Ignore"))]
        rows = []
        for cat, cat_label in R.CATEGORIES:
            codes = [c for c in R.RULES if R.RULE_CATEGORY.get(c) == cat]
            if codes:
                rows.append((None, cat_label))
                rows += [(c, "") for c in codes]
        rows += [(c, "") for c in R.RULES if c not in R.RULE_CATEGORY]
        self.rules.setRowCount(len(rows))
        for row, (code, cat_label) in enumerate(rows):
            if code is None:
                it = QTableWidgetItem(_tr_drc(cat_label))
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                it.setFlags(Qt.ItemIsEnabled)
                self.rules.setItem(row, 0, it)
                self.rules.setCellWidget(row, 1, None)
                self.rules.setSpan(row, 0, 1, 2)
                continue
            default, desc = R.RULES[code]
            it = QTableWidgetItem("    " + _tr_drc(desc))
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
        self._fill_ignored()

    def _fill_ignored(self) -> None:
        st = self._settings()
        self.ignored.clear()
        for code, (default, desc) in R.RULES.items():
            state = comment = None
            if st["severities"].get(code) == R.IGNORE:
                state, comment = self.tr("Ignored (not checked)"), ""
            elif code in st["excluded_rules"]:
                state = self.tr("Excluded")
                comment = st["excluded_rules"][code]
            if state is None:
                continue
            it = QTreeWidgetItem([_tr_drc(desc), state, comment])
            it.setData(0, _ROLE, code)
            it.setToolTip(0, code)
            self.ignored.addTopLevelItem(it)

    def _ignored_menu(self, pos) -> None:
        it = self.ignored.itemAt(pos)
        if it is None:
            return
        code = it.data(0, _ROLE)
        m = QMenu(self)
        m.addAction(self.tr("Check it again"),
                    lambda: self._restore_rule(code))
        if code in self._settings()["excluded_rules"]:
            m.addAction(self.tr("Edit comment…"),
                        lambda: self._exclude_type(code, edit=True))
        m.exec(self.ignored.viewport().mapToGlobal(pos))

    def _restore_selected_rule(self) -> None:
        it = self.ignored.currentItem()
        if it is not None:
            self._restore_rule(it.data(0, _ROLE))

    def _restore_rule(self, code: str) -> None:
        st = self._settings()
        if st["severities"].get(code) == R.IGNORE:
            st["severities"].pop(code, None)
        R.unexclude_rule(st, code)
        self._fill_rules()
        self.settings_changed.emit()
        self._after_exclusion_change(rerun=True)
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
        return R.is_excluded(issue, self._settings())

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
        by_type = self.group_by.currentData() != "scope"
        st = self._settings()
        groups: dict = {}
        for issue in self.issues:
            exc = self.excluded(issue)
            if exc and not self.f_excl.isChecked():
                continue
            if not exc and not show.get(issue.severity, True):
                continue
            key = issue.code if by_type else (issue.scope_kind, issue.scope)
            parent = groups.get(key)
            if parent is None:
                if by_type:
                    label = _tr_drc(R.rule_title(issue.code))
                else:
                    label = self._scope_label(issue)
                parent = QTreeWidgetItem([label])
                f = parent.font(0)
                f.setBold(True)
                parent.setFont(0, f)
                parent.setData(0, _ROLE + 1, issue.code if by_type else "")
                if by_type:
                    parent.setIcon(0, _dot(_SEV_COLOR.get(
                        issue.severity, "#9e9e9e")))
                    parent.setToolTip(0, issue.code)
                self.tree.addTopLevelItem(parent)
                groups[key] = parent
            sev_label = {R.ERROR: self.tr("Error"),
                         R.WARNING: self.tr("Warning"),
                         R.INFO: self.tr("Info")}.get(issue.severity, "")
            text = issue.text(_tr_drc)
            if by_type:
                text = f"{text}  ·  {self._scope_label(issue)}"
            else:
                text = f"{sev_label}: {text}"
            if exc:
                text = self.tr("[excluded] ") + text
            it = QTreeWidgetItem([text])
            it.setIcon(0, _dot(_SEV_COLOR["excluded" if exc
                                          else issue.severity]))
            it.setToolTip(0, f"{sev_label} · "
                          + _tr_drc(R.rule_title(issue.code)))
            if exc:
                it.setForeground(0, QBrush(QColor("#9e9e9e")))
                comment = R.exclusion_comment(issue, st)
                if comment:
                    c = QTreeWidgetItem(["💬 " + comment])
                    f = c.font(0)
                    f.setItalic(True)
                    c.setFont(0, f)
                    c.setForeground(0, QBrush(QColor("#9e9e9e")))
                    c.setData(0, _ROLE, issue)
                    it.addChild(c)
            it.setData(0, _ROLE, issue)
            parent.addChild(it)
        for parent in groups.values():
            n = parent.childCount()
            parent.setText(0, f"{parent.text(0)} ({n})")
        self.tree.expandAll()

    def select_issue(self, issue: R.Issue) -> None:
        """Marca en la lista la violación (p. ej. al hacer clic en su flecha
        del lienzo)."""
        self.tabs.setCurrentIndex(0)
        if self.excluded(issue) and not self.f_excl.isChecked():
            self.f_excl.setChecked(True)
        elif not self.excluded(issue):
            box = {R.ERROR: self.f_err, R.WARNING: self.f_warn,
                   R.INFO: self.f_info}.get(issue.severity)
            if box is not None and not box.isChecked():
                box.setChecked(True)
        k = issue.key()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                it = top.child(j)
                other = it.data(0, _ROLE)
                if other is not None and other.key() == k:
                    self.tree.setCurrentItem(it)
                    self.tree.scrollToItem(it)
                    return

    # ----- interacción -----------------------------------------------------
    def _on_click(self, it: QTreeWidgetItem, _col: int = 0) -> None:
        issue = it.data(0, _ROLE)
        if issue is not None:
            self.navigate.emit(issue)

    def _context_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None:
            return
        issue = it.data(0, _ROLE)
        code = issue.code if issue is not None else it.data(0, _ROLE + 1)
        if not code:
            return
        st = self._settings()
        rule = _tr_drc(R.rule_title(code))
        m = QMenu(self)
        if issue is not None:
            if issue.key() in st["exclusions"]:
                m.addAction(self.tr("Edit exclusion comment…"),
                            lambda: self._exclude(issue, edit=True))
                m.addAction(self.tr("Remove exclusion"),
                            lambda: self._set_excluded(issue, False))
            elif code not in st["excluded_rules"]:
                m.addAction(self.tr("Exclude this violation…"),
                            lambda: self._exclude(issue))
        if code in st["excluded_rules"]:
            m.addAction(self.tr("Edit comment of the excluded type…"),
                        lambda: self._exclude_type(code, edit=True))
            m.addAction(self.tr("Check all “{0}” violations again").format(
                rule), lambda: self._restore_rule(code))
        else:
            m.addAction(self.tr("Exclude all “{0}” violations…").format(rule),
                        lambda: self._exclude_type(code))
        m.addSeparator()
        sub = m.addMenu(self.tr("Severity of “{0}”").format(rule))
        cur = st["severities"].get(code, R.RULES.get(code, (R.WARNING,))[0])
        for sev, label in ((R.ERROR, self.tr("Error")),
                           (R.WARNING, self.tr("Warning")),
                           (R.INFO, self.tr("Info")),
                           (R.IGNORE, self.tr("Ignore"))):
            a = sub.addAction(label)
            a.setCheckable(True)
            a.setChecked(sev == cur)
            a.triggered.connect(lambda _=False, s=sev: self._rule_to(code, s))
        if issue is not None:
            m.addSeparator()
            m.addAction(self.tr("Copy"),
                        lambda: QApplication.clipboard().setText(
                            issue.text(_tr_drc)))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _ask_comment(self, title: str, current: str = ""):
        """Comentario de la exclusión (None = cancelado)."""
        text, ok = QInputDialog.getMultiLineText(
            self, title, self.tr("Why is it excluded? (optional)"), current)
        return text if ok else None

    def _exclude(self, issue: R.Issue, edit: bool = False) -> None:
        st = self._settings()
        cur = st["comments"].get(issue.key(), "") if edit else ""
        text = self._ask_comment(self.tr("Exclude violation"), cur)
        if text is None:
            return
        R.exclude(st, issue, text)
        self.settings_changed.emit()
        self._after_exclusion_change()

    def _exclude_type(self, code: str, edit: bool = False) -> None:
        st = self._settings()
        cur = st["excluded_rules"].get(code, "") if edit else ""
        text = self._ask_comment(self.tr("Exclude all “{0}” violations")
                                 .format(_tr_drc(R.rule_title(code))), cur)
        if text is None:
            return
        R.exclude_rule(st, code, text)
        self.settings_changed.emit()
        self._fill_ignored()
        self._after_exclusion_change()

    def _after_exclusion_change(self, rerun: bool = False) -> None:
        if rerun and self.issues:
            self.run()
            return
        self._populate()
        self.results_changed.emit(self.active_issues())

    def _rule_to(self, code: str, sev: str) -> None:
        self._set_severity(code, sev)
        self._fill_rules()

    def _set_excluded(self, issue: R.Issue, on: bool,
                      comment: str = "") -> None:
        st = self._settings()
        if on:
            R.exclude(st, issue, comment)
        else:
            R.unexclude(st, issue)
        self.settings_changed.emit()
        self._after_exclusion_change()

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
            if self.excluded(issue):
                comment = R.exclusion_comment(issue, self._settings())
                if comment:
                    lines.append(f"    ; {comment}")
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
