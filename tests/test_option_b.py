"""Option B (decision 2026-12-05): one 'CO₂ and Externalities' dialog and 'Previous system' as the input of the old
heating, stored as 'Previous Heating System'. The results do not change (the regression cases now use the new
place; R1_yearly_pv_only keeps the old place to test the fallback).

Run:
    python -m unittest discover -s tests -v
"""
import unittest

import harness
from PyQt5.QtWidgets import QCheckBox, QDialog, QLineEdit, QMainWindow, QPushButton, QTabWidget, QWidget


class _WM:
    def __init__(self):
        self.saved = {}

    def update(self, kind, name, value, **k):
        self.saved[name] = dict(value)

    def show_success(self, *a):
        pass

    def get_workspace_data(self):
        return {f"Input: {k}": v for k, v in self.saved.items()}


class _NoBlock:
    """QDialog.exec / exec_ show the dialog and return, so a test can drive it."""

    def __enter__(self):
        self.opened = []
        # the class's own descriptors: `QDialog.exec_` gives a bound-to-class object, and putting that back broke
        # every later exec_() of the test run ("first argument of unbound method must have type 'QDialog'")
        self.orig = (QDialog.__dict__["exec"], QDialog.__dict__["exec_"])

        def fake(dlg):
            self.opened.append(dlg)
            dlg.show()
            return 0
        QDialog.exec = QDialog.exec_ = fake
        return self

    def __exit__(self, *a):
        QDialog.exec, QDialog.exec_ = self.orig


class Kpi(unittest.TestCase):
    def test_old_heating_inputs_place(self):
        from greenadvise.core import kpi
        new = {"mode": "custom", "fuel_price": 0.05}
        old = {"mode": "System type", "fuel_price": 0.08}
        self.assertEqual(kpi.old_heating_inputs({"Previous Heating System": new,
                                                 "CO₂ Emissions": {"Thermal Emission Inputs": old}}), new)
        self.assertEqual(kpi.old_heating_inputs({"CO₂ Emissions": {"Thermal Emission Inputs": old}}), old)
        self.assertEqual(kpi.old_heating_inputs({}), {})

    def test_same_result_in_both_places(self):
        sel, meta = harness.CASES["T6_cop3"]()
        meta["model_type"] = "deterministic"
        r = harness.solve_det(sel)
        from greenadvise.core import kpi
        new = kpi.financials(r, meta, sel)
        old_sel = dict(sel)
        th = old_sel.pop("Previous Heating System")
        old_sel["CO₂ Emissions"] = dict(sel["CO₂ Emissions"], **{"Thermal Emission Inputs": th})
        old = kpi.financials(r, meta, old_sel)
        self.assertEqual(new["Annual benefit [€]"], old["Annual benefit [€]"])
        self.assertGreater(new["_fuel_save"], 0)


class Dialogs(unittest.TestCase):
    def test_co2_and_externalities_has_two_tabs(self):
        from greenadvise.ui import toolbar_buttons as tb
        with _NoBlock() as nb:
            h = tb.Co2ExternalitiesPopupHandler(QMainWindow(), QWidget(), _WM())
            h.show_popup()
        dlg = nb.opened[-1]
        self.assertEqual(dlg.windowTitle(), "CO₂ and Externalities")
        tabs = dlg.findChild(QTabWidget)
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], ["Grid electricity", "Old heating"])
        texts = [c.text() for c in dlg.findChildren(QCheckBox)]
        self.assertIn("Emissions by Electricity generation based on country", texts)
        self.assertEqual(sum("External cost based on country" == x for x in texts), 2)   # grid and old heating
        dlg.close()

    def test_previous_system_stores_the_old_heating(self):
        from greenadvise.ui import toolbar_buttons as tb
        wm = _WM()
        with _NoBlock() as nb:
            h = tb.PreviousSystemPopupHandler(QMainWindow(), QWidget(), wm)
            h.show_popup()
            main = nb.opened[-1]
            self.assertEqual(main.windowTitle(), "Previous system")
            custom = [c for c in main.findChildren(QCheckBox) if c.text().startswith("Custom values")][0]
            custom.setChecked(True)                      # opens the custom sub-dialog
            sub = nb.opened[-1]
            fields = [f for f in sub.findChildren(QLineEdit) if f.isVisibleTo(sub)]
            for f, v in zip(fields, ("0.9", "0.05", "0.223")):   # efficiency, fuel price, CO₂ factor
                f.setText(v)
            [b for b in sub.findChildren(QPushButton) if b.text() == "Save"][0].click()
        self.assertIn("Previous Heating System", wm.saved)
        saved = wm.saved["Previous Heating System"]
        self.assertEqual((saved["system_efficiency"], saved["fuel_price"], saved["emission_value"]), (0.9, 0.05, 0.223))
        self.assertNotIn("Thermal Emission Inputs", wm.saved)
        main.close()

    def test_toolbar(self):
        import main_app
        win = main_app.MainWindow()
        self.assertFalse(hasattr(win, "_temis_btn"))
        self.assertIn("_prev_btn", main_app.MainWindow._STEP_RULES)
        self.assertTrue(main_app.MainWindow._STEP_RULES["_prev_btn"]("Previous Heating System"))
        self.assertTrue(main_app.MainWindow._STEP_RULES["_emis_btn"]("Thermal External Cost Inputs"))
        win.close()


if __name__ == "__main__":
    unittest.main()
