"""Charts of the result and input panels (UI Phase 2).

- Time series: one dialog for one or several series. Hourly view opens on one week with Week / Month / Year and
  ◀ ▶ to move, dates on the axis; monthly view uses calendar months (sum for energy and €, mean for prices and storage
  content). Series with different units go into separate stacked charts (never two y-scales on one chart).
- Colours: a single series uses its energy colour (theme.ENERGY); several series use the fixed categorical order
  below (checked for colour-blind separation), never cycled.
- Annual benefit by term: horizontal bars, savings/earnings and costs in two colours, value at every bar.
"""
import datetime as _dt

import numpy as np
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter
from PyQt5.QtCore import QDate, Qt
from PyQt5.QtWidgets import (QDateEdit, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSizePolicy,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

from greenadvise.core import report
from greenadvise.ui import theme

# categorical order for several series (light-mode slots of the validated reference palette)
SERIES_COLORS = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948")
# savings / earnings / costs: B chart bars and the dots of the financial and CO₂ tables (validated categorical slots)
CATEGORY_COLORS = {"savings": "#1baf7a", "earnings": "#2a78d6", "costs": "#eb6834"}
TOTAL = theme.TEXT
GRID, AXIS, INK, INK2 = "#e1e0d9", "#c3c2b7", theme.TEXT, theme.TEXT_2
YEAR = 2023                                       # display year of the 8,760-h series (non-leap)
_T0 = np.datetime64(f"{YEAR}-01-01T00:00")
HOUR_TIMES = _T0 + np.arange(report.HOURS).astype("timedelta64[h]")
SPANS = {"Week": 7 * 24, "Month": 30 * 24, "Year": report.HOURS}


def _style_axes(ax):
    ax.set_facecolor("#ffffff")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=8.5)
    ax.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def _number_formatter(values):
    span = float(np.nanmax(np.abs(values))) if np.size(values) else 0.0
    d = 0 if span >= 100 else (1 if span >= 1 else 3)
    return FuncFormatter(lambda v, _: f"{v:,.{d}f}".replace("-", "−"))


