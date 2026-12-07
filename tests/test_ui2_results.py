"""UI Phase 2 checks: the result panels show every reported number, once, readably; numbers themselves unchanged.

- core/report.py: grouping of the financial and CO₂ lines (every line of kpi.py once; zero lines of technologies the
  run does not have are left out), number format, units and calendar months of the plots;
- core/run_result.py + results_workspace: one RunResult per run, four panels in step, tabs follow each other;
- plots: one chart per unit (no second y-scale), the benefit chart.

Run:
    python -m unittest discover -s tests -v
"""
import glob
import json
import os
import unittest

import numpy as np

import harness
from PyQt5.QtCore import Qt
from greenadvise.core import report


def _reference_runs():
    out = {}
    for p in sorted(glob.glob(os.path.join(harness.CURRENT_RESULTS, "*.json"))):
        name = os.path.splitext(os.path.basename(p))[0]
        if name.startswith("STO"):
            continue
        with open(p, encoding="utf-8") as f:
            out[name] = json.load(f)
    return out


class Groups(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = _reference_runs()

    def test_every_financial_line_once(self):
        """One row per public line of kpi.financials; only zero lines of absent technologies are left out."""
        for name, r in self.runs.items():
            fin = r["financial"]
            techs = report.technologies(fin)
            hidden = [k for k, v in fin.items() if report.split_unit(k)[0] in report.LINE_TECH
                      and not report.benefit_line_visible(report.split_unit(k)[0], v, techs)]
            for k in hidden:
                self.assertEqual(fin[k], 0, f"{name}: a non-zero line is hidden: {k}")
            rows = [row for _, g in report.financial_groups(fin) for row in g]
            self.assertEqual(len(rows), len(fin) - len(hidden), name)
            labels = [label for label, _, style in rows if style != "warning"]
            self.assertEqual(len(labels), len(set(labels)), f"{name}: a line is shown twice")

    def test_every_emission_line_once(self):
        for name, r in self.runs.items():
            rows = [row for _, g in report.emission_groups(r["emissions"]) for row in g]
            self.assertEqual(len(rows), len(r["emissions"]), name)

    def test_pv_only_run_hides_heat_pump_lines(self):
        fin = self.runs["T0_reference"]["financial"]
        self.assertIn("Fuel saving: heat from the heat pump [€]", fin)          # still in kpi / export
        shown = [label for _, rows in report.financial_groups(fin) for label, _, _ in rows]
        self.assertNotIn("Fuel saving: heat from the heat pump", shown)
        self.assertNotIn("Cost: Grid → Heat Pump (heating)", shown)
        self.assertIn("Cost: Grid → Battery", shown)
        hp = [label for _, rows in report.financial_groups(self.runs["T6_cop3"]["financial"]) for label, _, _ in rows]
        self.assertIn("Fuel saving: heat from the heat pump", hp)
        self.assertIn("Cost: Grid → Heat Pump (heating)", hp)

    def test_categories_and_series_groups(self):
        self.assertEqual(report.benefit_category("Fuel saving: heat from the heat pump"), "savings")
        self.assertEqual(report.benefit_category("Earnings: Battery → Grid"), "earnings")
        self.assertEqual(report.benefit_category("Cost: Grid → Battery"), "costs")
        self.assertIsNone(report.row_category(report.B_GROUP, "Annual benefit", "1 €", "total"))
        self.assertEqual(report.row_category(report.CO2_TERM_GROUP, "Grid → Battery (new grid use)", "−354.5 kg"),
                         "costs")
        for name, group in (("PV → Grid", "generation"), ("Battery SOE", "battery"), ("Grid → Load", "grid"),
                            ("Buffer Tank → Heating Load", "heat"), ("Unmet Heating Demand", "demand"),
                            ("Buy Price", "prices"), ("Net profit", "money")):
            self.assertEqual(report.series_group(name), group, name)
        self.assertEqual(report.series_summary("PV Generation", np.ones(8760)), "8,760.0 kWh/yr · peak 1.0 kWh/h")
        self.assertTrue(report.series_summary("Buy Price", np.full(8760, 0.1)).startswith("mean 0.100 €/kWh"))

    def test_headline_cards(self):
        r = self.runs["T0_reference"]
        cards = dict((t, v) for t, v, _ in report.headline(r["financial"], r["emissions"]))
        self.assertEqual(cards["Annual benefit"], report.fmt(r["financial"]["Annual benefit [€]"], "€/year"))
        self.assertEqual(cards["ROI (20 years)"], report.fmt(r["financial"]["ROI (20 years) [%]"], "%"))


class Format(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(report.fmt(11000, "€"), "11,000.00 €")
        self.assertEqual(report.fmt(-109.0, "€"), "−109.00 €")
        self.assertEqual(report.fmt(-0.001, "€"), "0.00 €")
        self.assertEqual(report.fmt(1488.2, "kg"), "1,488.2 kg")
        self.assertEqual(report.fmt(0.32700, "kg/kWh"), "0.3270 kg/kWh")
        self.assertEqual(report.fmt(50.0, "€/year"), "50.00 €/yr")
        self.assertEqual(report.fmt("∞", "years"), "∞")
        self.assertEqual(report.split_unit("Annual benefit [€]"), ("Annual benefit", "€"))

    def test_series_units_and_months(self):
        self.assertEqual(report.series_unit("Buy Price"), "€/kWh")
        self.assertEqual(report.series_unit("Revenue"), "€")
        self.assertEqual(report.series_unit("Battery SOE"), "kWh stored")
        self.assertEqual(report.series_unit("PV → Grid"), "kWh")
        self.assertEqual(sum(report.MONTH_DAYS) * 24, 8760)
        a = np.arange(8760, dtype=float)
        m = report.monthly(a, "PV Generation")
        self.assertAlmostEqual(sum(m), a.sum())
        self.assertAlmostEqual(m[1], a[744:1416].sum())                       # February = hours 744–1415
        p = report.monthly(np.full(8760, 0.1), "Buy Price")
        self.assertTrue(all(abs(x - 0.1) < 1e-12 for x in p))                 # prices averaged, not summed


class Panels(unittest.TestCase):
    def _window(self):
        from PyQt5.QtWidgets import QMainWindow
        from greenadvise.ui.results_workspace import (EmissionsWorkspaceManager, FinancialWorkspaceManager,
                                                      OptimizationTextAnalysisManager, OptimizationWorkspaceManager)
        win = QMainWindow()
        win.runs = []
        win.output_workspace = OptimizationWorkspaceManager(win)
        win.financial_workspace = FinancialWorkspaceManager(win)
        win.emissions_workspace = EmissionsWorkspaceManager(win)
        win.text_analysis_workspace = OptimizationTextAnalysisManager(win)
        return win

    def test_runs_and_linked_tabs(self):
        from greenadvise.ui.results_workspace import ResultTable, KpiCards, add_run
        win = self._window()
        for case in ("T2_none", "T0_reference"):
            sel, meta = harness.CASES[case]()
            meta["model_type"] = "deterministic"
            add_run(win, harness.solve_det(sel), meta, sel)
        self.assertEqual(len(win.runs), 2)
        run = win.runs[1]
        for i, case in enumerate(("T2_none", "T0_reference")):         # numbers unchanged by the new panels
            self.assertEqual(win.runs[i].financial["Annual benefit [€]"],
                             harness.current_reference(case)["financial"]["Annual benefit [€]"])
        fin_tab = win.financial_workspace.tabs.widget(1)
        self.assertIsInstance(fin_tab, ResultTable)
        self.assertIn(("Annual benefit", "Annual benefit", report.fmt(run.financial["Annual benefit [€]"], "€"),
                       "total"), fin_tab.rows)
        self.assertTrue(win.text_analysis_workspace.tabs.widget(1).findChildren(KpiCards))
        # Phase 2b: B lines carry the savings / earnings / costs dot; series grouped with a header per group
        self.assertIn(("Savings: RES → Load", "savings"), fin_tab.dots)
        self.assertIn(("Earnings: RES → Grid", "earnings"), fin_tab.dots)
        self.assertIn(("Cost: Grid → Battery", "costs"), fin_tab.dots)
        tree = win.output_workspace.result_lists[1]
        kinds = [tree.topLevelItem(i).data(0, Qt.UserRole + 1) for i in range(tree.topLevelItemCount())]
        headers = [tree.topLevelItem(i).text(0) for i, k in enumerate(kinds) if k == "header"]
        self.assertEqual(headers[:3], ["Generation", "Battery", "Grid"])
        self.assertEqual(kinds.count("item"), len(win.runs[1].series))
        tree.topLevelItem(kinds.index("item")).setSelected(True)
        win.output_workspace.tabs.setCurrentIndex(1)
        self.assertEqual(list(win.output_workspace._get_selected_data()), ["PV Generation"])
        win.emissions_workspace.tabs.setCurrentIndex(0)
        for p in (win.output_workspace, win.financial_workspace, win.text_analysis_workspace):
            self.assertEqual(p.tabs.currentIndex(), 0)

    def test_from_to_dates(self):
        """Hourly view: From and To dates set the period; Week/Month/Year and Previous/Next keep them in step."""
        from PyQt5.QtCore import QDate
        from PyQt5.QtWidgets import QDateEdit, QPushButton, QWidget
        from greenadvise.ui.plots import PlottingHandler
        from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
        PlottingHandler._last_start_hour, PlottingHandler._last_span = 0, 7 * 24
        parent = QWidget()                              # kept: the dialog is deleted with its parent
        dlg = PlottingHandler.timeseries_dialog(parent, {"PV Generation": np.arange(8760, dtype=float)},
                                                "yearly", modal=False)
        frm, to = dlg.findChildren(QDateEdit)
        btn = {b.text(): b for b in dlg.findChildren(QPushButton)}
        ax = dlg.findChild(FigureCanvasQTAgg).figure.axes[0]

        def shown():                                    # first and last hour plotted
            y = ax.lines[0].get_ydata()
            return int(y[0]), int(y[-1])

        self.assertEqual((frm.date(), to.date()), (QDate(2023, 1, 1), QDate(2023, 1, 7)))
        self.assertTrue(btn["Week"].isChecked())
        to.setDate(QDate(2023, 1, 20))                  # 1–20 Jan
        self.assertEqual(shown(), (0, 20 * 24 - 1))
        self.assertFalse(any(btn[k].isChecked() for k in ("Week", "Month", "Year")))
        frm.setDate(QDate(2023, 3, 1))                  # same length, from 1 March
        self.assertEqual(shown(), (59 * 24, 79 * 24 - 1))
        self.assertEqual(to.date(), QDate(2023, 3, 20))
        btn["Next ›"].click()
        self.assertEqual(frm.date(), QDate(2023, 3, 21))
        to.setDate(QDate(2023, 3, 10))                  # before From: one day, 10 March
        self.assertEqual(shown(), (68 * 24, 69 * 24 - 1))
        btn["Year"].click()
        self.assertEqual((frm.date(), to.date()), (QDate(2023, 1, 1), QDate(2023, 12, 31)))
        self.assertEqual(shown(), (0, 8759))
        dlg.close()

    def test_stochastic_run_shown(self):
        import pyomo.environ as pye
        from PyQt5.QtWidgets import QLabel
        from greenadvise.optimization import stochastic as OS
        from greenadvise.ui.results_workspace import add_run
        sel, meta = harness.stochastic_case()
        prep = OS.OptimizationInputPreparator(sel)
        m = prep.add_constraints_and_objective(prep.create_model_variables(pye.ConcreteModel(), prep))
        runner = OS.OptimizationRunner(prep, meta, sel)
        runner._setup_solver().solve(m, tee=False)
        r = prep.extract_results(m)
        stats = prep._compute_stoch_stats(m)
        r.update(stats)
        r.update(runner._compute_vss(stats))
        win = self._window()
        add_run(win, r, meta, sel)
        texts = " ".join(lb.text() for lb in win.text_analysis_workspace.tabs.widget(0).findChildren(QLabel))
        self.assertIn("STOCHASTIC SCENARIO ANALYSIS", texts)
        self.assertIn(report.fmt(stats["stoch_profit_expected"], "€"), texts)
        if stats["stoch_profit_max"] - stats["stoch_profit_min"] > 0:          # V1.2.1: spread + explanation back
            self.assertIn("Year-to-year spread", texts)
            self.assertIn("8 out of 10", texts)

    def test_one_chart_per_unit(self):
        from PyQt5.QtWidgets import QWidget
        from greenadvise.ui.plots import PlottingHandler
        from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
        parent = QWidget()
        sel = harness.base()[0]
        series = {"PV Generation": np.asarray(sel["PV Generation"], float),
                  "Electricity Demand": np.asarray(sel["Electricity Demand"], float),
                  "Buy Price": np.full(8760, 0.12)}
        for mode in ("yearly", "monthly"):
            dlg = PlottingHandler.timeseries_dialog(parent, series, mode, modal=False)
            fig = dlg.findChild(FigureCanvasQTAgg).figure
            self.assertEqual(len(fig.axes), 2, mode)                 # kWh and €/kWh, never on one axis
            dlg.close()
        chart = PlottingHandler.benefit_chart([("Savings: RES → Load", 241.05), ("Cost: Grid → Battery", -109.0)],
                                              132.05)
        self.assertEqual(len(chart.figure.axes[0].patches), 3)


class NoV11Imports(unittest.TestCase):
    """The portable Python has the V1.1 app (..\\app) on its path: an import by an old module name would silently
    run V1.1 code (it happened with the archived tour script). No app, test or tool module may use those names."""

    OLD = ("Electricity_simulator", "Export_data", "OptimizationDeterministic", "OptimizationStochastic",
           "Optimization_visualizer", "Ploting_handler", "Prepare_data", "Price_simulator", "Scrape_from_Ninja",
           "Stochastic_scraper", "Technology", "Technology_Simulator", "Thermal_simulator", "Upload_data",
           "Workspace_menager", "Workspace_optimization_menager", "cbc_path_resolver", "config_loader", "map_widget",
           "ninja_api", "resources", "scenario_generator", "show_config_path", "smart_scraper", "toolbar_buttons")

    def test_no_old_module_names(self):
        import re
        pat = re.compile(r"^\s*(?:import|from)\s+(%s)\b" % "|".join(self.OLD), re.M)
        root = os.path.dirname(harness.HERE)
        hits = []
        for top in (harness.APP, harness.HERE, os.path.join(root, "tools")):
            for d, _, files in os.walk(top):
                if os.path.join("reference", "v1.1") in d:          # the frozen V1.1 reference script, on purpose
                    continue
                for f in files:
                    if f.endswith(".py"):
                        with open(os.path.join(d, f), encoding="utf-8", errors="ignore") as fh:
                            hits += [f"{f}: {m}" for m in pat.findall(fh.read())]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
