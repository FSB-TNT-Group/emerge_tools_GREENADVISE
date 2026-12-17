"""Battery size sweep (core/sweep.py): one sweep point equals the ordinary run of the same battery, also when the
model is built once and only the battery capacity and power change between the points.

Case: T5_B (PV 10 kW, 23,750 kWh demand, battery 15 kWh / 7.5 kW / 1,500 €, grid limit 4.6 kW).

Run:
    python -m unittest discover -s tests -v
"""
import unittest
import warnings

import harness
from greenadvise.core import kpi, sweep


def normal_run(sel, meta):
    return kpi.financials(harness.solve_det(sel), meta, sel)


class Sweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sel, cls.meta = harness.CASES["T5_B"]()
        cls.settings = sweep.SweepSettings(e_min=0, e_max=20, step=5, capex_per_kwh=1500 / 15,
                                           p_min=2.5, p_max=7.5, p_step=2.5)
        cls.points = sweep.run_sweep(cls.sel, cls.meta, cls.settings)
        cls.at = {(p.capacity_kwh, p.power_kw): p for p in cls.points}

    def test_grid(self):
        self.assertEqual(sweep.powers(self.settings), [2.5, 5.0, 7.5])
        self.assertEqual(list(self.at), [(0, 0)] + [(e, q) for e in (5, 10, 15, 20) for q in (2.5, 5.0, 7.5)])
        self.assertTrue(all(p.ok for p in self.points))
        self.assertEqual(sweep.powers(sweep.SweepSettings(0, 1)), [0.5 + 2 * k for k in range(10)] + [20.0])

    def test_entered_battery_equals_normal_run(self):
        """(15 kWh, 7.5 kW) is solved in the model built for (5 kWh, 2.5 kW): only the parameters changed."""
        fin, p = normal_run(self.sel, self.meta), self.at[15, 7.5]
        self.assertAlmostEqual(p.annual_benefit, fin["_benefit"], delta=0.01)
        self.assertAlmostEqual(p.total_capex, fin["_capex"], delta=0.01)
        self.assertAlmostEqual(p.roi_pct, fin["ROI (20 years) [%]"], delta=0.01)
        self.assertAlmostEqual(p.payback_years, fin["Payback Time [years]"], delta=0.01)
        self.assertAlmostEqual(p.battery_capex, 1500, delta=0.01)
        self.assertAlmostEqual(p.objective, harness.solve_det.last_objective, delta=1e-4)

    def test_reused_model_equals_new_model(self):
        fresh = sweep.run_point(self.sel, self.meta, 10, 5.0, self.settings)          # no cache: built for this point
        self.assertAlmostEqual(fresh.objective, self.at[10, 5.0].objective, delta=1e-4)
        self.assertAlmostEqual(fresh.annual_benefit, self.at[10, 5.0].annual_benefit, delta=0.01)

    def test_lp_written_once_equals_pyomo_on_the_largest_system(self):
        """lp_reuse (LP text with other battery numbers) gives the Pyomo result; T8 has every technology."""
        import tempfile
        from greenadvise.optimization import deterministic as det
        from greenadvise.optimization.lp_reuse import ReusedLP
        sel, _ = harness.CASES["T8_pv11_w0.5_hp3_b11_buf5"]()
        prep = det.OptimizationInputPreparator(sel)
        model = det.build(prep)
        with tempfile.TemporaryDirectory() as d:
            fast = ReusedLP(model, prep, d).solve(6.0, 2.5)          # raises if the sentinels are not found
            fast_obj = prep.objective
        ref_sel = dict(sel, **{"Battery Inputs": dict(sel["Battery Inputs"], capacity="6", rated_power="2.5")})
        ref_prep = det.OptimizationInputPreparator(ref_sel)
        ref = det.solve(ref_prep)
        self.assertAlmostEqual(fast_obj, ref_prep.objective, delta=1e-4)
        for k, v in ref.items():
            if hasattr(v, "sum"):
                self.assertAlmostEqual(float(fast[k].sum()), float(v.sum()), delta=0.01, msg=k)

    def test_zero_equals_run_without_battery(self):
        sel, meta = harness.CASES["T5_B"]()
        harness.set_battery(sel, meta)
        fin, p = normal_run(sel, meta), self.at[0, 0]
        self.assertAlmostEqual(p.annual_benefit, fin["_benefit"], delta=0.01)
        self.assertAlmostEqual(p.total_capex, fin["_capex"], delta=0.01)
        self.assertAlmostEqual(p.marginal_benefit, 0.0, delta=1e-9)
        self.assertEqual(p.cycles_per_year, 0.0)

    def test_inputs_of_a_point(self):
        st = sweep.SweepSettings(0, 30, capex_per_kwh=100, capex_per_kw=50)
        sel, meta = sweep.make_inputs(self.sel, self.meta, 30, 12.5, st)
        self.assertEqual(float(sel["Battery Inputs"]["rated_power"]), 12.5)
        self.assertEqual(float(meta["Battery Inputs"]["capex"]), 30 * 100 + 12.5 * 50)
        self.assertEqual(self.sel["Battery Inputs"]["capacity"], "15")      # original untouched

    def test_objective_does_not_fall_with_capacity_or_power(self):
        for q in (2.5, 5.0, 7.5):
            obj = [self.at[e, q].objective for e in (5, 10, 15, 20)]
            for a, b in zip(obj, obj[1:]):
                self.assertGreaterEqual(b, a - 1e-6, msg=f"{q} kW")
        for e in (5, 10, 15, 20):
            obj = [self.at[e, q].objective for q in (2.5, 5.0, 7.5)]
            for a, b in zip(obj, obj[1:]):
                self.assertGreaterEqual(b, a - 1e-6, msg=f"{e} kWh")

    def test_reported_benefit_drops_are_only_warned(self):
        """Reported B may fall with size (B→HP bias, manual 4.6): a warning, not a failure."""
        for q in (2.5, 5.0, 7.5):
            for e1, e2 in ((5, 10), (10, 15), (15, 20)):
                a, b = self.at[e1, q], self.at[e2, q]
                if b.annual_benefit < a.annual_benefit - 1.0:
                    warnings.warn(f"reported benefit falls {e1} → {e2} kWh at {q:g} kW: "
                                  f"{a.annual_benefit:.2f} → {b.annual_benefit:.2f} €")

    def test_best_and_flat_range(self):
        b = sweep.best(self.points)
        self.assertEqual(b.net_20y, max(p.net_20y for p in self.points))
        lo, hi = sweep.flat_range(self.points)
        self.assertLessEqual(lo, b.capacity_kwh)
        self.assertGreaterEqual(hi, b.capacity_kwh)

    def test_sweep_only_battery_gives_the_same_point(self):
        sel, meta = harness.CASES["T5_B"]()
        for d in (sel, meta):
            d["Battery Inputs"] = {"efficiency": "90", "sweep": True}        # saved with 'Sweep optimization'
        p = sweep.run_point(sel, meta, 15, 7.5, self.settings)
        self.assertAlmostEqual(p.annual_benefit, self.at[15, 7.5].annual_benefit, delta=0.01)
        self.assertAlmostEqual(p.net_20y, self.at[15, 7.5].net_20y, delta=0.01)

    def test_stop_after_three_points(self):
        done = []
        pts = sweep.run_sweep(self.sel, self.meta, sweep.SweepSettings(0, 10, p_min=5, p_max=5),
                              on_progress=lambda k, n, p: done.append(k), should_stop=lambda: len(done) >= 3)
        self.assertEqual(len(pts), 3)


