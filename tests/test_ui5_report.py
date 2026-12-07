"""V1.2.1 checks: the analysis report shows again what V1.1 showed (user 2026-12-06), with the V1.2 definitions.

- three pies (self-sufficiency, annual benefit by kind, CO₂ balance), fixed height so none is cut off;
- energy performance, annual financial summary (subtotals = annual benefit), external costs before / after / saved
  (climate change counted once), stochastic spread + explanation + VSS interpretation, short explanation;
- label "Annual benefit" (no "B"), and no "bill without − bill with" sentence in the report.
Comparison page: docs/reports/2026-12-06_report_comparison/.

Run:
    python -m unittest discover -s tests -v
"""
import os
import unittest

import harness
from greenadvise.core import report

CASES = ("T0_reference", "T6_cop3")


def _solve(name):
    sel, meta = harness.CASES[name]()
    meta["model_type"] = "deterministic"
    r = harness.solve_det(sel)
    fin, em = harness.kpis(r, sel, meta)
    return r, sel, meta, fin, em


class ReportNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {name: _solve(name) for name in CASES}

    def test_summary_adds_up_to_benefit(self):
        for name, (_, _, _, fin, _) in self.runs.items():
            rows = report.benefit_summary(fin)
            self.assertAlmostEqual(sum(v for _, v in rows), fin["Annual benefit [€]"], delta=0.011, msg=name)
        labels = [k for k, _ in report.benefit_summary(self.runs["T6_cop3"][3])]
        self.assertTrue(labels[0].startswith("Fuel saving"))
        self.assertFalse(any(k.startswith("Fuel saving") for k, _ in report.benefit_summary(self.runs["T0_reference"][3])))

    def test_external_costs_climate_once(self):
        for name, (_, _, _, _, em) in self.runs.items():
            ext = report.external_costs(em)
            rows = {k: (b, a, s) for k, b, a, s in ext}
            price = em["CO₂ price [€/kg]"]
            self.assertAlmostEqual(rows["Climate change"][0], em["CO₂ before (no investment) [kg]"] * price, delta=0.01)
            self.assertAlmostEqual(rows["Climate change"][2], em["CO₂ saved [€]"], delta=0.01)
            self.assertAlmostEqual(rows["Total"][2],
                                   em["CO₂ saved [€]"] + em["Health benefit (particulate matter + toxicity) [€]"],
                                   delta=0.02, msg=name)
        t0 = {k: (round(b, 2), round(a, 2)) for k, b, a, _ in report.external_costs(self.runs["T0_reference"][4])}
        self.assertEqual(t0["Total"], (90.97, 55.08))                      # comparison page, option D

    def test_pies(self):
        fin, em = self.runs["T0_reference"][3:]
        pies = {p[0]: p[1] for p in report.pies(fin, em)}
        self.assertEqual(len(pies), 3)
        ss = pies["Self-sufficiency"]
        self.assertAlmostEqual(sum(v for _, v, _ in ss), 100.0, places=6)
        self.assertAlmostEqual(ss[0][1], fin["Self-sufficiency [%]"], delta=0.01)
        co2 = pies["CO₂ balance"]
        self.assertAlmostEqual(sum(v for _, v, _ in co2), em["CO₂ before (no investment) [kg]"], delta=0.02)
        self.assertTrue(all(v >= 0 for p in pies.values() for _, v, _ in p))

    def test_energy_performance_heating_cost(self):
        rows = {k: v for k, v, _ in report.energy_performance(self.runs["T6_cop3"][3])}
        self.assertEqual(rows["Annual heating cost"], "208.33 € → −0.02 €")
        self.assertEqual(rows["Demand imported from the grid"], "56.60 %")
        self.assertNotIn("Annual heating cost", {k for k, _, _ in report.energy_performance(self.runs["T0_reference"][3])})

    def test_report_panel(self):
        from PyQt5.QtWidgets import QLabel, QMainWindow
        from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
        from greenadvise.ui.plots import PlottingHandler
        from greenadvise.ui.results_workspace import (EmissionsWorkspaceManager, FinancialWorkspaceManager,
                                                      OptimizationTextAnalysisManager, OptimizationWorkspaceManager,
                                                      add_run)
        win = QMainWindow()
        win.runs = []
        win.output_workspace = OptimizationWorkspaceManager(win)
        win.financial_workspace = FinancialWorkspaceManager(win)
        win.emissions_workspace = EmissionsWorkspaceManager(win)
        win.text_analysis_workspace = OptimizationTextAnalysisManager(win)
        r, sel, meta, _, _ = self.runs["T6_cop3"]
        add_run(win, r, meta, sel)
        tab = win.text_analysis_workspace.tabs.widget(0)
        canvases = tab.findChildren(FigureCanvasQTAgg)
        pies = [c for c in canvases if c.height() == PlottingHandler.PIE_HEIGHT or c.maximumHeight() == PlottingHandler.PIE_HEIGHT]
        self.assertEqual(len(pies), 3)
        self.assertEqual(len(canvases), 4)                                 # + the benefit bar chart
        texts = " ".join(lb.text() for lb in tab.findChildren(QLabel))
        for title in ("ENERGY PERFORMANCE", "ANNUAL FINANCIAL SUMMARY", "SYSTEM DIAGNOSTICS", "CO₂ AND HEALTH",
                      "EXTERNAL COSTS PER YEAR", "ABOUT THESE NUMBERS", "Annual heating cost"):
            self.assertIn(title, texts)
        self.assertNotIn("bill without", texts)
        # highlights (user 2026-12-06): numbered section bands; blue investment, green savings, orange costs
        self.assertIn("1 · PROFITABILITY", texts)
        self.assertIn(f"bgcolor='{report.SECTION_BAR}'", texts)                  # blue section bar (2026-12-07)
        hl = lambda kind, text: (f"background-color:{report.HIGHLIGHT[kind][0]}; color:{report.HIGHLIGHT[kind][1]};"
                                 f" font-weight:bold; white-space:nowrap;'>&#8202;{text}&#8202;")
        fin = win.runs[0].financial
        self.assertIn(hl("blue", report.fmt(fin["Total CAPEX [€]"], "€")), texts)
        self.assertIn(hl("green", report.fmt(208.33, "€")), texts)               # fuel saving
        self.assertIn(hl("orange", report.fmt(-81.07, "€")), texts)              # costs
        self.assertIn(hl("red", report.fmt(fin["ROI (20 years) [%]"], "%")), texts)  # ROI −40.29 %
        self.assertNotIn("benefit B", texts)
        titles = [ax.get_title(loc) for c in canvases for ax in c.figure.axes for loc in ("left", "center")]
        self.assertIn("Annual benefit by term", titles)

    def test_no_benefit_b_label_in_code(self):
        root = harness.APP
        hits = []
        for d, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        hits += [f for line in fh if "Annual benefit B" in line or "annual benefit B" in line]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
