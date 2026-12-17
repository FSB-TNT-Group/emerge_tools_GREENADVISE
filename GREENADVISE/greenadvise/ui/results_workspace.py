"""The four result panels (output series, financial, CO₂, analysis report) and the run list behind them.

UI Phase 2: every finished run is one RunResult (core/run_result.py) in `main_window.runs`; each panel shows one tab
per run, the tabs of the four panels stay on the same run, and the financial/CO₂ panels show grouped tables
(core/report.py) instead of "label: value" text lines.
"""
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QTabWidget, QPushButton, QHBoxLayout, QGridLayout, QTreeWidget, QTreeWidgetItem,
    QMenu, QMessageBox, QFrame, QLabel, QSizePolicy, QScrollArea, QStackedWidget
)
from PyQt5.QtCore import Qt, QEvent
import numpy as np
from greenadvise.ui.plots import PlottingHandler
from greenadvise.ui import theme as theme
from greenadvise.ui import icons
from greenadvise.ui.input_workspace import _InputDelegate as _RowDelegate     # same rows as the inputs panel
from greenadvise.core import kpi as kpi
from greenadvise.core import report as report
from greenadvise.core.run_result import RunResult


# ── building blocks ─────────────────────────────────────────────────────────────
class _ResultPanel(QWidget):
    """Titled sub-panel with a placeholder page and one tab per run."""
    TITLE = ""
    PLACEHOLDER = ""
    ROLE = "subPanel"
    HEADER_ROLE = "subHeader"
    HEADER_HEIGHT = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _body(self, inner_layout):
        """Widgets under the tabs (subclasses add buttons)."""

    def _build_ui(self):
        self.tabs = QTabWidget(documentMode=True, tabPosition=QTabWidget.North)
        self.tabs.setMinimumHeight(40)

        container = QWidget()
        theme.set_role(container, self.ROLE)
        container_layout = QVBoxLayout(container)
        m = 1 if self.ROLE == "card" else 0
        container_layout.setContentsMargins(m, m, m, m)
        container_layout.setSpacing(0)

        header = QWidget()
        header.setFixedHeight(self.HEADER_HEIGHT)
        theme.set_role(header, self.HEADER_ROLE)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(12 if self.ROLE == "card" else 8, 0, 8, 0)
        title = QLabel(self.TITLE)
        theme.set_role(title, "panelTitle")
        hl.addWidget(title)
        container_layout.addWidget(header)

        self._content_stack = QStackedWidget()
        ph = QLabel(self.PLACEHOLDER)
        ph.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        ph.setWordWrap(True)
        theme.set_role(ph, "placeholder")
        self._content_stack.addWidget(ph)

        inner = QWidget()
        theme.set_role(inner, "panelBody")
        il = QVBoxLayout(inner)
        il.setContentsMargins(6, 6, 6, 6)
        il.setSpacing(4)
        il.addWidget(self.tabs)
        self._body(il)
        self._content_stack.addWidget(inner)
        container_layout.addWidget(self._content_stack, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(container)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def setup_layout(self):
        """Kept for main_app; styles come from theme.py."""

    def _add_tab(self, widget, name):
        if self._content_stack.currentIndex() == 0:
            self._content_stack.setCurrentIndex(1)
        self.tabs.addTab(widget, name)

    def _remove_tab(self, index):
        if 0 <= index < self.tabs.count():
            w = self.tabs.widget(index)
            self.tabs.removeTab(index)
            if w is not None:
                w.deleteLater()
        if self.tabs.count() == 0:
            self._content_stack.setCurrentIndex(0)


# icons of the table groups and of the result-series groups (same line icons as the configured-inputs panel)
GROUP_ICON = {
    "Annual benefit": ("euro", theme.PRIMARY),
    "Investment over 20 years": ("chart", theme.TEXT_2),
    "Energy": ("bolt", theme.ENERGY["electricity"]),
    "Information": ("list", theme.MUTED),
    "Run": ("list", theme.MUTED),
    "CO₂ saved per year, by term": ("leaf", theme.PRIMARY),
    "Before and after": ("cloud", theme.ENERGY["co2"]),
    "Value": ("euro", theme.ENERGY["price"]),
    "Factors and notes": ("list", theme.MUTED),
}
SERIES_ICON = {
    "generation": ("sun", theme.ENERGY["pv"]),
    "battery": ("battery", theme.ENERGY["storage"]),
    "grid": ("bolt", theme.ENERGY["grid"]),
    "heat": ("flame", theme.ENERGY["heat"]),
    "demand": ("bolt", theme.ENERGY["electricity"]),
    "prices": ("euro", theme.ENERGY["price"]),
    "money": ("euro", theme.TEXT_2),
    "other": ("list", theme.MUTED),
}
# savings / earnings / costs: dot of a B line or CO₂ term, and the bars of the B chart (plots.CATEGORY_COLORS)
CATEGORY_COLORS = PlottingHandler.CATEGORY_COLORS


def _dot(color, size=8):
    d = QLabel()
    d.setFixedSize(size, size)
    d.setStyleSheet(f"background: {color}; border-radius: {size // 2}px; border: none;")
    return d


class ResultTable(QScrollArea):
    """Grouped table: group header with icon; rows with a coloured dot (savings / earnings / costs), a wrapping
    label and the number with its unit (core.report groups)."""

    def __init__(self, groups, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        theme.set_role(body, "panelBody")
        grid = QGridLayout(body)
        grid.setContentsMargins(6, 4, 10, 8)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(0, 8)
        r = 0
        self.rows = []                     # (group, label, value, style) for tests and copy
        self.dots = []                     # (label, category) of the rows with a dot
        for title, rows in groups:
            if not rows:
                continue
            head = QWidget()
            theme.set_role(head, "resultGroupRow")
            head.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)     # never wider than the panel
            head.setMinimumWidth(0)
            hl = QHBoxLayout(head)
            hl.setContentsMargins(0, 8, 0, 3)
            hl.setSpacing(6)
            icon_name, icon_color = GROUP_ICON.get(title, ("list", theme.MUTED))
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, icon_color, 14))
            hl.addWidget(ic)
            ht = QLabel(title.upper())
            theme.set_role(ht, "resultGroup")
            hl.addWidget(ht)
            hl.addStretch(1)
            grid.addWidget(head, r, 0, 1, 3)
            r += 1
            if title == report.B_GROUP:                       # small legend of the dots (the CO₂ labels say it)
                legend = QWidget()                            # own row: next to the title it cut the title off
                legend.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                ll = QHBoxLayout(legend)
                ll.setContentsMargins(20, 0, 0, 4)
                ll.setSpacing(6)
                for cat in report.CATEGORIES:
                    if any(report.row_category(title, lb, v, s) == cat for lb, v, s in rows):
                        ll.addWidget(_dot(CATEGORY_COLORS[cat], 7))
                        lg = QLabel(report.CATEGORY_LABEL[cat])
                        theme.set_role(lg, "resultLegend")
                        ll.addWidget(lg)
                ll.addStretch(1)
                grid.addWidget(legend, r, 0, 1, 3)
                r += 1
            for label, value, style in rows:
                self.rows.append((title, label, value, style))
                if style == "warning":
                    w = QLabel(label)
                    w.setWordWrap(True)
                    theme.set_role(w, "resultWarning")
                    grid.addWidget(w, r, 0, 1, 3)
                    r += 1
                    continue
                cat = report.row_category(title, label, value, style)
                if cat:
                    self.dots.append((label, cat))
                    grid.addWidget(_dot(CATEGORY_COLORS[cat]), r, 0, Qt.AlignTop | Qt.AlignHCenter)
                lab = QLabel(label)
                lab.setWordWrap(True)
                lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
                val = QLabel(value)
                val.setAlignment(Qt.AlignRight | Qt.AlignTop)
                val.setTextInteractionFlags(Qt.TextSelectableByMouse)
                role = {"total": "resultTotal", "muted": "resultMuted"}.get(style, "resultLabel")
                theme.set_role(lab, role)
                theme.set_role(val, role + "Value" if role != "resultLabel" else "resultValue")
                grid.addWidget(lab, r, 1)
                grid.addWidget(val, r, 2)
                r += 1
        grid.setRowStretch(r, 1)
        self.setWidget(body)