class Validation(unittest.TestCase):
    def test_bad_settings(self):
        sel, meta = harness.CASES["T5_B"]()
        for s in (sweep.SweepSettings(5, 5), sweep.SweepSettings(-1, 5), sweep.SweepSettings(0, 100, p_step=0.5),
                  sweep.SweepSettings(0, 10, capex_per_kwh=-1), sweep.SweepSettings(0, 10, capex_per_kw=-1),
                  sweep.SweepSettings(0, 10, p_min=0), sweep.SweepSettings(0, 10, p_min=5, p_max=4),
                  sweep.SweepSettings(0, 10, p_step=0)):
            with self.assertRaises(ValueError, msg=s):
                sweep.validate(sel, s)

    def test_needs_a_battery(self):
        sel, meta = harness.CASES["T5_B"]()
        harness.set_battery(sel, meta)
        with self.assertRaisesRegex(ValueError, "Select a battery"):
            sweep.validate(sel, sweep.SweepSettings(0, 10))
        sel["Battery Inputs"] = {"efficiency": "90", "sweep": True}          # saved for a sweep: no size needed
        sweep.validate(sel, sweep.SweepSettings(0, 10))

    def test_defaults_and_sweep_only_battery(self):
        d = sweep.default_settings({"capacity": "5", "rated_power": "2.5"})
        self.assertEqual((d.e_min, d.e_max, d.step, d.p_min, d.p_max), (0, 10, 1, 0.5, 20.0))
        d = sweep.default_settings({"efficiency": "90", "sweep": True})
        self.assertEqual(d.e_max, 20)
        sel = {"Battery Inputs": {"efficiency": "90", "sweep": True}}
        out, _ = sweep.make_inputs(sel, {"Battery Inputs": dict(sel["Battery Inputs"])}, 4, 1, sweep.SweepSettings(0, 8))
        self.assertEqual(out["Battery Inputs"], {"efficiency": "90", "capacity": "4", "rated_power": "1", "capex": "1600"})

    def test_battery_dialog_sweep_checkbox(self):
        from PyQt5.QtWidgets import QDialog, QLineEdit, QMainWindow
        from greenadvise.ui import toolbar_buttons as tb
        saved = {}

        class Wm:
            def update(self, kind, name, data, coordinates=False):
                saved[name] = dict(data)

            def show_success(self, msg):
                pass

        h = tb.StoragePopupHandler(QMainWindow(), None, Wm())
        old = dict(tb.StoragePopupHandler.last_battery_inputs)
        try:
            blank = QLineEdit("")
            h._save_battery_data(blank, QLineEdit("90"), blank, blank, QDialog(), sweep=True)
            self.assertEqual(saved["Battery Inputs"], {"efficiency": "90", "sweep": True})
            h._save_battery_data(QLineEdit("6"), QLineEdit("90"), QLineEdit("3"), QLineEdit("3000"), QDialog())
            self.assertEqual(saved["Battery Inputs"], {"capacity": "6", "efficiency": "90", "rated_power": "3",
                                                       "capex": "3000"})
        finally:
            tb.StoragePopupHandler.last_battery_inputs.clear()
            tb.StoragePopupHandler.last_battery_inputs.update(old)


