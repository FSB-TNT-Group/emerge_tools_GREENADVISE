"""Battery size sweep: results window (summary, two charts, table, open a battery as a run, Excel)."""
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
    """A few lines: the best battery, the flat range, and when the best is no battery or at the edge of the grid."""
    b = sweep.best(points)
    if b is None:
        return "No battery could be solved."
    if b.capacity_kwh == 0:
        return (f"A battery does not pay off at {settings.capex_per_kwh:g} €/kWh and {settings.capex_per_kw:g} €/kW "
                f"for this system (best: no battery, net value over {kpi.YEARS} years {report.fmt(b.net_20y, '€')}).")
    lo, hi = sweep.flat_range(points)
    text = (f"Most profitable battery: <b>{b.capacity_kwh:g} kWh, {b.power_kw:g} kW</b> (net value over {kpi.YEARS} "
            f"years: {'+' if b.net_20y > 0 else ''}{report.fmt(b.net_20y, '€')}). "
            f"Capacities from {lo:g} to {hi:g} kWh are within 5 % of the best.")
    if b.capacity_kwh >= settings.e_max:
        text += "<br><b>The best capacity is the largest one tried: the optimum may be above 'To'.</b>"
    if b.power_kw >= settings.p_max:
        text += ("<br><b>The best power is the largest one tried.</b>" + (
            " Power has no CapEX (0 €/kW), so more power is never worse: enter a CapEX per kW to find the best power."
            if settings.capex_per_kw == 0 else " The optimum may be above 'To'."))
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
        self._plot_grid(fig.add_subplot(1, 2, 2))
        layout.addWidget(FigureCanvas(fig), 2)

        self.table = self._table()
        layout.addWidget(self.table, 3)

        row = QHBoxLayout()
        open_btn = QPushButton("Open selected battery as run")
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

    def _best_per_capacity(self):
        """For each capacity the point with the best power."""
        out = {}
        for p in self._ok():
            if p.capacity_kwh not in out or p.net_20y > out[p.capacity_kwh].net_20y:
                out[p.capacity_kwh] = p
        return [out[e] for e in sorted(out)]

    def _plot_net(self, ax):
        pts = self._best_per_capacity()
        x, y = [p.capacity_kwh for p in pts], [p.net_20y for p in pts]
        _style_axes(ax)
        if pts:
            lo, hi = sweep.flat_range(self.points)
            ax.axvspan(lo - 0.5, hi + 0.5, color=SERIES_COLORS[2], alpha=0.12, label="within 5 % of the best")
            ax.plot(x, y, color=SERIES_COLORS[0], marker="o", markersize=3, linewidth=1.6)
            ax.plot([self.best.capacity_kwh], [self.best.net_20y], "o", color=SERIES_COLORS[1], markersize=8,
                    label=f"best: {self.best.capacity_kwh:g} kWh, {self.best.power_kw:g} kW")
            ax.yaxis.set_major_formatter(_number_formatter(y))
        if self.entered_kwh > 0:                       # none when the battery was saved for a sweep only
            ax.axvline(self.entered_kwh, color="#52606D", linestyle="--", linewidth=1,
                       label=f"entered: {self.entered_kwh:g} kWh")
        ax.axhline(0, color="#52606D", linewidth=0.6)
        ax.set_title(f"Net value over {kpi.YEARS} years (best power per capacity)", fontsize=10)
        ax.set_xlabel("Battery capacity [kWh]", fontsize=9)
        ax.set_ylabel("€", fontsize=9)
        ax.legend(fontsize=8, frameon=False)

    def _plot_grid(self, ax):
        """Net value of every capacity × power (the 0 kWh run has no power and is not in it)."""
        import numpy as np
        pts = [p for p in self._ok() if p.capacity_kwh > 0]
        caps = sorted({p.capacity_kwh for p in pts})
        pows = sorted({p.power_kw for p in pts})
        ax.set_title(f"Net value over {kpi.YEARS} years [€]", fontsize=10)
        ax.set_xlabel("Battery capacity [kWh]", fontsize=9)
        ax.set_ylabel("Battery power [kW]", fontsize=9)
        if not pts:
            return
        z = np.full((len(pows), len(caps)), np.nan)
        for p in pts:
            z[pows.index(p.power_kw), caps.index(p.capacity_kwh)] = p.net_20y
        lim = float(np.nanmax(np.abs(z))) or 1.0
        im = ax.imshow(z, origin="lower", aspect="auto", cmap="RdYlGn", vmin=-lim, vmax=lim)
        ax.figure.colorbar(im, ax=ax, format=_number_formatter(z[~np.isnan(z)]))
        step = max(1, len(caps) // 10)
        ax.set_xticks(range(0, len(caps), step), [f"{c:g}" for c in caps[::step]], fontsize=8)
        step = max(1, len(pows) // 10)
        ax.set_yticks(range(0, len(pows), step), [f"{q:g}" for q in pows[::step]], fontsize=8)
        if self.best is not None and self.best.capacity_kwh > 0:
            ax.plot(caps.index(self.best.capacity_kwh), pows.index(self.best.power_kw), "*", color="#1F2933",
                    markersize=12, label="best")
            ax.legend(fontsize=8, frameon=False, loc="upper left")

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
            sel, meta = sweep.make_inputs(self.selected_inputs, self.metadata, p.capacity_kwh, p.power_kw,
                                          self.settings)
            meta.pop("Battery Sweep", None)
            meta["model_type"] = "deterministic"
            meta["sweep_size_kwh"], meta["sweep_power_kw"] = p.capacity_kwh, p.power_kw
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