class KpiCards(QWidget):
    """Headline numbers of one run as cards (core.report.headline); a leading ✓ / ✗ in a note is coloured."""

    def __init__(self, cards, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.cards = cards
        for title, value, note in cards:
            card = QFrame()
            theme.set_role(card, "kpiCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(1)
            t = QLabel(title)
            theme.set_role(t, "kpiTitle")
            v = QLabel(value)
            theme.set_role(v, "kpiValue")
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if note[:1] in ("✓", "✗"):
                color = theme.PRIMARY if note[0] == "✓" else theme.DANGER
                n = QLabel(f"<span style='color:{color}; font-weight:700;'>{note[0]}</span>{note[1:]}")
                n.setTextFormat(Qt.RichText)
            else:
                n = QLabel(note)
            n.setWordWrap(True)
            theme.set_role(n, "kpiNote")
            cl.addWidget(t)
            cl.addWidget(v)
            cl.addWidget(n)
            cl.addStretch(1)
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            lay.addWidget(card)


# ── the four panels ─────────────────────────────────────────────────────────────
class OptimizationWorkspaceManager(_ResultPanel):
    TITLE = "OPTIMIZATION RESULTS"
    PLACEHOLDER = ("No optimization results yet.\n\n"
                   "To run the optimization:\n\n"
                   "  1.  Configure your system inputs using the\n"
                   "       toolbar buttons (Generation, Storage,\n"
                   "       Demand, Prices, Emissions).\n\n"
                   "  2.  Click  ▶ Start Optimization  in the toolbar.\n\n"
                   "Results will appear here as tabs — one tab\n"
                   "per optimization run.\n\n"
                   "Select items and use the plot buttons below\n"
                   "to visualize time-series results.")

    def __init__(self, parent=None):
        self.result_lists = []             # one QTreeWidget per run (grouped series)
        super().__init__(parent)
        self.installEventFilter(self)

    def _body(self, il):
        hint = QLabel("Select one or more series above, then plot them. Double-click a series to plot it.")
        hint.setWordWrap(True)
        theme.set_role(hint, "hint")
        il.addWidget(hint)
        row = QHBoxLayout()
        b1 = QPushButton("Plot together")
        b1.setToolTip("Select items in the list above, then click to overlay them on one chart")
        b1.clicked.connect(self._plot_selected_combined)
        b2 = QPushButton("Plot separately")
        b2.setToolTip("Select items in the list above, then click to show each in its own chart")
        b2.clicked.connect(self._plot_selected_separate)
        row.addWidget(b1)
        row.addWidget(b2)
        il.addLayout(row)
        self.tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(self._show_tab_context_menu)

    def show_run(self, run):
        """Series grouped like the configured inputs: header with icon, two-line rows with the energy-colour dot
        and the year total (or mean for prices and storage content)."""
        tree = QTreeWidget()
        tree.setHeaderHidden(True)
        tree.setRootIsDecorated(False)
        tree.setIndentation(0)
        tree.setMouseTracking(True)
        tree.setSelectionMode(QTreeWidget.MultiSelection)
        tree.setItemDelegate(_RowDelegate(tree))
        tree.itemDoubleClicked.connect(lambda item, _c=0: self._open_item(item))
        tree.setContextMenuPolicy(Qt.CustomContextMenu)
        tree.customContextMenuRequested.connect(lambda pos: self._show_context_menu(tree, pos))
        tree.installEventFilter(self)
        grouped = {key: [] for key, _ in report.SERIES_GROUPS}
        for key, val in run.series.items():
            grouped[report.series_group(str(key))].append((str(key), val))
        for gkey, gtitle in report.SERIES_GROUPS:
            if not grouped[gkey]:
                continue
            icon_name, icon_color = SERIES_ICON[gkey]
            header = QTreeWidgetItem([gtitle])
            header.setData(0, Qt.UserRole + 1, "header")
            header.setData(0, Qt.DecorationRole, icons.pixmap(icon_name, icon_color, 16))
            header.setFlags(Qt.ItemIsEnabled)
            tree.addTopLevelItem(header)
            for name, val in grouped[gkey]:
                row = QTreeWidgetItem([name])
                row.setData(0, Qt.UserRole, val)
                row.setData(0, Qt.UserRole + 1, "item")
                row.setData(0, Qt.UserRole + 4, theme.ENERGY.get(report.series_family(name), theme.MUTED))
                row.setData(0, Qt.UserRole + 5, report.series_summary(name, val))
                row.setToolTip(0, f"{name}\n{report.series_unit(name)} per hour · double-click to plot")
                tree.addTopLevelItem(row)
        self.result_lists.append(tree)
        self._add_tab(tree, run.name)

    @staticmethod
    def _series_items(tree):
        return [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).data(0, Qt.UserRole + 1) == "item"]

    def _open_item(self, item):
        if item is None or item.data(0, Qt.UserRole + 1) != "item":
            return
        value, title = item.data(0, Qt.UserRole), item.text(0)
        if isinstance(value, (list, np.ndarray)) and len(value) == report.HOURS:
            PlottingHandler._show_array_popup(self, value, title)
        else:
            PlottingHandler._show_text_popup(self, value, title)

    def _remove_tab(self, index):
        if 0 <= index < len(self.result_lists):
            self.result_lists.pop(index)
        super()._remove_tab(index)

    def get_selected_inputs(self, index=None):
        runs = getattr(self.window(), "runs", [])
        index = self.tabs.currentIndex() if index is None else index
        return runs[index].selected_inputs if 0 <= index < len(runs) else {}

    def _get_selected_data(self):
        i = self.tabs.currentIndex()
        if not 0 <= i < len(self.result_lists):
            return {}
        return {it.text(0): it.data(0, Qt.UserRole) for it in self.result_lists[i].selectedItems()
                if it.data(0, Qt.UserRole + 1) == "item"}

    def _close_tab(self, index):
        win = self.window()
        if hasattr(win, "runs"):
            remove_run(win, index)                 # remove the run from all four result panels
        else:
            self._remove_tab(index)

    def _show_tab_context_menu(self, pos):
        index = self.tabs.tabBar().tabAt(pos)
        if index >= 0:
            menu = QMenu(self)
            delete_action = menu.addAction("Delete Optimization Tab")
            if menu.exec_(self.tabs.mapToGlobal(pos)) == delete_action:
                self._close_tab(index)

    @staticmethod
    def _remove_series(tree, item):
        """Remove one series row (and its group header when it was the last one in the group)."""
        idx = tree.indexOfTopLevelItem(item)
        if idx < 0 or item.data(0, Qt.UserRole + 1) != "item":
            return
        tree.takeTopLevelItem(idx)
        prev = tree.topLevelItem(idx - 1) if idx > 0 else None
        nxt = tree.topLevelItem(idx) if idx < tree.topLevelItemCount() else None
        if prev is not None and prev.data(0, Qt.UserRole + 1) == "header" and (
                nxt is None or nxt.data(0, Qt.UserRole + 1) == "header"):
            tree.takeTopLevelItem(idx - 1)

    def _show_context_menu(self, tree, pos):
        item = tree.itemAt(pos)
        if item is not None and item.data(0, Qt.UserRole + 1) == "item":
            menu = QMenu(self)
            delete_action = menu.addAction("Delete")
            if menu.exec_(tree.viewport().mapToGlobal(pos)) == delete_action:
                self._remove_series(tree, item)

    def _plot_selected_combined(self):
        data = self._get_selected_data()
        if not data:
            QMessageBox.warning(self, "No Selection", "Please select results to plot.")
            return
        PlottingHandler._show_multi_series_popup(self, data)

    def _plot_selected_separate(self):
        data = self._get_selected_data()
        if not data:
            QMessageBox.warning(self, "No Selection", "Please select results to plot separately.")
            return
        PlottingHandler.show_multi_series_separate_popup(self, data)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            for tree in self.result_lists:
                if not tree.geometry().contains(tree.mapFromGlobal(event.globalPos())):
                    tree.clearSelection()
        elif event.type() == QEvent.KeyPress and isinstance(obj, QTreeWidget) and event.key() == Qt.Key_Delete:
            item = obj.currentItem()
            if item is not None:
                self._remove_series(obj, item)
                return True
        return super().eventFilter(obj, event)


class FinancialWorkspaceManager(_ResultPanel):
    TITLE = "FINANCIAL ANALYSIS"
    ROLE = "subPanelRight"
    PLACEHOLDER = ("Financial results will appear here\nafter running the optimization.\n\n"
                   "This panel shows per run:\n\n"
                   "  •  Annual benefit: savings, earnings, costs\n"
                   "  •  Investment (CAPEX) and operation (OPEX)\n"
                   "  •  Return on investment (ROI) and payback\n"
                   "  •  Self-sufficiency\n\n"
                   "Results are calculated over a 20-year period.")

    def show_run(self, run):
        self._add_tab(ResultTable(report.financial_groups(run.financial)), run.name)

    def _calculate_financials(self, optimization_results, metadata, selected_inputs):
        """Agreed reported benefit B, OPEX/CAPEX, ROI, payback, bill check, self-sufficiency (see kpi.py)."""
        return kpi.financials(optimization_results, metadata, selected_inputs)


class EmissionsWorkspaceManager(_ResultPanel):
    TITLE = "CO₂ EMISSIONS ANALYSIS"
    ROLE = "subPanelRightTop"
    PLACEHOLDER = ("Emissions analysis will appear here\nafter running the optimization.\n\n"
                   "This panel shows per run:\n\n"
                   "  •  CO₂ saved, by term\n"
                   "  •  CO₂ before & after the investment\n"
                   "  •  Value of the CO₂ saved and health benefit\n\n"
                   "Make sure to configure CO₂ and Externalities\n"
                   "and the Previous system before running.")

    def show_run(self, run):
        self._add_tab(ResultTable(report.emission_groups(run.emissions)), run.name)

    def _calculate_emissions(self, optimization_results, metadata, selected_inputs):
        """CO2 and health per term, one CO2 price (see kpi.py)."""
        return kpi.emissions(optimization_results, metadata, selected_inputs)


class OptimizationTextAnalysisManager(_ResultPanel):
    TITLE = "ANALYSIS REPORT"
    ROLE = "card"
    HEADER_ROLE = "panelHeader"
    HEADER_HEIGHT = 36
    PLACEHOLDER = ("The analysis report will appear here\nafter running the optimization.\n\n"
                   "This section includes:\n\n"
                   "  •  Headline numbers: benefit, ROI, investment,\n"
                   "     self-sufficiency, CO₂\n"
                   "  •  Pie charts: self-sufficiency, annual benefit, CO₂\n"
                   "  •  Annual benefit by term (chart)\n"
                   "  •  Profitability, energy performance,\n"
                   "     annual financial summary, system diagnostics\n"
                   "  •  Stochastic scenario analysis (if used)\n"
                   "  •  CO₂, health and external costs\n\n"
                   "One report tab is generated per optimization run.")

    def show_run(self, run):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        theme.set_role(body, "panelBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(10)
        lay.addWidget(KpiCards(report.headline(run.financial, run.emissions)))
        pies = report.pies(run.financial, run.emissions)
        if pies:
            lay.addWidget(PlottingHandler.pie_charts(pies))
        terms = report.benefit_terms(run.financial)
        if terms:
            lay.addWidget(PlottingHandler.benefit_chart(terms, run.financial.get("_benefit", 0.0)))
        text = QLabel(self._generate_text_analysis(run.financial, run.emissions, run.results, run.name))
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(text)
        lay.addStretch(1)
        scroll.setWidget(body)
        self._add_tab(scroll, run.name)

    def _generate_text_analysis(self, financial, emissions, optimization_results, tab_name="this optimization"):
        """Report text (Qt rich text): numbered section bands, highlighted numbers by meaning (report.HIGHLIGHT:
        blue investment, green savings / earnings / saved, orange costs and grid imports, red failures, grey neutral),
        tinted banners for verdicts and diagnostics (V1.2.1, user 2026-12-06)."""

        def safe_array(key):
            val = optimization_results.get(key)
            return val if isinstance(val, np.ndarray) and val.shape == (8760,) else np.zeros(8760)

        total_cost = financial.get("Total Cost [€]", 0)
        payback = financial.get("Payback Time [years]", "∞")
        roi = financial.get("ROI (20 years) [%]")
        capex = financial.get("Total CAPEX [€]", 0)
        opex_year = financial.get("Total OPEX [€/year]", 0)
        opex_20 = financial.get("Total OPEX (20 years) [€]", 0)
        benefit = financial.get("_benefit", financial.get("Annual benefit [€]", 0))
        paid_back = isinstance(payback, (int, float)) and payback <= 20

        heating_demand = np.sum(safe_array("Heating Demand"))
        cooling_demand = np.sum(safe_array("Cooling Demand"))
        unmet_elec = np.sum(safe_array("Unmet Electricity Demand"))
        unmet_heat = np.sum(safe_array("Unmet Heating Demand"))
        unmet_cool = np.sum(safe_array("Unmet Cooling Demand"))
        pv_lost = np.sum(safe_array("PV Lost"))
        wind_lost = np.sum(safe_array("Wind Lost"))
        unmet_buffer = np.sum(safe_array("Unmet Solar Collector → Buffer Tank"))

        co2_saved = emissions.get("_co2_saved_kg", 0)
        co2_eur = emissions.get("_co2_saved_eur", 0)
        co2_pct = emissions.get("CO₂ reduction [%]", "n/a")
        co2_before = emissions.get("CO₂ before (no investment) [kg]", 0)
        co2_after = emissions.get("CO₂ after (grid imports + old heating still used) [kg]", 0)
        health_eur = emissions.get("_health_eur", 0)

        ink, ink2 = theme.TEXT, theme.TEXT_2
        HL = report.HIGHLIGHT
        number = [0]

        def hl(text, kind):
            """A highlighted number: tinted background, dark text of the same hue, never wrapped."""
            bg, fg = HL[kind]
            return (f"<span style='background-color:{bg}; color:{fg}; font-weight:bold; white-space:nowrap;'>"
                    f"&#8202;{text}&#8202;</span>")

        def money(value, unit="€", positive="green", negative="red"):
            return hl(report.fmt(value, unit), positive if not isinstance(value, (int, float)) or value >= 0
                      else negative)

        def section(title, numbered=True):
            """Section band: blue accent bar + blue tinted band with the (numbered) title."""
            if numbered:
                number[0] += 1
                title = f"{number[0]} · {title}"
            bg, fg = HL["band"]
            return (f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-top:14px; margin-bottom:4px;'>"
                    f"<tr><td width='4' bgcolor='{report.SECTION_BAR}'></td>"
                    f"<td bgcolor='{bg}' style='padding:4px 8px; color:{fg}; font-weight:bold; font-size:11px;'>"
                    f"{title}</td></tr></table>")

        def banner(text, kind, mark):
            bg, fg = HL[kind]
            bar = {"green": theme.PRIMARY, "orange": theme.WARNING, "red": theme.DANGER}.get(kind, fg)
            return (f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-top:2px; margin-bottom:2px;'>"
                    f"<tr><td width='3' bgcolor='{bar}'></td>"
                    f"<td bgcolor='{bg}' style='padding:3px 8px; color:{fg};'><b>{mark}</b> {text}</td></tr></table>")

        def ok(text):
            return banner(text, "green", "✓")

        def warn(text):
            return banner(text, "orange", "!")

        def alert(text):
            return banner(text, "red", "✗")

        def note(text, color):
            return f"<p style='margin:4px 0 4px 8px; color:{color};'>{text}</p>"

        def row(label, value_html, extra="", strong=False):
            extra_td = f"<td style='padding:2px 0 2px 12px; color:{ink2};'>{extra}</td>" if extra else ""
            lab = f"<b style='color:{ink};'>{label}</b>" if strong else label
            return (f"<tr><td style='padding:2px 16px 2px 8px; color:{ink2};'>{lab}</td>"
                    f"<td style='padding:2px 0; text-align:right;'>{value_html}</td>{extra_td}</tr>")

        tbl_open, tbl_close = "<table cellspacing='0'>", "</table>"
        html = f"<div style='color:{ink}; font-size:12px;'>"

        # profitability
        html += section("PROFITABILITY")
        if paid_back:
            html += ok(f"The investment of <b>{report.fmt(total_cost, '€')}</b> (20 years, CAPEX + OPEX) is paid back "
                       f"after <b>{report.fmt(payback, 'years')}</b>.")
        else:
            html += alert(f"The investment of <b>{report.fmt(total_cost, '€')}</b> (20 years, CAPEX + OPEX) is not paid "
                          "back within 20 years. Try lower technology costs, other capacities or another tariff.")
        html += tbl_open
        html += row("Capital expenditure (CAPEX)", hl(report.fmt(capex, "€"), "blue"))
        html += row("Operating expenses (OPEX)", hl(report.fmt(opex_year, "€/year"), "blue"),
                    f"{report.fmt(opex_20, '€')} over 20 years")
        html += row("Total investment (20 years)", hl(report.fmt(total_cost, "€"), "blue"))
        html += row("Annual benefit", money(benefit, "€/year"))
        if isinstance(roi, (int, float)):
            html += row("Return on investment (20 years)", hl(report.fmt(roi, "%"), "green" if roi >= 0 else "red"))
        html += row("Payback period", hl(report.fmt(payback, "years") if isinstance(payback, (int, float))
                                         else "not paid back", "green" if paid_back else "red"))
        html += tbl_close
        for w in financial.get("_warnings", []):
            html += warn(w)

        # energy performance
        perf = report.energy_performance(financial)
        if perf:
            kinds = {"Demand covered by own supply (self-sufficiency)": "green",
                     "Demand imported from the grid": "orange", "RES generation used on site": "green",
                     "Annual heating cost": "green"}
            html += section("ENERGY PERFORMANCE")
            html += tbl_open
            for label, value, extra in perf:
                html += row(label, hl(value, kinds.get(label, "grey")), extra)
            html += tbl_close

        # annual financial summary
        html += section("ANNUAL FINANCIAL SUMMARY")
        html += tbl_open
        for label, value in report.benefit_summary(financial):
            kind = "orange" if label.startswith("Costs") else ("green" if value >= 0 else "red")
            html += row(label, hl(report.fmt(value, "€"), kind))
        html += row("Annual benefit", money(benefit, "€"), strong=True)
        g2l = financial.get("Info: Grid → Load, paid with and without the investment [€]")
        if isinstance(g2l, (int, float)):
            html += row("Info: Grid → Load", hl(report.fmt(g2l, "€"), "grey"),
                        "paid with and without the investment, not in the benefit")
        html += tbl_close

        # diagnostics
        html += section("SYSTEM DIAGNOSTICS")
        if unmet_elec == 0:
            html += ok("All electricity demand is met.")
        else:
            html += alert(f"Unmet electricity demand: <b>{report.fmt(unmet_elec, 'kWh')}</b>. "
                          "Consider larger capacities or a higher grid limit.")
        if heating_demand != 0 or cooling_demand != 0:
            if unmet_heat == 0 and unmet_cool == 0:
                html += ok("All heating and cooling demand is met by the new system.")
            else:
                if unmet_heat != 0:
                    html += warn(f"Heating not covered by the new system: <b>{report.fmt(unmet_heat, 'kWh')}</b> "
                                 "(the old heating covers it; its fuel is not counted as saved).")
                if unmet_cool != 0:
                    html += alert(f"Unmet cooling: <b>{report.fmt(unmet_cool, 'kWh')}</b>.")
            if unmet_buffer != 0:
                html += warn(f"Solar collector heat not used: <b>{report.fmt(unmet_buffer, 'kWh')}</b> "
                             "(buffer tank full or no heat demand). A larger tank or a smaller collector uses more of it.")
        if pv_lost != 0 or wind_lost != 0:
            parts = [f"PV <b>{report.fmt(pv_lost, 'kWh')}</b>" if pv_lost else "",
                     f"wind <b>{report.fmt(wind_lost, 'kWh')}</b>" if wind_lost else ""]
            html += warn(f"Curtailed generation: {', '.join(p for p in parts if p)} (grid limit reached, battery "
                         "full and demand met).")

        # stochastic
        ss_exp = optimization_results.get("stoch_profit_expected")
        if ss_exp is not None:
            ss_min = optimization_results.get("stoch_profit_min", ss_exp)
            ss_max = optimization_results.get("stoch_profit_max", ss_exp)
            ss_p10 = optimization_results.get("stoch_profit_p10", ss_exp)
            ss_p90 = optimization_results.get("stoch_profit_p90", ss_exp)
            n_sc = optimization_results.get("stoch_n_scenarios", 0)
            true_vss = optimization_results.get("stoch_true_vss")
            eev = optimization_results.get("stoch_eev")
            ev_mean = optimization_results.get("stoch_ev_profit_mean")
            html += section(f"STOCHASTIC SCENARIO ANALYSIS ({n_sc} SCENARIOS)" if n_sc else
                            "STOCHASTIC SCENARIO ANALYSIS")
            spread = ss_max - ss_min
            html += tbl_open
            html += row("Expected annual benefit", money(ss_exp))
            html += row("Best-case scenario", money(ss_max))
            html += row("Worst-case scenario", money(ss_min))
            html += row("Central 80 % range (P10 – P90)",
                        hl(f"{report.fmt(ss_p10, '€')} – {report.fmt(ss_p90, '€')}", "grey"))
            if spread > 0:
                html += row("Year-to-year spread (best − worst)", hl(report.fmt(spread, "€"), "grey"))
            html += tbl_close
            if spread > 0:
                html += note(f"Depending on the weather year, the annual benefit ranges from {report.fmt(ss_min, '€')} "
                             f"to {report.fmt(ss_max, '€')}. In 8 out of 10 likely weather years it falls between "
                             f"{report.fmt(ss_p10, '€')} and {report.fmt(ss_p90, '€')}.", ink)
            if true_vss is not None and eev is not None:
                html += tbl_open
                if ev_mean is not None:
                    html += row("EV: mean-year optimum on the mean year", hl(report.fmt(ev_mean, "€"), "grey"),
                                "deterministic optimum for average weather")
                html += row("EEV: mean-year schedule on all scenarios", hl(report.fmt(eev, "€"), "grey"),
                            "fixed schedule applied to variable weather")
                html += row("VSS = expected − EEV", money(true_vss, positive="green", negative="orange"),
                            "value of planning for uncertainty")
                html += tbl_close
                if true_vss > 50:
                    html += ok(f"Planning for weather uncertainty gives {report.fmt(true_vss, '€')} per year more than "
                               "the schedule optimised for one average year.")
                elif true_vss >= -50:
                    html += ok("The stochastic and the mean-year schedules perform about the same here: the dispatch "
                               "is not sensitive to weather variability in this case.")
                else:
                    html += warn(f"The mean-year schedule does better than the stochastic one in this run "
                                 f"(VSS {report.fmt(true_vss, '€')}).")
                html += note("The EEV replay is a simplified check, not an optimisation; read the VSS with care.", ink2)

        # CO2 and health
        if co2_saved != 0 or health_eur != 0:
            html += section("CO₂ AND HEALTH")
            html += tbl_open
            if co2_saved != 0:
                pct = (f"{report.fmt(co2_pct, '%')} less than without the investment"
                       if isinstance(co2_pct, (int, float)) else "")
                html += row("CO₂ saved", hl(report.fmt(co2_saved, "kg"), "green" if co2_saved > 0 else "red"), pct)
                html += row("CO₂ before → after",
                            hl(f"{report.fmt(co2_before, 'kg')} → {report.fmt(co2_after, 'kg')}", "grey"),
                            "after = all grid imports + old heating still used")
                html += row("Value of the CO₂ saved", money(co2_eur))
            if health_eur != 0:
                html += row("Health benefit (particulate matter + toxicity)", money(health_eur),
                            "climate change is counted once, in the CO₂ value")
            html += tbl_close

        ext = report.external_costs(emissions)
        if ext:
            html += section("EXTERNAL COSTS PER YEAR")
            html += ("<table cellspacing='0'><tr>"
                     + "".join(f"<td style='padding:2px 16px 2px 8px; color:{ink2}; text-align:{al};'>{h}</td>"
                               for h, al in (("", "left"), ("Before", "right"), ("After", "right"),
                                             ("Saved", "right")))
                     + "</tr>")
            for name, b, a, s in ext:
                lab = f"<b style='color:{ink};'>{name}</b>" if name == "Total" else name
                html += (f"<tr><td style='padding:2px 16px 2px 8px; color:{ink2};'>{lab}</td>"
                         + "".join(f"<td style='padding:2px 0 2px 16px; text-align:right;'>{hl(report.fmt(x, '€'), k)}</td>"
                                   for x, k in ((b, "orange"), (a, "orange"), (s, "green" if s >= 0 else "red")))
                         + "</tr>")
            html += "</table>"
            tb, ts = ext[-1][1], ext[-1][3]
            pct = f" ({report.fmt(100 * ts / tb, '%')} less)" if tb > 0 else ""
            html += note(f"Climate change = CO₂ × CO₂ price, the same value as above, counted once{pct}.", ink2)

        # what the numbers mean
        if ext or co2_saved != 0:
            html += section("ABOUT THESE NUMBERS", numbered=False)
            html += note("External costs are damages that energy prices do not include: health care and lost working "
                         "days caused by air pollution (particulate matter, toxic substances) and the cost of climate "
                         "change. The values above are what society pays for the electricity and heat used, before and "
                         "after the investment.", ink2)
            html += note("Electricity generated and used locally replaces grid imports and old heating, and with them "
                         "the emissions and external costs they cause. Electricity sold to the grid also replaces other "
                         "generation, but that credit is not counted here (shown as information in the CO₂ panel).", ink2)
        html += "</div>"
        return html


# ── runs: one RunResult per finished optimisation, one tab per panel ────────────
def _panels(main_window):
    return [main_window.output_workspace, main_window.financial_workspace,
            main_window.emissions_workspace, main_window.text_analysis_workspace]


def _link_tabs(main_window):
    """Selecting a run in one panel selects it in the other three."""
    if getattr(main_window, "_tabs_linked", False):
        return
    main_window._tabs_linked = True
    panels = _panels(main_window)

    def follow(index):
        for p in panels:
            if p.tabs.currentIndex() != index and 0 <= index < p.tabs.count():
                p.tabs.blockSignals(True)
                p.tabs.setCurrentIndex(index)
                p.tabs.blockSignals(False)

    for p in panels:
        p.tabs.currentChanged.connect(follow)


def remove_run(main_window, index):
    """Remove run `index` (tab position) from the run list and every result panel."""
    runs = getattr(main_window, "runs", [])
    if 0 <= index < len(runs):
        runs.pop(index)
    for panel in _panels(main_window):
        panel._remove_tab(index)


def next_run_name(main_window):
    """'Optimization n' with n counting up for the whole session (names no longer repeat after a delete)."""
    n = getattr(main_window, "_run_counter", 0) + 1
    main_window._run_counter = n
    return f"Optimization {n}"


def add_run(main_window, results_dict, metadata, selected_inputs):
    """Compute the run's reported numbers once and show it in all four panels; on any failure nothing is added."""
    name = next_run_name(main_window)
    if metadata.get("sweep_size_kwh") is not None:                  # opened from the battery size sweep
        name += f" (sweep: {metadata['sweep_size_kwh']:g} kWh, {metadata.get('sweep_power_kw', 0):g} kW)"
    run = RunResult.compute(name, results_dict, metadata, selected_inputs)       # raises before anything is shown
    if not hasattr(main_window, "runs"):
        main_window.runs = []
    _link_tabs(main_window)
    panels = _panels(main_window)
    before = [p.tabs.count() for p in panels]
    try:
        for p in panels:
            p.show_run(run)
    except Exception:
        for p, n in zip(panels, before):
            while p.tabs.count() > n:
                p._remove_tab(p.tabs.count() - 1)
        raise
    main_window.runs.append(run)
    for p in panels:
        p.tabs.setCurrentIndex(p.tabs.count() - 1)
    return name