def fake_points():
    """Points without solving: net value peaks at 2 kWh, the 3 kWh size has a warning."""
    pts = []
    for E, net in ((0, 100.0), (1, 180.0), (2, 200.0), (3, 195.0)):
        pts.append(sweep.SweepPoint(capacity_kwh=E, power_kw=E / 2, annual_benefit=50.0 + E, marginal_benefit=E,
                                    battery_capex=400.0 * E, total_capex=800.0 * E, net_20y=net,
                                    warnings=["test warning"] if E == 3 else []))
    return pts


class SweepWindows(unittest.TestCase):
    def test_results_window_and_summary(self):
        from PyQt5.QtWidgets import QWidget
        from greenadvise.ui.sweep_results import SweepResultsDialog
        meta = {"Battery Sweep": {"e_min": 0, "e_max": 3, "step": 1, "capex_per_kwh": 400.0}}
        sel = {"Battery Inputs": {"capacity": "2", "rated_power": "1"}}
        d = SweepResultsDialog(QWidget(), fake_points(), sel, meta)
        self.assertEqual(d.selected_point().capacity_kwh, 2)          # best row preselected
        self.assertEqual(d.table.rowCount(), 4)
        self.assertTrue(d.table.item(3, 0).text().startswith("⚠"))
        d.close()

    def test_summary_texts(self):
        from greenadvise.ui.sweep_results import summary
        s = sweep.SweepSettings(0, 3)
        self.assertIn("Most profitable battery: <b>2 kWh, 1 kW</b>", summary(fake_points(), s, 2))
        self.assertIn("Capacities from 2 to 3 kWh", summary(fake_points(), s, 2))
        none = fake_points()
        none[0].net_20y = 999.0
        self.assertIn("does not pay off", summary(none, s, 2))
        top = fake_points()
        top[3].net_20y = 999.0
        self.assertIn("above 'To'", summary(top, s, 2))

    def test_excel(self):
        import os
        import tempfile
        import openpyxl
        from greenadvise.ui.export import write_sweep
        path = os.path.join(tempfile.mkdtemp(), "sweep.xlsx")
        write_sweep(path, fake_points(), sweep.SweepSettings(0, 3))
        wb = openpyxl.load_workbook(path)
        self.assertEqual(wb.sheetnames, ["Sweep settings", "Sweep results"])
        rows = list(wb["Sweep results"].values)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[3][0], 2)
        self.assertTrue(wb["Sweep results"]["A4"].font.bold)          # best size highlighted
        self.assertEqual(rows[4][-1], "test warning")

    @staticmethod
    def _select_inputs(battery, act_on_dialog):
        """Runs the Select-inputs dialog with demand, price and `battery`; act_on_dialog(d) then Continue."""
        import numpy as np
        from PyQt5.QtCore import QTimer
        from PyQt5.QtWidgets import QApplication, QCheckBox, QDialog, QPushButton, QWidget
        from greenadvise.ui.run_setup import PrepareData

        class Ws:
            def get_workspace_data(self):
                z = np.ones(8760)
                return {"Data: Yearly Electricity Data": z, "Input: Yearly Electricity Inputs": {"annual_demand": "4000"},
                        "Data: Single Tariff Data": z * 0.15, "Input: Single Tariff Inputs": {"buyback": "0.6"},
                        "Input: Battery Inputs": battery}

        def act():
            ds = [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()
                  and any(cb.text().startswith("Battery size sweep") for cb in w.findChildren(QCheckBox))]
            if not ds:
                QTimer.singleShot(200, act)
                return
            d = ds[-1]
            act_on_dialog(d)
            next(b for b in d.findChildren(QPushButton) if b.text() == "Continue").click()
            QTimer.singleShot(300, lambda: d.isVisible() and d.reject())       # refused: close the dialog

        QTimer.singleShot(300, act)
        return PrepareData(Ws()).run_input_selection_flow(QWidget())

    @staticmethod
    def _field(d, key):
        from PyQt5.QtWidgets import QLineEdit
        return d.findChild(QLineEdit, f"sweep_{key}")

    def test_select_inputs_sweep_mode(self):
        from PyQt5.QtWidgets import QCheckBox
        seen = {}

        def act(d):
            next(cb for cb in d.findChildren(QCheckBox) if cb.text().startswith("Battery size sweep")).click()
            seen["to"], seen["p"] = self._field(d, "e_max").text(), self._field(d, "p_max").text()
            self._field(d, "step").setText("2")
            self._field(d, "p_step").setText("5")
            self._field(d, "capex_per_kw").setText("100")

        out = self._select_inputs({"capacity": "5", "rated_power": "2.5", "efficiency": "90", "capex": "2000"}, act)
        self.assertEqual((seen["to"], seen["p"]), ("10", "20"))        # To = 2 × 5 kWh; power up to 20 kW
        s = out["input_metadata"]["Battery Sweep"]
        self.assertEqual(out["input_metadata"]["model_type"], "battery_sweep")
        self.assertEqual((s["e_max"], s["step"], s["p_step"], s["capex_per_kw"]), (10, 2, 5.0, 100.0))
        self.assertIn("Battery Inputs", out["selected_inputs"])

    def test_sweep_only_battery_starts_in_sweep_mode(self):
        from PyQt5.QtWidgets import QCheckBox
        seen = {}

        def act(d):
            seen["checked"] = next(cb for cb in d.findChildren(QCheckBox)
                                   if cb.text().startswith("Battery size sweep")).isChecked()

        out = self._select_inputs({"efficiency": "90", "sweep": True}, act)
        self.assertTrue(seen["checked"])
        self.assertEqual(out["input_metadata"]["Battery Sweep"]["e_max"], 20)

    def test_sweep_only_battery_refused_in_deterministic_mode(self):
        import harness as h
        from PyQt5.QtWidgets import QCheckBox
        n = len(h.MESSAGE_BOXES)

        def act(d):
            next(cb for cb in d.findChildren(QCheckBox) if cb.text() == "Deterministic Model").click()

        self.assertIsNone(self._select_inputs({"efficiency": "90", "sweep": True}, act))
        self.assertTrue(any("saved for a sweep" in b[2] for b in h.MESSAGE_BOXES[n:]))


