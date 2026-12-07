from greenadvise.core.numparse import parse_number
import sys
from greenadvise.errors import ShownError, already_shown, in_gui_thread
import numpy as np
from PyQt5.QtWidgets import QMessageBox
from greenadvise.services.ninja_scraper import NinjaScraper

class TechnologySimulator:
    def __init__(self, parent=None):
        self.parent = parent

    def _notify(self, title, message):
        if self.parent:
            if already_shown():   # already shown to the user: re-raise it without a second message box
                raise sys.exc_info()[1]
            if not in_gui_thread():   # worker thread: no message box here, the worker passes the text on
                raise ValueError(f"{title}: {message}")
            QMessageBox.critical(self.parent, title, message)
            raise ShownError(title, message)
        else:
            print(f"{title}: {message}")

    # Flat-plate collector, linear efficiency curve (EN 12975 form without the a2 term):
    #   eta = ETA0 - A1 * (T_water - T_air) / G
    # ETA0 and A1 are the values the app always used (0.8; 0.7 BTU/h·ft²·°F = 3.975 W/m²·K). Before R3 the
    # temperature difference was fixed at 20 °F (11.1 K) all year, so winter output was overstated (DATA-19).
    ETA0 = 0.8
    A1 = 0.7 * 5.678263                       # W/(m²·K)
    DEFAULT_WATER_TEMP = 45.0                 # °C heating water; 35 °C for floor heating
    DEFAULT_LOOP_LOSS = 0.1                   # share of collector heat lost in pipes and heat exchanger (dialog default)

    def solar_collector_simulator(self, solar_collector_inputs, radiance_and_temp):
        """Hourly collector heat delivered to the buffer tank [kWh] from plane irradiance [kW/m²] and air
        temperature [°C]: collector output × (1 − loop loss). The tank's own loss (%/day) is in the LP."""
        try:
            area = parse_number(solar_collector_inputs["area"])
            raw_loss = str(solar_collector_inputs.get("loss", "") or "").strip()
            loop_loss = parse_number(raw_loss) if raw_loss else self.DEFAULT_LOOP_LOSS
            if not 0 <= loop_loss < 1:
                raise ValueError("the loop heat loss must be a fraction between 0 and 1 (e.g. 0.1 = 10 %)")
            raw_tw = str(solar_collector_inputs.get("water_temp", "") or "").strip()
            t_water = parse_number(raw_tw) if raw_tw else self.DEFAULT_WATER_TEMP
            if not 10 <= t_water <= 95:
                raise ValueError("the heating water temperature must be between 10 and 95 °C")
            g = np.asarray(radiance_and_temp["direct"], dtype=float) + np.asarray(radiance_and_temp["diffuse"],
                                                                                  dtype=float)   # kW/m²
            t_air = np.asarray(radiance_and_temp["temperature"], dtype=float)
            eta = np.zeros_like(g)
            sun = g > 0
            eta[sun] = self.ETA0 - self.A1 * (t_water - t_air[sun]) / (g[sun] * 1000.0)
            eta = np.clip(eta, 0.0, 1.0)
            return eta * g * area * (1.0 - loop_loss)      # kWh per hour into the buffer tank

        except Exception as e:
            self._notify("Simulation Error", f"Solar collector simulation failed: {str(e)}")
            return None

    def pv_simulator(self, pv_simulate_inputs, radiance_and_temp):
        PR  = 0.9
        try:
            Pmax = parse_number(pv_simulate_inputs["Pmax"])
            NOCT = parse_number(pv_simulate_inputs["NOCT"])
            gama = parse_number(pv_simulate_inputs["γ"])
            direct = radiance_and_temp["direct"]
            diffuse = radiance_and_temp["diffuse"]
            temp = radiance_and_temp["temperature"]

            P = Pmax * 1000

            G_total_kW = (direct + diffuse) * 1000
            T_cell = temp + ((NOCT-20)/800) * G_total_kW
            P_calac_adj = P *(G_total_kW / 1000) *(1 + (gama / 100) * (T_cell - 25)) * PR / 1000  # convert W to kW

            return P_calac_adj

        except Exception as e:
            self._notify("Simulation Error", f"PV simulation failed: {str(e)}")
            return None

    def wind_simulator(self, wind_simulate_inputs, wind_speed):

        air_density = 1.225
        efficiency = 0.4
        P_calc = np.zeros(8760)
        try:
            P_rated = parse_number(wind_simulate_inputs['rated_power'])
            rotor_radius = parse_number(wind_simulate_inputs['rotor_radius'])
            cut_in_ws = parse_number(wind_simulate_inputs['cut_in_wind_speed'])
            rated_ws = parse_number(wind_simulate_inputs['rated_wind_speed'])
            cut_off = parse_number(wind_simulate_inputs['cut_off_wind_speed'])

            swept_area = np.pi * rotor_radius ** 2

            P_raw = (0.5 * air_density * swept_area * (wind_speed ** 3) * efficiency) / 1000

            P_calc = np.where(
            (wind_speed < cut_in_ws) | (wind_speed >= cut_off),
            0,
            np.where(
                wind_speed < rated_ws,
                np.minimum(P_raw, P_rated),
                P_rated
                )
            )

            return P_calc

        except Exception as e:
            self._notify("Simulation Error", f"Wind simulation failed: {str(e)}")
            return None