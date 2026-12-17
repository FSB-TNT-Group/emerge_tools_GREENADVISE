"""Battery size sweep: results window (summary, two charts, table, open a size as a run, Excel)."""
import math

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QFont
from PyQt5.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)

from greenadvise.core import kpi, report, sweep
from greenadvise.errors import show_error
from greenadvise.ui.plots import SERIES_COLORS, _number_formatter, _style_axes

BEST_BG = "#e3f4ea"


def _cell(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    return f"{v:,.2f}".replace("-", "−")


def summary(points, settings, entered_kwh):
    """One or two lines: the best size, the flat range, and when the best is 0 or at the upper end."""
    b = sweep.best(points)
    if b is None:
        return "No size could be solved."
    if b.capacity_kwh == 0:
        return (f"A battery does not pay off at {settings.capex_per_kwh:g} €/kWh for this system "
                f"(best: no battery, net value over {kpi.YEARS} years {report.fmt(b.net_20y, '€')}).")
    lo, hi = sweep.flat_range(points)
    text = (f"Most profitable size: <b>{b.capacity_kwh:g} kWh</b> (net value over {kpi.YEARS} years: "
            f"{'+' if b.net_20y > 0 else ''}{report.fmt(b.net_20y, '€')}). "
            f"Sizes from {lo:g} to {hi:g} kWh are within 5 % of the best.")
    if b.capacity_kwh >= settings.e_max:
        text += "<br><b>The best size is the largest one tried: the optimum may be above 'To'.</b>"
    if any(p.warnings for p in points):
        text += "<br>Rows marked ⚠ have warnings (hover over the capacity)."
    return text


class SweepResultsDialog(QDialog):
    def __init__(self, main_window, points, selected_inputs, metadata):
        super().__init__(main_window)
        self.main_window, self.points = main_window, points
        self.selected_inputs, self.metadata = selected_inputs, metadata
        self.settings = sweep.SweepSettings(**metadata["Battery Sweep"])
        self.entered_kwh = sweep.entered_battery(selected_inputs)[0]
        self.best = sweep.best(points)
        self.setWindowTitle("Battery size sweep: results")
        self.setModal(False)
        self.resize(1000, 820)

        layout = QVBoxLayout(self)
        text = QLabel(summary(points, self.settings, self.entered_kwh))
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        layout.addWidget(text)

        fig = Figure(figsize=(10, 3.2), tight_layout=True)
        self._plot_net(fig.add_subplot(1, 2, 1))
        self._plot_marginal(fig.add_subplot(1, 2, 2))
        layout.addWidget(FigureCanvas(fig), 2)

        self.table = self._table()
        layout.addWidget(self.table, 3)

        row = QHBoxLayout()
        open_btn = QPushButton("Open selected size as run")
        open_btn.clicked.connect(self.open_selected)
        export_btn = QPushButton("Export to Excel")
        export_btn.clicked.connect(self.export)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        for b in (open_btn, export_btn):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(close_btn)
        layout.addLayout(row)

    # ── charts ──────────────────────────────────────────────────────────────
    def _ok(self):
        return [p for p in self.points if p.ok]

    def _plot_net(self, ax):
        pts = self._ok()
        x, y = [p.capacity_kwh for p in pts], [p.net_20y for p in pts]
        _style_axes(ax)
        if pts:
            lo, hi = sweep.flat_range(self.points)
            ax.axvspan(lo - 0.5, hi + 0.5, color=SERIES_COLORS[2], alpha=0.12, label="within 5 % of the best")
            ax.plot(x, y, color=SERIES_COLORS[0], marker="o", markersize=3, linewidth=1.6)
            ax.plot([self.best.capacity_kwh], [self.best.net_20y], "o", color=SERIES_COLORS[1], markersize=8,
                    label=f"best: {self.best.capacity_kwh:g} kWh")
            ax.yaxis.set_major_formatter(_number_formatter(y))
        if self.entered_kwh > 0:                       # none when the battery was saved for a sweep only
            ax.axvline(self.entered_kwh, color="#52606D", linestyle="--", linewidth=1,
                       label=f"entered: {self.entered_kwh:g} kWh")
        ax.axhline(0, color="#52606D", linewidth=0.6)
        ax.set_title(f"Net value over {kpi.YEARS} years", fontsize=10)
        ax.set_xlabel("Battery capacity [kWh]", fontsize=9)
        ax.set_ylabel("€", fontsize=9)
        ax.legend(fontsize=8, frameon=False)

    def _plot_marginal(self, ax):
        pts = [p for p in self._ok() if not math.isnan(p.marginal_benefit)]
        x = [p.capacity_kwh for p in pts]
        _style_axes(ax)
        y1 = [p.marginal_benefit for p in pts]
        y2 = [sweep.battery_cost_per_year(p) for p in pts]
        ax.plot(x, y1, color=SERIES_COLORS[2], marker="o", markersize=3, linewidth=1.6,
                label="battery benefit per year")
        ax.plot(x, y2, color=SERIES_COLORS[1], linewidth=1.6,
                label=f"battery cost per year (CapEX × {kpi.BATTERY_REPLACEMENTS} / {kpi.YEARS})")
        if pts:
            ax.yaxis.set_major_formatter(_number_formatter(y1 + y2))
        ax.set_title("Battery benefit and cost per year", fontsize=10)
        ax.set_xlabel("Battery capacity [kWh]", fontsize=9)
        ax.set_ylabel("€/year", fontsize=9)
        ax.legend(fontsize=8, frameon=False)

    # ── table ───────────────────────────────────────────────────────────────
    def _table(self):
        t = QTableWidget(len(self.points), len(sweep.COLUMNS))
        t.setHorizontalHeaderLabels([c for c, _ in sweep.COLUMNS])
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.verticalHeader().setVisible(False)
        bold = QFont()
        bold.setBold(True)
        for r, p in enumerate(self.points):
            for c, (_, attr) in enumerate(sweep.COLUMNS):
                text = _cell(getattr(p, attr))
                if c == 0 and p.warnings:
                    text = "⚠ " + text
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == 0 and p.warnings:
                    item.setToolTip("\n".join(p.warnings))
                if p is self.best:
                    item.setBackground(QBrush(QColor(BEST_BG)))
                    item.setFont(bold)
                t.setItem(r, c, item)
        t.resizeColumnsToContents()
        if self.best is not None:
            t.selectRow(self.points.index(self.best))
        return t

    # ── actions ─────────────────────────────────────────────────────────────
    def selected_point(self):
        rows = self.table.selectionModel().selectedRows()
        return self.points[rows[0].row()] if rows else self.best

    def open_selected(self):
        """Ordinary deterministic run of the chosen size, through the usual progress window and add_run."""
        p = self.selected_point()
        if p is None:
            return
        from greenadvise.optimization.deterministic import OptimizationInputPreparator, OptimizationPopup
        try:
            sel, meta = sweep.make_inputs(self.selected_inputs, self.metadata, p.capacity_kwh, self.settings)
            meta.pop("Battery Sweep", None)
            meta["model_type"] = "deterministic"
            meta["sweep_size_kwh"] = p.capacity_kwh
            mw = self.main_window
            mw.selected_inputs, mw.input_metadata = sel, meta     # OptimizationPopup reads them from its parent
            OptimizationPopup(mw, OptimizationInputPreparator(sel)).exec_()
        except Exception as e:
            show_error(self, "Battery size sweep", e, "opening the selected size as a run")

    def export(self):
        from greenadvise.ui.export import export_sweep
        try:
            export_sweep(self, self.points, self.settings, "battery_sweep")
        except Exception as e:
            show_error(self, "Export Error", e, "exporting the battery size sweep")