class EndToEnd(unittest.TestCase):
    def test_progress_window_results_and_open_as_run(self):
        """Sweep 14–15 kWh of T5_B in the app window, then open the best size as an ordinary run: same numbers."""
        from test_r0_safety import ResultPanelsInStep
        from greenadvise.optimization.sweep_runner import SweepPopup
        win = ResultPanelsInStep._window(None)        # the four result panels without MainWindow's web engine
        sel, meta = harness.CASES["T5_B"]()
        meta["model_type"] = "battery_sweep"
        meta["Battery Sweep"] = {"e_min": 14, "e_max": 15, "step": 1, "capex_per_kwh": 100.0,
                                 "p_min": 7.5, "p_max": 7.5}
        win.selected_inputs, win.input_metadata = sel, meta
        SweepPopup(win, sel, meta).exec_()
        dlg = win.sweep_windows[-1]
        self.assertEqual([p.capacity_kwh for p in dlg.points], [14, 15])
        self.assertTrue(all(p.marginal_benefit == p.marginal_benefit for p in dlg.points))  # not NaN: 0 kWh base run
        p = dlg.selected_point()
        dlg.open_selected()
        run = win.runs[-1]
        self.assertIn(f"(sweep: {p.capacity_kwh:g} kWh, {p.power_kw:g} kW)", run.name)
        self.assertAlmostEqual(run.financial["Annual benefit [€]"], p.annual_benefit, delta=0.01)
        self.assertAlmostEqual(run.financial["Total CAPEX [€]"], p.total_capex, delta=0.01)
        self.assertEqual(sel["Battery Inputs"]["capacity"], "15")                   # sweep inputs untouched


if __name__ == "__main__":
    unittest.main()
