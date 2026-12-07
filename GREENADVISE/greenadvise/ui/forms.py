"""Shared checks of the input dialogs (UI Phase 3).

Every Save button of the input dialogs first calls `numbers_ok(dialog)`: all visible text fields of the dialog hold
numbers (a decimal point or a decimal comma, as `parse_number` accepts; an empty field is left to the dialog's own
rules). A field that is not a number is outlined in red and one message lists them all, instead of an error later at
the fetch, the simulation or the optimisation.
"""
from PyQt5.QtWidgets import QFormLayout, QLabel, QLineEdit, QMessageBox

from greenadvise.core.numparse import parse_number

TEXT_FIELD = "textField"          # set this property on a QLineEdit that may hold text


def _label_of(field):
    """Text of the label in front of a field (QFormLayout row or the QLabel just before it in a box layout)."""
    parent = field.parentWidget()
    while parent is not None:
        lay = parent.layout()
        if isinstance(lay, QFormLayout):
            lab = lay.labelForField(field)
            if lab is not None:
                return lab.text()
        parent = parent.parentWidget()
    lay = field.parentWidget().layout() if field.parentWidget() is not None else None
    if lay is not None:
        for i in range(lay.count()):
            it = lay.itemAt(i)
            if it is not None and it.widget() is field and i > 0:
                prev = lay.itemAt(i - 1).widget()
                if isinstance(prev, QLabel):
                    return prev.text()
    return field.placeholderText() or "a field"


def _mark(field, bad):
    field.setProperty("invalid", bool(bad))
    field.style().unpolish(field)
    field.style().polish(field)


def bad_fields(dialog):
    """Visible, enabled text fields of `dialog` whose text is not a number (empty fields are skipped)."""
    bad = []
    for field in dialog.findChildren(QLineEdit):
        if not field.isVisibleTo(dialog) or not field.isEnabled() or field.isReadOnly() or field.property(TEXT_FIELD):
            continue
        if field.parent() is not None and field.parent().metaObject().className() in ("QDateEdit", "QSpinBox",
                                                                                      "QDoubleSpinBox", "QComboBox"):
            continue
        text = field.text().strip()
        try:
            if text:
                parse_number(text)
            _mark(field, False)
        except ValueError:
            _mark(field, True)
            bad.append(field)
    return bad


def numbers_ok(dialog):
    """True when every number field of the dialog holds a number; otherwise one message and False."""
    bad = bad_fields(dialog)
    if not bad:
        return True
    names = []
    for f in bad:
        label = _label_of(f).rstrip(": ").strip() or "a field"
        names.append(f"• {label}: '{f.text().strip()}'")
    QMessageBox.warning(dialog, "Please check the inputs",
                        "These fields need a number (a decimal comma is fine, e.g. 0,9):\n\n" + "\n".join(names))
    bad[0].setFocus()
    return False
