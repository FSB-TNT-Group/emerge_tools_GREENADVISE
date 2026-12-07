"""Dialog-side adapter of the Renewables.ninja client (`services/ninja.py`).

Holds the inputs a dialog filled in (PV, wind, temperature, demand), calls the client and turns a failure into a
message for the user. All HTTP, caching and data checks live in `ninja.py`.
"""
import sys

import numpy as np
from PyQt5.QtWidgets import QMessageBox

from greenadvise.errors import ShownError, already_shown, in_gui_thread
from greenadvise.services import ninja
from greenadvise.services.ninja import NinjaError


def trim_leap_day(array, target=8760):
    """Series of length 8760: a longer one is cut to 8760, a shorter one is returned unchanged."""
    if array is None:
        return None
    if isinstance(array, (list, np.ndarray)):
        arr = np.asarray(array, dtype=float).reshape(-1)
        return arr[:target] if arr.size > target else arr
    return array


class NinjaScraper:
    def __init__(self, api_key, lat, lon,
                 pv_inputs=None, wind_inputs=None,
                 demand_inputs=None, temperature_inputs=None, parent=None):
        self.api_key = (api_key or "").strip()          # the user's key (config.json); never hard-coded or printed
        self.lat = lat
        self.lon = lon
        self.pv_inputs = pv_inputs
        self.wind_inputs = wind_inputs
        self.demand_inputs = demand_inputs
        self.temperature_inputs = temperature_inputs
        self.parent = parent
        self.last_error = ""

    def _has_none(self, d, ignore_keys=None):
        if d is None:
            return True
        ignore_keys = ignore_keys or []
        return any(v is None for k, v in d.items() if k not in ignore_keys)

    def _notify(self, title, message):
        if self.parent:
            if already_shown():   # already shown to the user: re-raise it without a second message box
                raise sys.exc_info()[1]
            if not in_gui_thread():   # worker thread: no message box here, the worker passes the text on
                raise ValueError(f"{title}: {message}")
            QMessageBox.critical(self.parent, title, message)
            raise ShownError(title, message)
        else:
            self.last_error = f"{title}: {message}"
            try:
                print(self.last_error)
            except (UnicodeEncodeError, AttributeError, OSError):   # cp1250 console / no console
                pass

    def _call(self, fetch, *args):
        """Run one client fetch; on failure tell the user and return None."""
        self.last_error = ""
        try:
            return fetch(self.api_key, self.lat, self.lon, *args)
        except NinjaError as e:
            self._notify(e.title, str(e))
            return None

    def fetch_pv(self):
        if self._has_none(self.pv_inputs, ignore_keys=["tracking"]):
            self._notify("Missing Input", "Skipping PV fetch due to incomplete inputs.")
            return
        p = self.pv_inputs
        print("Fetching PV data...")
        return self._call(ninja.fetch_pv, p["year"], p["capacity"], p.get("tracking"), p["tilt"], p["azimuth"],
                          p["loss"])

    def fetch_radiance(self):
        """Irradiance on the module plane + air temperature, for the PV and solar-collector simulators."""
        if self._has_none(self.pv_inputs, ignore_keys=["tracking"]):
            self._notify("Missing Input", "Skipping Radiance due to incomplete inputs.")
            return
        p = self.pv_inputs
        print("Fetching Radiance data...")
        return self._call(ninja.fetch_irradiance, p["year"], p.get("tracking", "None"), p["tilt"], p["azimuth"])

    def fetch_speed(self):
        if self._has_none(self.wind_inputs):
            self._notify("Missing Input", "Skipping Wind speed due to incomplete inputs.")
            return
        w = self.wind_inputs
        print("Fetching Wind speed...")
        return self._call(ninja.fetch_wind_speed, w["year"], w.get("hub_height", "80"),
                          w.get("turbine_model", "Vestas V90 2000"))

    def fetch_wind(self):
        if self._has_none(self.wind_inputs):
            self._notify("Missing Input", "Skipping Wind fetch due to incomplete inputs.")
            return
        w = self.wind_inputs
        print("Fetching Wind data...")
        return self._call(ninja.fetch_wind, w["year"], w["capacity"], w["hub_height"], w["turbine_model"])

    def fetch_demand(self):
        if self._has_none(self.demand_inputs):
            self._notify("Missing Input", "Skipping Demand fetch due to incomplete inputs.")
            return
        print("Fetching Demand data...")
        return self._call(ninja.fetch_demand, self.demand_inputs["year"], self.demand_inputs)

    def fetch_temperature(self):
        if self._has_none(self.temperature_inputs):
            self._notify("Missing Input", "Skipping Temperature fetch due to incomplete temperature inputs.")
            return
        if "year" not in self.temperature_inputs:
            self._notify("Missing Input", "Temperature inputs must include 'year'.")
            return
        print("Fetching Temperature data...")
        return self._call(ninja.fetch_temperature, self.temperature_inputs["year"])