class PlottingHandler:
    CATEGORY_COLORS = CATEGORY_COLORS
    _last_start_hour = 0                       # remembered between dialogs, to compare series at the same time
    _last_span = 7 * 24                        # hours

    style_text = ""

    # ── item double-click (input and result lists) ─────────────────────────────
    @staticmethod
    def show_workspace_item_details(parent, item):
        value = item.data(Qt.UserRole)
        title = item.text()
        if isinstance(value, (list, np.ndarray)) and len(value) == report.HOURS:
            PlottingHandler._show_array_popup(parent, value, title)
        else:
            PlottingHandler._show_text_popup(parent, value, title)

    @staticmethod
    def _show_text_popup(parent, value, title):
        if isinstance(value, dict):
            dialog = QDialog(parent)
            dialog.setWindowTitle(title)
            layout = QVBoxLayout(dialog)
            table = QTableWidget()
            table.setColumnCount(2)
            table.setHorizontalHeaderLabels(["Key", "Value"])
            table.setRowCount(len(value))
            table.verticalHeader().setVisible(False)
            table.setEditTriggers(QTableWidget.NoEditTriggers)
            for row, (key, val) in enumerate(value.items()):
                table.setItem(row, 0, QTableWidgetItem(str(key)))
                table.setItem(row, 1, QTableWidgetItem(str(val)))
            table.resizeColumnsToContents()
            table.resizeRowsToContents()
            layout.addWidget(table)
            close_btn = QPushButton("Close")
            close_btn.clicked.connect(dialog.close)
            layout.addWidget(close_btn, alignment=Qt.AlignRight)
            dialog.resize(table.sizeHintForColumn(0) + table.sizeHintForColumn(1) + 60,
                          min(500, table.verticalHeader().length() + 100))
            dialog.exec_()
        else:
            msg = QMessageBox(parent)
            msg.setWindowTitle(title)
            msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
            msg.setText(str(value))
            msg.exec_()

    @staticmethod
    def _show_array_popup(parent, array, title):
        PlottingHandler._show_mode_choice_popup(parent, {title: array}, combined=True)

    @staticmethod
    def _plot_array(parent, array, title, mode="yearly"):
        PlottingHandler.timeseries_dialog(parent, {title: array}, mode, modal=True)

    @staticmethod
    def _plot_array_non_blocking(parent, array, title, mode="yearly"):
        PlottingHandler.timeseries_dialog(parent, {title: array}, mode, modal=False)

    @staticmethod
    def _show_multi_series_popup(parent, results_dict):
        PlottingHandler._show_mode_choice_popup(parent, results_dict, combined=True)

    @staticmethod
    def show_multi_series_separate_popup(parent, results_dict):
        PlottingHandler._show_mode_choice_popup(parent, results_dict, combined=False)

    @staticmethod
    def _show_mode_choice_popup(parent, results_dict, combined):
        dialog = QDialog(parent)
        dialog.setWindowTitle("Plot Options")
        dialog.setFixedSize(260, 150)
        layout = QVBoxLayout(dialog)
        hourly = QPushButton("Hourly values (opens on one week)")
        monthly = QPushButton("Monthly values (12 months)")
        layout.addWidget(hourly)
        layout.addWidget(monthly)

        def choose(mode):
            dialog.close()
            if combined:
                PlottingHandler.timeseries_dialog(parent, results_dict, mode, modal=True)
            else:
                for title, array in results_dict.items():
                    PlottingHandler.timeseries_dialog(parent, {title: array}, mode, modal=False)

        hourly.clicked.connect(lambda: choose("yearly"))
        monthly.clicked.connect(lambda: choose("monthly"))
        dialog.exec_()

    @staticmethod
    def _plot_multi_array(parent, results_dict, mode="yearly"):
        PlottingHandler.timeseries_dialog(parent, results_dict, mode, modal=True)

    # ── time-series dialog ──────────────────────────────────────────────────────
    @staticmethod
    def timeseries_dialog(parent, series, mode="yearly", modal=True):
        """One dialog for one or several 8,760-h series. mode: 'yearly' (hourly values) or 'monthly'."""
        clean = {}
        for name, values in series.items():
            arr = np.asarray(values)
            if not np.issubdtype(arr.dtype, np.number):
                try:
                    arr = arr.astype(float)
                except (TypeError, ValueError):
                    QMessageBox.critical(parent, "Invalid Data", f"'{name}' contains non-numeric values.")
                    return None
            if arr.shape != (report.HOURS,):
                QMessageBox.critical(parent, "Invalid Data", f"'{name}' does not contain 8760 hourly values.")
                return None
            clean[name] = arr.astype(float)
        if not clean:
            return None

        names = list(clean)
        title = names[0] if len(names) == 1 else f"{len(names)} series"
        hourly = mode != "monthly"
        dlg = QDialog(parent)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.setWindowTitle(f"{title} - {'Hourly' if hourly else 'Monthly'} values")
        dlg.resize(1000, 620)
        lay = QVBoxLayout(dlg)

        # one chart per unit (no second y-scale); colours: energy colour for one series, categorical order else
        units = []
        for n in names:
            u = report.series_unit(n) if hourly else report.monthly_unit(n)
            if u not in units:
                units.append(u)
        color = ({names[0]: theme.ENERGY.get(report.series_family(names[0]), SERIES_COLORS[0])}
                 if len(names) == 1 else {n: SERIES_COLORS[i % len(SERIES_COLORS)] for i, n in enumerate(names)})
        if len(names) > len(SERIES_COLORS):
            QMessageBox.information(parent, "Many series",
                                    f"{len(names)} series selected; colours repeat after {len(SERIES_COLORS)}. "
                                    "Plot fewer series together for a readable chart.")

        fig = Figure(figsize=(10, 5), facecolor="#ffffff", layout="constrained")
        axes = fig.subplots(len(units), 1, sharex=True, squeeze=False)[:, 0]
        canvas = FigureCanvas(fig)
        canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # period shown: start hour and length in hours (Week / Month / Year or From–To dates)
        state = {"start": PlottingHandler._last_start_hour, "span": PlottingHandler._last_span}
        range_label = QLabel()
        sync_dates = []                          # set below: puts start/end into the From and To fields

        def draw():
            span = min(max(int(state["span"]), 24), report.HOURS) if hourly else report.HOURS
            start = 0 if (not hourly or span >= report.HOURS) else min(max(state["start"], 0), report.HOURS - span)
            state["start"], state["span"] = start, span
            for f in sync_dates:
                f()
            sl = slice(start, start + span)
            for ax, unit in zip(axes, units):
                ax.clear()
                _style_axes(ax)
                plotted = []
                for n in names:
                    if (report.series_unit(n) if hourly else report.monthly_unit(n)) != unit:
                        continue
                    if hourly:
                        y = clean[n][sl]
                        ax.plot(HOUR_TIMES[sl], y, color=color[n], linewidth=1.5 if span <= 31 * 24 else 0.7,
                                label=n)
                    else:
                        y = np.asarray(report.monthly(clean[n], n))
                        ax.plot(report.MONTHS, y, color=color[n], linewidth=2, marker="o", markersize=5, label=n)
                    plotted.append(y)
                ax.set_ylabel(unit, color=INK2, fontsize=9)
                if plotted:
                    ax.yaxis.set_major_formatter(_number_formatter(np.concatenate(plotted)))
                if len(names) > 1:
                    ax.legend(fontsize=8.5, frameon=False, loc="upper left", ncol=min(4, len(names)))
            if hourly:
                loc = AutoDateLocator()
                axes[-1].xaxis.set_major_locator(loc)
                axes[-1].xaxis.set_major_formatter(ConciseDateFormatter(loc, show_offset=False))
                t0 = _dt.datetime(YEAR, 1, 1) + _dt.timedelta(hours=start)
                t1 = t0 + _dt.timedelta(hours=span - 1)
                range_label.setText(f"{t0:%a %d %b} – {t1:%a %d %b}" if span < report.HOURS else "Whole year")
            axes[0].set_title(title if len(names) == 1 else "", fontsize=11, color=INK, loc="left")
            canvas.draw_idle()
            if hourly:
                PlottingHandler._last_start_hour = start
                PlottingHandler._last_span = span

        if hourly:
            nav = QHBoxLayout()
            prev_b, next_b = QPushButton("‹ Previous"), QPushButton("Next ›")
            prev_b.setToolTip("Previous period")
            next_b.setToolTip("Next period")
            nav.addWidget(prev_b)
            buttons = {}
            for label, hours in SPANS.items():
                b = QPushButton(label)
                b.setCheckable(True)
                b.clicked.connect(lambda _=False, h=hours: (state.update(span=h), draw()))
                nav.addWidget(b)
                buttons[label] = b
            nav.addWidget(next_b)

            def date_field(tip):
                d = QDateEdit(calendarPopup=True)
                d.setDisplayFormat("d MMM")
                d.setDateRange(QDate(YEAR, 1, 1), QDate(YEAR, 12, 31))
                d.setToolTip(tip)
                return d

            from_edit = date_field("First day shown")
            to_edit = date_field("Last day shown (inclusive)")
            nav.addSpacing(12)
            nav.addWidget(QLabel("From"))
            nav.addWidget(from_edit)
            nav.addWidget(QLabel("To"))
            nav.addWidget(to_edit)
            nav.addSpacing(12)
            nav.addWidget(range_label)
            nav.addStretch(1)
            lay.addLayout(nav)

            def show_dates():
                first = QDate(YEAR, 1, 1).addDays(state["start"] // 24)
                last = QDate(YEAR, 1, 1).addDays((state["start"] + state["span"] - 1) // 24)
                for field, value in ((from_edit, first), (to_edit, last)):
                    field.blockSignals(True)
                    field.setDate(value)
                    field.blockSignals(False)
                for label, b in buttons.items():
                    b.setChecked(SPANS[label] == state["span"])

            sync_dates.append(show_dates)

            def from_changed(d):                         # new first day, same length
                state["start"] = (d.dayOfYear() - 1) * 24
                draw()

            def to_changed(d):                           # new last day: the length follows (at least one day)
                first = state["start"] // 24
                last = d.dayOfYear() - 1
                if last < first:
                    state["start"] = last * 24
                    first = last
                state["span"] = (last - first + 1) * 24
                draw()

            prev_b.clicked.connect(lambda: (state.update(start=state["start"] - state["span"]), draw()))
            next_b.clicked.connect(lambda: (state.update(start=state["start"] + state["span"]), draw()))
            from_edit.dateChanged.connect(from_changed)
            to_edit.dateChanged.connect(to_changed)

        lay.addWidget(NavigationToolbar2QT(canvas, dlg))          # zoom, pan and the value under the mouse
        lay.addWidget(canvas, 1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.close)
        lay.addWidget(close_btn, alignment=Qt.AlignRight)
        draw()
        if modal:
            dlg.exec_()
        else:
            dlg.show()
        return dlg

    # ── three pies of the analysis report (V1.2.1) ─────────────────────────────
    PIE_HEIGHT = 300

    @staticmethod
    def pie_charts(pies):
        """One row of pies, equal width, fixed height (none is cut off). pies: report.pies() output."""
        from PyQt5.QtWidgets import QWidget
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for title, parts, note in pies:
            labels = [p[0] for p in parts]
            values = [float(p[1]) for p in parts]
            colors = [report.PIE_COLORS[p[2]] for p in parts]
            total = sum(values) or 1.0
            unit = "%" if title == "Self-sufficiency" else ("kg" if title.startswith("CO₂") else "€")
            # fixed layout: title + note on top, the pie in the same box in every chart, legend below
            fig = Figure(figsize=(3.3, 3.75), facecolor="#ffffff")
            fig.text(0.5, 0.965, title, ha="center", va="top", fontsize=9.5, color=INK)
            fig.text(0.5, 0.905, note, ha="center", va="top", fontsize=7.5, color=INK2)
            ax = fig.add_axes([0.08, 0.33, 0.84, 0.55])
            wedges, _ = ax.pie(values, colors=colors, startangle=90, counterclock=False, radius=1.0,
                               wedgeprops={"edgecolor": "#ffffff", "linewidth": 2})
            for w, v in zip(wedges, values):
                share = v / total
                ang = np.deg2rad((w.theta1 + w.theta2) / 2)
                r, col, weight = (0.64, "#ffffff", "bold") if share >= 0.12 else (1.2, INK, "normal")
                ax.text(r * np.cos(ang), r * np.sin(ang), f"{100 * share:.1f} %", ha="center", va="center",
                        fontsize=8.5, color=col, fontweight=weight)
            ax.set_aspect("equal")
            ax.set_xlim(-1.3, 1.3)
            ax.set_ylim(-1.12, 1.3)
            shown = [f"{lab}  {report.fmt(v, unit)}" if unit != "%" else f"{lab}  {v:.1f} %"
                     for lab, v in zip(labels, values)]
            fig.legend(wedges, shown, loc="upper center", bbox_to_anchor=(0.5, 0.31), fontsize=7.8, frameon=False,
                       ncol=1, handlelength=1.0, handleheight=1.0, labelcolor=INK)
            canvas = FigureCanvas(fig)
            canvas.setFixedHeight(PlottingHandler.PIE_HEIGHT)
            canvas.setMinimumWidth(150)
            canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row.addWidget(canvas, 1)
        box.setFixedHeight(PlottingHandler.PIE_HEIGHT)
        return box

    # ── annual benefit by term ───────────────────────────────────────────────
    @staticmethod
    def benefit_chart(terms, total):
        """Horizontal bars: each B line (€/yr) and the total. terms: [(label, value)]."""
        labels = [t for t, _ in terms] + ["Annual benefit"]
        values = [v for _, v in terms] + [float(total)]
        cats = [report.benefit_category(t) or ("savings" if v >= 0 else "costs") for t, v in terms]
        colors = [CATEGORY_COLORS[c] for c in cats] + [TOTAL]
        n = len(labels)
        fig = Figure(figsize=(6.5, 0.32 * n + 0.9), facecolor="#ffffff", layout="constrained")
        ax = fig.add_subplot(111)
        _style_axes(ax)
        ax.grid(True, axis="x", color=GRID, linewidth=0.6)
        ax.grid(False, axis="y")
        y = np.arange(n)[::-1].astype(float)
        y[-1] -= 0.35                                           # small gap before the total
        ax.barh(y, values, height=0.68, color=colors)
        ax.axvline(0, color=AXIS, linewidth=1)
        ax.set_yticks(y, labels, fontsize=8.5, color=INK)
        lo, hi = min(values + [0.0]), max(values + [0.0])
        pad = 0.18 * (hi - lo or 1.0)
        ax.set_xlim(lo - (pad if lo < 0 else 0), hi + pad)
        for yi, v, lab in zip(y, values, labels):
            ax.text(v + (0.01 * (hi - lo or 1) if v >= 0 else -0.01 * (hi - lo or 1)), yi,
                    report.fmt(v, "€"), va="center", ha="left" if v >= 0 else "right", fontsize=8.5,
                    color=INK, fontweight="bold" if lab == "Annual benefit" else "normal")
        ax.xaxis.set_major_formatter(_number_formatter(values))
        ax.set_xlabel("€ per year", color=INK2, fontsize=8.5)
        ax.set_title("Annual benefit by term", fontsize=10, color=INK, loc="left")
        ax.legend(handles=[Patch(color=CATEGORY_COLORS[c], label=c) for c in report.CATEGORIES if c in cats],
                  fontsize=8, frameon=False, loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=3,
                  borderaxespad=0.2)
        canvas = FigureCanvas(fig)
        canvas.setMinimumHeight(int((0.32 * n + 0.9) * 80))
        canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        canvas.setFixedHeight(int((0.32 * n + 0.9) * 80))
        return canvas
