"""Select-inputs dialog: choosing between two entries of an exclusive group (found 2026-12-07 while writing the
getting-started manual; the bug was already in V1.1).

With two price inputs (single tariff + market prices) a click on the second one used to leave both unchecked, and the
run stopped with "No price data selected". A click on the second entry must select it and unselect the first.

Run:
    python -m unittest discover -s tests -v
"""
import unittest

import harness  # noqa: F401  (offscreen QApplication, scratch APPDATA)
import numpy as np
from PyQt5.QtCore import QPoint, Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QCheckBox, QDialog, QWidget

from greenadvise.ui.run_setup import PrepareData


class _Workspace:
    def get_workspace_data(self):
        z = np.ones(8760)
        return {"Data: Yearly Electricity Data": z, "Input: Yearly Electricity Inputs": {"annual_demand": "4000"},
                "Data: Single Tariff Data": z * 0.15, "Input: Single Tariff Inputs": {"buyback": "0.6"},
                "Data: Country Price Data": z * 0.10, "Input: Country Price Inputs": {"buyback": "0.6"}}


class ExclusiveGroup(unittest.TestCase):
    def test_second_price_entry_can_be_selected(self):
        app = QApplication.instance()
        parent = QWidget()
        seen = {}

        def act():
            # the selection dialog itself (other tests may leave hidden or visible dialogs behind)
            dialogs = [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()
                       and any(cb.text() == "Data: Country Price Data" for cb in w.findChildren(QCheckBox))]
            if not dialogs:
                QTimer.singleShot(200, act)
                return
            d = dialogs[-1]
            boxes = {cb.text(): cb for cb in d.findChildren(QCheckBox)}
            single, country = boxes["Data: Single Tariff Data"], boxes["Data: Country Price Data"]
            seen["start"] = (single.isChecked(), country.isChecked())
            QTest.mouseClick(country, Qt.LeftButton, pos=QPoint(8, country.height() // 2))
            app.processEvents()
            seen["after country"] = (single.isChecked(), country.isChecked())
            QTest.mouseClick(single, Qt.LeftButton, pos=QPoint(8, single.height() // 2))
            app.processEvents()
            seen["after single"] = (single.isChecked(), country.isChecked())
            d.reject()

        QTimer.singleShot(300, act)
        try:
            PrepareData(_Workspace()).run_input_selection_flow(parent)
        except Exception:
            pass                         # cancelled flow: only the checkbox states matter here
        self.assertEqual(seen.get("start"), (True, False))          # first entry preselected
        self.assertEqual(seen.get("after country"), (False, True))  # the clicked entry wins
        self.assertEqual(seen.get("after single"), (True, False))   # and back


if __name__ == "__main__":
    unittest.main()
