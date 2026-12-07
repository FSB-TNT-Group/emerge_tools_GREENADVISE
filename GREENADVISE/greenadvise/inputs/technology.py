from greenadvise.core.numparse import parse_number
import sys
from greenadvise.errors import ShownError, already_shown, in_gui_thread
from PyQt5.QtWidgets import QMessageBox


class Technology:
    def __init__(self, parent=None):
        self.parent = parent

    def _notify(self, title, message):
        if self.parent:
            if already_shown():   # already shown to the user: re-raise it without a second message box
                raise sys.exc_info()[1]
            if not in_gui_thread():   # worker thread: no message box here, the worker passes the text on
                raise ValueError(f"{title}: {message}")
            QMessageBox.critical(self.parent, title, message)
            raise ShownError(f"{title}: {message}")
        else:
            print("[Error]", message)

    def _validate_numeric_dict(self, inputs, context_name, ranges=None):
        """Every field must be a number; `ranges` = {field: (low, high, low_inclusive)} (MODEL_DET-12)."""
        validated = {}
        for key, val in inputs.items():
            try:
                validated[key] = parse_number(val)
            except (ValueError, TypeError):
                self._notify(f"{context_name} Input Error", f"'{key}' must be a number (int or float).")
        for key, (low, high, low_inclusive) in (ranges or {}).items():
            if key not in validated:
                continue
            v = validated[key]
            too_low = v < low if low_inclusive else v <= low
            if too_low or (high is not None and v > high):
                bound = f"{'at least' if low_inclusive else 'above'} {low:g}"
                if high is not None:
                    bound += f" and at most {high:g}"
                self._notify(f"{context_name} Input Error", f"'{key}' must be {bound} (got {v:g}).")
        return validated

    def validate_heat_pump(self, hp_inputs):
        return self._validate_numeric_dict(hp_inputs, "Heat Pump", {
            "Heating Capacity (kW)": (0, None, True), "Cooling Capacity (kW)": (0, None, True),
            "COP": (0, None, False), "EER": (0, None, False), "capex": (0, None, True), "opex": (0, None, True)})

    def validate_solar_collector(self, sc_inputs):
        return self._validate_numeric_dict(sc_inputs, "Solar Collector")

    def validate_battery(self, battery_inputs):
        return self._validate_numeric_dict(battery_inputs, "Battery", {
            "Capacity (kWh)": (0, None, True), "Efficiency (%)": (0, 100, False),
            "Rated Power (kW)": (0, None, True), "CapEX (€)": (0, None, True)})

    def validate_buffer_tank(self, buffer_inputs):
        return self._validate_numeric_dict(buffer_inputs, "Buffer Tank", {
            "Capacity (kWh)": (0, None, True), "Rated Power (kW-thermal)": (0, None, True),
            "Heat loss (%/day)": (0, 99.99, True), "CapEX (€)": (0, None, True), "OpEX (€/year)": (0, None, True)})

    def validate_emissions(self, emissions_inputs):
        return self._validate_numeric_dict(emissions_inputs, "Emissions")

if __name__ == "__main__":
    print("This is a helper script for validating technology inputs.")
