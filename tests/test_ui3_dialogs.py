"""UI Phase 3 checks: input dialogs on the theme, one Save style, numbers checked before saving.

Run:
    python -m unittest discover -s tests -v
"""
import os
import re
import unittest

import harness
from PyQt5.QtWidgets import QDialog, QFormLayout, QLineEdit, QMainWindow, QPushButton, QWidget

SRC = harness.APP
TB = os.path.join(SRC, "greenadvise", "ui", "toolbar_buttons.py")


class Forms(unittest.TestCase):
    def _dialog(self, values):
        d = QDialog()
        form = QFormLayout(d)
        fields = []
        for label, text in values:
            f = QLineEdit(text)
            form.addRow(label, f)
            fields.append(f)
        d.show()
        return d, fields

    def test_numbers_ok(self):
        from greenadvise.ui import forms
        d, f = self._dialog([("Capacity (kW)", "5,5"), ("CapEX (€)", "1000"), ("Month 6 (kWh)", "")])
        self.assertTrue(forms.numbers_ok(d))
        d.close()
        harness.MESSAGE_BOXES.clear()
        d, f = self._dialog([("Capacity (kW)", "5 kW"), ("CapEX (€)", "1000"), ("Efficiency (%)", "abc")])
        self.assertFalse(forms.numbers_ok(d))
        self.assertTrue(f[0].property("invalid"))
        self.assertFalse(f[1].property("invalid"))
        kind, title, text = harness.MESSAGE_BOXES[-1]
        self.assertIn("Capacity (kW): '5 kW'", text)
        self.assertIn("Efficiency (%): 'abc'", text)
        f[0].setText("5")
        f[2].setText("90")
        self.assertTrue(forms.numbers_ok(d))
        self.assertFalse(f[0].property("invalid"))
        d.close()


class Source(unittest.TestCase):
    def setUp(self):
        with open(TB, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_every_save_is_primary_and_checked(self):
        saves = len(re.findall(r'QPushButton\("Save"\)', self.text))
        self.assertGreater(saves, 20)
        self.assertEqual(len(re.findall(r'set_variant\(save_(?:btn|button), "primary"\)', self.text)), saves)
        self.assertEqual(self.text.count("forms.numbers_ok("), saves)

    def test_no_old_black_frames(self):
        self.assertNotIn("solid black", self.text)
        self.assertNotIn("GenerationPopupHandler.style", self.text)


class BatteryDialog(unittest.TestCase):
    """The real battery dialog: a word in a number field is refused before anything is saved."""

    def test_invalid_number_not_saved(self):
        from greenadvise.ui import toolbar_buttons as tb
        saved = []

        class _WM:
            def update(self, *a, **k):
                saved.append(a)

            def show_success(self, *a):
                pass

        opened = []
        orig = QDialog.exec

        def fake_exec(self):                       # do not block: keep the dialog open for the test
            opened.append(self)
            self.show()
            return 0
        QDialog.exec = fake_exec
        try:
            win = QMainWindow()
            h = tb.StoragePopupHandler(win, QWidget(), _WM())
            h._show_battery_popup()
        finally:
            QDialog.exec = orig
        dlg = opened[-1]
        cap = [f for f in dlg.findChildren(QLineEdit) if f.isVisibleTo(dlg)][0]
        cap.setText("ten")
        save = [b for b in dlg.findChildren(QPushButton) if b.text() == "Save"][0]
        self.assertEqual(save.property("variant"), "primary")
        harness.MESSAGE_BOXES.clear()
        save.click()
        self.assertEqual(saved, [])
        self.assertTrue(cap.property("invalid"))
        self.assertIn("'ten'", harness.MESSAGE_BOXES[-1][2])
        dlg.close()


if __name__ == "__main__":
    unittest.main()
