"""R0 safety net: the crash cases found in the 2026-10-29 code review must no longer crash, and must not change any
number. Each test names the finding it covers. Offscreen Qt, message boxes recorded (harness), no network.

Run:
    python -m unittest discover -s tests -v
"""
import os
import subprocess
import sys
import textwrap
import unittest

import harness  # sets up the app path, offscreen Qt, scratch APPDATA, message-box recorder
import numpy as np
from PyQt5.QtWidgets import QDialog, QLineEdit, QMainWindow

from greenadvise import errors as errors
from greenadvise.core.numparse import normalize_numbers, parse_number

PY = sys.executable


def _boxes():
    harness.MESSAGE_BOXES.clear()
    return harness.MESSAGE_BOXES


class NumberParsing(unittest.TestCase):
    """APP-04, APP-18, MODEL_DET-11: one parser, decimal comma accepted, same value as float()."""

    def test_parse_number(self):
        for text, value in [("0.9", 0.9), ("0,9", 0.9), (" 10,5 ", 10.5), ("1150", 1150.0), ("-0,35", -0.35),
                            (",5", 0.5), ("5,", 5.0), (3, 3.0), ("1e-3", 1e-3), ("inf", float("inf"))]:
            self.assertEqual(parse_number(text), value, text)
        for bad in ("abc", "", "1,000,000", "1.2.3", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                parse_number(bad)

    def test_parse_number_equals_float(self):
        for text in ("6500", "0.6", "90", "0.327", "-0.35", "4.6", "0.0031"):
            self.assertEqual(parse_number(text), float(text))

    def test_normalize_numbers(self):
        d = {"capacity": "10,5", "name": "Residential heat boiler (natural gas)", "nested": {"x": "0,9"},
             "list": ["1,5", "a,b"], "arr": np.ones(3), "n": 4}
        out = normalize_numbers(d)
        self.assertEqual(out["capacity"], "10.5")
        self.assertEqual(out["name"], d["name"])
        self.assertEqual(out["nested"], {"x": "0.9"})
        self.assertEqual(out["list"], ["1.5", "a,b"])
        self.assertIs(out["arr"], d["arr"])
        self.assertIsNot(out, d)
        self.assertEqual(d["capacity"], "10,5")              # input not modified

    def test_t0_with_decimal_commas_gives_the_reference(self):
        """Every T0 input written with a decimal comma, stored through normalize_numbers: same result as T0."""
        sel, meta = harness.base()
        for d in (sel["Battery Inputs"], meta["Battery Inputs"]):
            d.update(efficiency="90,0", capex="1150,0", capacity="10,0", rated_power="5,0")
        sel["Price Data Inputs"]["buyback"] = meta["Price Data Inputs"]["buyback"] = "0,6"
        meta["PV Generation"]["capex"] = "6500,0"
        sel, meta = normalize_numbers(sel), normalize_numbers(meta)
        meta["model_type"] = "deterministic"
        r = harness.solve_det(sel)
        fin, em = harness.kpis(r, sel, meta)
        new = {"financial": harness.public(fin), "emissions": harness.public(em), "flows": harness.flows(r)}
        self.assertEqual(harness.compare(new, harness.current_reference("T0_reference")), [])


class BuyBackZero(unittest.TestCase):
    """MODEL_DET-10, RESULTS-08: buy-back 0 (no payment for exports) must run."""

    def test_buyback_zero_runs(self):
        sel, meta = harness.base()
        sel["Price Data Inputs"]["buyback"] = meta["Price Data Inputs"]["buyback"] = "0"
        meta["model_type"] = "deterministic"
        r = harness.solve_det(sel)                    # raised KeyError 'Sell Price' before
        # all-zero series (sell price, revenue) are dropped by the app's own filter, as for any zero series
        self.assertEqual(float(np.sum(r.get("Revenue", 0.0))), 0.0)
        fin, em = harness.kpis(r, sel, meta)
        self.assertIn("ROI (20 years) [%]", fin)

    def test_buyback_dialog_check(self):
        from greenadvise.ui import toolbar_buttons as tb
        dlg = QDialog()
        for text, ok in [("0", True), ("0.6", True), ("0,6", True), ("1", True), ("", False), ("abc", False),
                         ("1.5", False), ("-0.1", False)]:
            boxes = _boxes()
            self.assertEqual(tb._buyback_ok(text, dlg), ok, text)
            self.assertEqual(len(boxes), 0 if ok else 1, text)


class NoApiKey(unittest.TestCase):
    """MODEL_DET-13, DATA-03, APP-03: no key -> Start and the input menus still work."""

    MODULES = ("greenadvise.services.config", "greenadvise.ui.run_setup", "greenadvise.ui.toolbar_buttons")

    def setUp(self):
        import importlib
        from greenadvise.services import config as config_loader
        self._orig = config_loader.get_ninja_api_key
        for mod in self.MODULES:
            setattr(importlib.import_module(mod), "get_ninja_api_key", lambda: "")

    def tearDown(self):
        for mod in self.MODULES:
            setattr(sys.modules[mod], "get_ninja_api_key", self._orig)

    def test_prepare_data_without_key(self):
        from greenadvise.ui.run_setup import PrepareData
        from greenadvise.ui.input_workspace import WorkspaceManager
        win = QMainWindow()
        ws = WorkspaceManager(win)
        ws.setup(win)
        PrepareData(ws)                                    # raised AttributeError 'parent' before

    def test_generation_handler_without_key_is_complete(self):
        from greenadvise.ui import toolbar_buttons as tb
        from greenadvise.ui.input_workspace import WorkspaceManager
        win = QMainWindow()
        ws = WorkspaceManager(win)
        ws.setup(win)
        tb._key_warning_shown = False
        boxes = _boxes()
        g = tb.GenerationPopupHandler(win, None, 45.815, 15.9819, ws)
        for attr in ("scraper", "validate"):
            self.assertTrue(hasattr(g, attr), attr)        # __init__ returned early before -> Save crashed
        tb.GenerationPopupHandler(win, None, 45.815, 15.9819, ws)
        self.assertEqual(len([b for b in boxes if b[1] == "Missing API key"]), 1)   # warned once per session


class ErrorsShownOnce(unittest.TestCase):
    """APP-01, APP-02: an input/fetch error gives exactly one message box and a ShownError (not two boxes)."""

    def test_thermal_bad_number(self):
        from greenadvise.inputs.thermal import ThermalDemandSimulator
        boxes = _boxes()
        sim = ThermalDemandSimulator(QMainWindow(), 45.815, 15.9819)
        with self.assertRaises(errors.ShownError):
            sim.simulate_yearly({"year": "2023", "heating_threshold": "abc", "cooling_threshold": "20",
                                 "annual_heating": "3750", "annual_cooling": "1000"})
        self.assertEqual(len(boxes), 1, boxes)

    def test_fetch_429_one_readable_box(self):
        from greenadvise.services import ninja_scraper as sn
        from greenadvise.services import ninja

        class _Resp:
            status_code = 429
            text = ""
        orig = ninja.requests.get
        ninja.requests.get = lambda *a, **k: _Resp()
        try:
            boxes = _boxes()
            s = sn.NinjaScraper("k", 45.8, 16.0, pv_inputs=dict(
                {"year": "2023", "capacity": "5", "loss": "0.1", "tracking": "None", "tilt": "30",
                 "azimuth": "180"}), parent=QMainWindow())
            with self.assertRaises(errors.ShownError):
                s.fetch_pv()
            self.assertEqual(len(boxes), 1, boxes)
            self.assertIn("429", boxes[0][2])
            self.assertIn("per hour", boxes[0][2])
            # without a parent (background fetch): no box, the reason is kept for the dialog
            boxes.clear()
            s.parent = None
            self.assertIsNone(s.fetch_pv())
            self.assertEqual(boxes, [])
            self.assertIn("429", s.last_error)
        finally:
            ninja.requests.get = orig


class AppSurvives(unittest.TestCase):
    """APP-01, DATA-02: with the global error hook an exception in a button handler no longer closes the app.
    Runs in a separate process, because without the hook the process aborts."""

    def _run(self, body):
        code = textwrap.dedent(f"""
            import os, sys
            sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r})
            import harness
            from PyQt5.QtCore import QTimer
            from PyQt5.QtWidgets import QApplication, QMainWindow, QLineEdit, QDialog, QPushButton
            from greenadvise import errors as errors
            errors.install_excepthook()
            app = QApplication.instance()
        """) + textwrap.dedent(body) + textwrap.dedent("""
            QTimer.singleShot(100, btn.click)
            QTimer.singleShot(1500, lambda: (print("APP SURVIVED", harness.MESSAGE_BOXES, flush=True), app.quit()))
            app.exec_()
        """)
        p = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=120, encoding="utf-8",
                           errors="replace")
        return p.returncode, p.stdout + p.stderr

    def test_battery_abc(self):
        rc, out = self._run("""
            from greenadvise.ui.input_workspace import WorkspaceManager
            from greenadvise.ui import toolbar_buttons as tb
            win = QMainWindow(); ws = WorkspaceManager(win); ws.setup(win)
            sp = tb.StoragePopupHandler(win, None, ws)
            dlg = QDialog(win)
            cap, eff, pw, capex = QLineEdit("abc"), QLineEdit("90"), QLineEdit("5"), QLineEdit("1150")
            btn = QPushButton("Save", dlg)
            btn.clicked.connect(lambda: sp._save_battery_data(cap, eff, pw, capex, dlg))
        """)
        self.assertEqual(rc, 0, out)
        self.assertIn("APP SURVIVED", out)
        boxes = out.split("APP SURVIVED", 1)[1].splitlines()[0]
        self.assertEqual(boxes.count("('critical'"), 1, out)          # one box, not a second 'Unexpected error'
        self.assertIn("Battery Input Error", boxes)

    def test_unexpected_error_is_shown(self):
        rc, out = self._run("""
            win = QMainWindow()
            btn = QPushButton("x", win)
            btn.clicked.connect(lambda: 1 / 0)
        """)
        self.assertEqual(rc, 0, out)
        self.assertIn("APP SURVIVED", out)
        self.assertIn("ZeroDivisionError", out)


