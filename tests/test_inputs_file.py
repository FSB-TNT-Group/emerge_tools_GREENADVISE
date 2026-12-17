"""Inputs file (Save / Open in the Configured inputs panel): what is saved comes back unchanged, a wrong file changes
nothing, and a run from opened inputs gives the same result.

Run:
    python -m unittest discover -s tests -v
"""
import os
import tempfile
import unittest

import harness
import numpy as np
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QDialog, QMainWindow, QPushButton, QWidget

from greenadvise.ui.input_workspace import WorkspaceManager, inputs_from_json, inputs_to_json
from greenadvise.ui.run_setup import PrepareData

SEL, META = harness.CASES["T5_B"]()          # PV 10 kW, 23,750 kWh, battery 15 kWh / 7.5 kW, single tariff 0.15 €/kWh


def panel(items):
    wm = WorkspaceManager(QMainWindow())
    for key, value in items.items():
        category, _, name = key.partition(": ")
        wm.update(category, name, value, coordinates=False)
    return wm


def t5b_items():
    """The panel items the dialogs store for T5_B (as in the application)."""
    return {
        "Data: PV Fetch Data": SEL["PV Generation"],
        "Input: PV Fetch Inputs": dict(META["PV Generation"]),
        "Data: Yearly Electricity Data": SEL["Electricity Demand"],
        "Input: Yearly Electricity Inputs": dict(META["Electricity Demand"]),
        "Data: Country Price Data": SEL["Price Data"],
        "Input: Country Price Inputs": dict(SEL["Price Data Inputs"]),
        "Input: Battery Inputs": dict(SEL["Battery Inputs"]),
    }


def same(a, b):
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        return isinstance(a, np.ndarray) and isinstance(b, np.ndarray) and np.array_equal(a, b)
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


class RoundTrip(unittest.TestCase):
    def test_save_and_open_give_the_same_panel(self):
        items = t5b_items()
        items["Data: Uploaded Price Data (stochastic)"] = [SEL["Price Data"] * f for f in (0.9, 1.0, 1.1)]
        items["Data: Thermal Yearly Heating"] = np.linspace(0, 1, 8760) / 3          # not exact in decimal
        items["Input: Previous Heating System"] = {"mode": "System type", "emission_value": 0.22, "fuel_price": "0.05"}
        wm = panel(items)
        path = os.path.join(tempfile.mkdtemp(), "inputs.json")
        wm.save_to_file(path, 45.815, 15.9819)
        wm2 = panel({"Input: Battery Inputs": {"capacity": "1"}})                    # replaced on open
        self.assertEqual(wm2.load_from_file(path), (45.815, 15.9819))
        a, b = wm.get_workspace_data(), wm2.get_workspace_data()
        self.assertEqual(list(a), list(b))
        for k in a:
            self.assertTrue(same(a[k], b[k]), k)                                     # arrays equal to the bit

    def test_warning_mark_is_not_saved(self):
        items, _, _ = inputs_from_json(inputs_to_json({"⚠️ Input: PV Fetch Inputs": {"tilt": "30"}}, 45.0, 16.0))
        self.assertEqual(list(items), ["Input: PV Fetch Inputs"])

    def test_wrong_files_change_nothing(self):
        wm = panel({"Input: Battery Inputs": {"capacity": "6"}})
        before = wm.get_workspace_data()
        good = inputs_to_json({"Data: X": np.ones(3)}, 45.0, 16.0)
        for text, msg in (("not json", "not JSON"), ('{"app": "other", "inputs": {}}', "not a GREENADVISE"),
                          (good.replace('"Data: X"', '"Results: X"'), "Unknown entry"),
                          (good.replace("[1.0, 1.0, 1.0]", '[1.0, "a", 1.0]'), "not numbers"),
                          (good.replace('"latitude": 45.0', '"latitude": 95.0'), "map location"),
                          (good.replace('"format": 1', '"format": 9'), "format")):
            path = os.path.join(tempfile.mkdtemp(), "bad.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            with self.assertRaisesRegex(ValueError, msg):
                wm.load_from_file(path)
            self.assertTrue(same(wm.get_workspace_data(), before))


class MainWindowButtons(unittest.TestCase):
    def test_save_and_open_buttons(self):
        """MainWindow._save_inputs / _open_inputs on a stand-in window (the real one needs the map's web engine,
        which crashes off screen): real panel, map entries faked."""
        from unittest import mock
        import main_app

        class Map:
            coords = (44.5, 16.25)

            def get_coordinates(self):
                return self.coords

            def update_entries(self, lat, lon):
                self.coords = (lat, lon)

            def update_map(self):
                pass

        class Win:
            INPUTS_FILTER = main_app.MainWindow.INPUTS_FILTER
            _save_inputs = main_app.MainWindow._save_inputs
            _open_inputs = main_app.MainWindow._open_inputs
            _get_coords = main_app.MainWindow._get_coords

        win = Win()
        win.workspace_manager, win.map_widget = panel(t5b_items()), Map()
        path = os.path.join(tempfile.mkdtemp(), "inputs.json")
        with mock.patch.object(main_app.QFileDialog, "getSaveFileName", return_value=(path, "")):
            win._save_inputs()
        win.workspace_manager.clear()
        win.map_widget.coords = (45.0, 15.0)
        with mock.patch.object(main_app.QFileDialog, "getOpenFileName", return_value=(path, "")):
            win._open_inputs()
        self.assertEqual(sorted(win.workspace_manager.get_workspace_data()), sorted(t5b_items()))
        self.assertEqual(win.map_widget.coords, (44.5, 16.25))


class SameRun(unittest.TestCase):
    @staticmethod
    def _select(wm):
        """Select inputs with the defaults (every group's first entry), Continue."""
        def act():
            ds = [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()
                  and w.windowTitle() == "Select Inputs for Optimization"]
            if not ds:
                QTimer.singleShot(200, act)
                return
            next(b for b in ds[-1].findChildren(QPushButton) if b.text() == "Continue").click()
        QTimer.singleShot(300, act)
        return PrepareData(wm).run_input_selection_flow(QWidget())

    def test_run_from_opened_inputs_equals_original(self):
        wm = panel(t5b_items())
        path = os.path.join(tempfile.mkdtemp(), "inputs.json")
        wm.save_to_file(path, 45.815, 15.9819)
        wm2 = panel({})
        wm2.load_from_file(path)
        a, b = self._select(wm), self._select(wm2)
        self.assertTrue(same(a["selected_inputs"], b["selected_inputs"]))
        self.assertTrue(same(a["input_metadata"], b["input_metadata"]))
        objectives = []
        for run in (a, b):
            harness.solve_det(run["selected_inputs"])
            objectives.append(harness.solve_det.last_objective)
        self.assertAlmostEqual(objectives[0], objectives[1], delta=1e-6)


if __name__ == "__main__":
    unittest.main()