class ResultPanelsInStep(unittest.TestCase):
    """RESULTS-14, RESULTS-15, APP-12: a run goes into all four panels or none; delete removes it everywhere."""

    def _window(self):
        from greenadvise.ui.results_workspace import (EmissionsWorkspaceManager, FinancialWorkspaceManager,
                                                    OptimizationTextAnalysisManager, OptimizationWorkspaceManager)
        win = QMainWindow()
        win.output_workspace = OptimizationWorkspaceManager(win)
        win.output_workspace.setup_layout()
        win.financial_workspace = FinancialWorkspaceManager(win)
        win.financial_workspace.setup_layout()
        win.emissions_workspace = EmissionsWorkspaceManager(win)
        win.emissions_workspace.setup_layout()
        win.text_analysis_workspace = OptimizationTextAnalysisManager(win)
        return win

    def _counts(self, win):
        return (win.output_workspace.tabs.count(), len(getattr(win, "runs", [])),
                win.financial_workspace.tabs.count(), len(win.output_workspace.result_lists),
                win.emissions_workspace.tabs.count(), win.text_analysis_workspace.tabs.count(),
                win.text_analysis_workspace.tabs.count())

    def test_add_delete_and_failed_add(self):
        from greenadvise.ui.results_workspace import add_run, remove_run
        win = self._window()
        sel, meta = harness.base()
        meta["model_type"] = "deterministic"
        r = harness.solve_det(sel)
        self.assertEqual(add_run(win, r, meta, sel), "Optimization 1")
        sel2, meta2 = harness.base()
        harness.set_battery(sel2, meta2)
        meta2["model_type"] = "deterministic"
        r2 = harness.solve_det(sel2)
        self.assertEqual(add_run(win, r2, meta2, sel2), "Optimization 2")
        self.assertEqual(self._counts(win), (2,) * 7)
        remove_run(win, 0)
        self.assertEqual(self._counts(win), (1,) * 7)
        # the remaining run is the PV-only one in every panel (the export pairs them by index)
        self.assertNotIn("Battery", win.runs[0].financial["Technologies Used"])
        self.assertNotIn("Battery → Load", win.runs[0].series)
        # a failing KPI step adds nothing anywhere; the next name keeps counting
        bad = dict(meta)
        bad["PV Generation"] = dict(meta["PV Generation"], capex="not a number")
        with self.assertRaises(Exception):
            add_run(win, r, bad, sel)
        self.assertEqual(self._counts(win), (1,) * 7)
        self.assertEqual(add_run(win, r, meta, sel), "Optimization 4")


if __name__ == "__main__":
    unittest.main(verbosity=2)
