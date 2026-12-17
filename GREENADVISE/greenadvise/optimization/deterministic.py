import numpy as np

from PyQt5.QtCore import QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QProgressBar, QPushButton, QMessageBox, QHBoxLayout,
                             QSizePolicy, QSpacerItem, QLabel)
from PyQt5.QtCore import Qt
import pyomo.environ as pye
from greenadvise.optimization.cbc_path import get_cbc_executable_path
import traceback
from greenadvise.errors import show_error
from greenadvise.core.numparse import parse_number
from greenadvise.ui.results_workspace import add_run
from greenadvise.core import kpi as kpi
from greenadvise.core import model_builder as model_builder


class OptimizationInputPreparator:
    """Inputs → Pyomo model of one year (8760 h) → result series.

    Reads and checks the inputs; the LP itself (variables, constraints, agreed objective) is built by
    model_builder.py, shared with the stochastic model. Capacities are parameters; the LP decides the hourly flows.
    """
    unmet_penalty = 10000          # €/kWh of unmet electricity, heating or cooling demand
    curtailment_cost = 10000       # €/kWh of curtailed PV, wind or collector heat (D4: own parameter, high)
    soe_start = 0.5                # D6: battery and buffer start the year half full; the end state is free
    buffer_loss_per_day = 1.0      # % of the stored heat lost per day (decision 2026-10-28) → retention 1 − 0.01/24 per h

    def __init__(self, selected_inputs):
        self.inputs = selected_inputs
        self.required_length = 8760
        self._check_required_inputs()
        self._initialize_defaults()
        self._unpack_inputs()
        self._check_ranges()

    def _check_required_inputs(self):
        if "Price Data" not in self.inputs:
            raise ValueError("Missing 'Price Data' input.")

        if not any(k in self.inputs for k in ["Electricity Demand", "Thermal Demand", "Thermal + Electricity Demand"]):
            raise ValueError("At least one type of demand is required.")

    def _initialize_defaults(self):
        self.pv_generation = np.zeros(self.required_length)
        self.wind_generation = np.zeros(self.required_length)

        self.battery_capacity = self.battery_efficiency = self.battery_rated_power = None
        self.buffer_capacity = self.buffer_rated_power = self.buffer_retention = None
        self.buyback = 0.0

        self.heat_pump_cop = 1
        self.heat_pump_eer = 1
        self.heat_pump_heating_capacity = self.heat_pump_cooling_capacity = None

        self.heating_demand = np.zeros(self.required_length)
        self.cooling_demand = np.zeros(self.required_length)
        self.electricity_demand = np.zeros(self.required_length)

        self.buy_price = np.zeros(self.required_length)
        self.sell_price = np.zeros(self.required_length)
        self.thermal_price = np.zeros(self.required_length)   # €/kWh of heat from the old system (f/η)

        self.grid_limit = float('inf')
        self.solar_collector_generation = np.zeros(self.required_length)

    def _to_float_array(self, val):
        arr = np.array(val, dtype=float)
        if arr.shape[0] != self.required_length:
            raise ValueError(f"Expected array of length {self.required_length}, got {arr.shape[0]}")
        return arr

    @staticmethod
    def _num(d, key, default, what):
        try:
            return parse_number(d.get(key, default))
        except (ValueError, TypeError):
            raise ValueError(f"{what}: '{d.get(key)}' is not a number.")

    def _unpack_inputs(self):

        try:
            self.grid_limit = parse_number(self.inputs["Grid Power Limit"])
        except (ValueError, TypeError, KeyError):
            raise ValueError(f"Invalid grid power limit: {self.inputs.get('Grid Power Limit')!r}")

        self.buy_price = self._to_float_array(self.inputs["Price Data"])

        buyback_str = (self.inputs.get("Price Data Inputs") or {}).get("buyback")
        if buyback_str not in (None, ""):
            try:
                self.buyback = parse_number(buyback_str)
            except ValueError:
                raise ValueError(f"Invalid buy-back factor: {buyback_str!r}")
        self.sell_price = self.buy_price * self.buyback

        skip_thermal = "Thermal + Electricity Demand" in self.inputs

        if skip_thermal:
            self.electricity_demand = self._to_float_array(self.inputs["Thermal + Electricity Demand"])
        else:
            td = self.inputs.get("Thermal Demand", {})
            if "heating" in td:
                self.heating_demand = self._to_float_array(td["heating"])
            if "cooling" in td:
                self.cooling_demand = self._to_float_array(td["cooling"])

            if "Electricity Demand" in self.inputs:
                self.electricity_demand = self._to_float_array(self.inputs["Electricity Demand"])

        # Heat from the old heating system costs f/η per kWh (yearly mode: fuel bill / heating demand).
        # Used for the solar collector term (D1); the reported fuel saving is computed in kpi.py.
        if "Thermal Demand" in self.inputs:
            th = kpi.thermal_system(self.inputs, float(np.sum(self.heating_demand)))
            self.thermal_price = np.full(self.required_length, th["cost_per_kwh_th"])

        if "PV Generation" in self.inputs:
            self.pv_generation = self._to_float_array(self.inputs["PV Generation"])

        if "Wind Generation" in self.inputs:
            self.wind_generation = self._to_float_array(self.inputs["Wind Generation"])

        if "Solar Collector Generation" in self.inputs:
            self.solar_collector_generation = self._to_float_array(self.inputs["Solar Collector Generation"])

        if "Battery Inputs" in self.inputs:
            b = self.inputs["Battery Inputs"]
            self.battery_capacity = self._num(b, "capacity", 0, "Battery capacity")
            self.battery_efficiency = self._num(b, "efficiency", 100, "Battery efficiency") / 100.0
            self.battery_rated_power = self._num(b, "rated_power", 0, "Battery rated power")

        if not skip_thermal:
            if "Buffer Tank Inputs" in self.inputs:
                buf = self.inputs["Buffer Tank Inputs"]
                self.buffer_capacity = self._num(buf, "capacity", 0, "Buffer tank capacity")
                self.buffer_rated_power = self._num(buf, "rated power", 0, "Buffer tank rated power")
                # Heat loss in % per day (decided 1 %/day). Workspaces saved before R1 only have the old
                # "retention factor" (%/h, default 98 = 38 %/day); it is not used any more.
                loss = self._num(buf, "loss per day", self.buffer_loss_per_day, "Buffer tank heat loss")
                self.buffer_loss_pct_day = loss
                self.buffer_retention = 1.0 - loss / 100.0 / 24.0

            if "Heat Pump Inputs" in self.inputs:
                hp = self.inputs["Heat Pump Inputs"]
                self.heat_pump_cop = self._num(hp, "cop", 1, "Heat pump COP")
                self.heat_pump_eer = self._num(hp, "eer", 1, "Heat pump EER")
                self.heat_pump_heating_capacity = self._num(hp, "heating_capacity", 0, "Heat pump heating capacity")
                self.heat_pump_cooling_capacity = self._num(hp, "cooling_capacity", 0, "Heat pump cooling capacity")

    def _check_ranges(self):
        """Inputs that would give wrong results or a solver failure (MODEL_DET-12, DATA-16)."""
        errors = []
        if not 0 <= self.buyback <= 1:
            errors.append(f"Buy-back factor must be between 0 and 1 (got {self.buyback:g}).")
        if self.grid_limit < 0:
            errors.append(f"Grid power limit must be 0 or more (got {self.grid_limit:g}).")
        if self.battery_capacity is not None:
            if self.battery_capacity < 0 or self.battery_rated_power < 0:
                errors.append("Battery capacity and rated power must be 0 or more.")
            if not 0 < self.battery_efficiency <= 1:
                errors.append(f"Battery efficiency must be above 0 and at most 100 % "
                              f"(got {self.battery_efficiency * 100:g} %).")
        if self.buffer_capacity is not None:
            if self.buffer_capacity < 0 or self.buffer_rated_power < 0:
                errors.append("Buffer tank capacity and rated power must be 0 or more.")
            if not 0 <= self.buffer_loss_pct_day < 100:
                errors.append(f"Buffer tank heat loss must be between 0 and 100 %/day "
                              f"(got {self.buffer_loss_pct_day:g}).")
        if self.heat_pump_heating_capacity is not None:
            if self.heat_pump_heating_capacity < 0 or self.heat_pump_cooling_capacity < 0:
                errors.append("Heat pump capacities must be 0 or more.")
            if self.heat_pump_cop <= 0 or self.heat_pump_eer <= 0:
                errors.append("Heat pump COP and EER must be above 0.")
        for name, arr in (("Electricity demand", self.electricity_demand), ("Heating demand", self.heating_demand),
                          ("Cooling demand", self.cooling_demand), ("PV generation", self.pv_generation),
                          ("Wind generation", self.wind_generation),
                          ("Solar collector generation", self.solar_collector_generation)):
            if np.any(arr < -1e-9):
                errors.append(f"{name} has negative values.")
        if errors:
            raise ValueError("Please check the inputs:\n• " + "\n• ".join(errors))

    # ── the LP: built by model_builder (shared with the stochastic model; one scenario here) ──────────
    OBJECTIVE_TERMS = model_builder.OBJECTIVE_TERMS

    def scenario_data(self):
        """The hourly series of this run as the single scenario of the shared model."""
        return [model_builder.ScenarioData(
            electricity=self.electricity_demand, heating=self.heating_demand, cooling=self.cooling_demand,
            pv=self.pv_generation, wind=self.wind_generation, collector=self.solar_collector_generation,
            buy=self.buy_price, sell=self.sell_price, heat_price=self.thermal_price)], [1.0]

    def create_model_variables(self, model=None, preparator=None):
        """Decision variables over T × S with S = {0} (the arguments are kept for the old call signature)."""
        return model_builder.build_variables(preparator or self, 1)

    def add_constraints_and_objective(self, model):
        data, probs = self.scenario_data()
        model_builder.add_constraints(model, self, data)
        return model_builder.add_objective(model, self, data, probs)

    def extract_results(self, model):
        import pyomo.environ as pye
        results = {}

        def get_series(var):
            return model_builder.series(model, var, 0)

        def arr(name):
            arr = results.get(name)
            return arr if isinstance(arr, np.ndarray) else np.zeros(self.required_length)

        # Energy transfers

        if self.pv_generation is not None and np.sum(self.pv_generation) > 0:
            results["PV Generation"] = self.pv_generation

        results["PV → Load"] = get_series("pv_to_load")
        results["PV → Grid"] = get_series("pv_to_grid")
        results["PV → Battery"] = get_series("pv_to_batt")
        results["PV → Heat Pump (heating)"] = get_series("pv_to_hp_heat")
        results["PV → Heat Pump (cooling)"] = get_series("pv_to_hp_cool")


        if self.wind_generation is not None and np.sum(self.wind_generation) > 0:
            results["Wind Generation"] = self.wind_generation

        results["Wind → Load"] = get_series("wind_to_load")
        results["Wind → Grid"] = get_series("wind_to_grid")
        results["Wind → Battery"] = get_series("wind_to_batt")
        results["Wind → Heat Pump (heating)"] = get_series("wind_to_hp_heat")
        results["Wind → Heat Pump (cooling)"] = get_series("wind_to_hp_cool")


        results["Grid → Load"] = get_series("grid_to_load")
        results["Grid → Battery"] = get_series("grid_to_batt")
        results["Grid → Heat Pump (heating)"] = get_series("grid_to_hp_heat")
        results["Grid → Heat Pump (cooling)"] = get_series("grid_to_hp_cool")


        results["Battery → Load"] = get_series("batt_to_load")
        results["Battery → Grid"] = get_series("batt_to_grid")
        results["Battery → Heat Pump (heating)"] = get_series("batt_to_hp_heat")
        results["Battery → Heat Pump (cooling)"] = get_series("batt_to_hp_cool")
        results["Battery charge"] = get_series("charge")
        results["Battery discharge"] = get_series("discharge")
        results["Battery SOE"] = get_series("batt_soe")

        if self.buffer_capacity:
            results["Heat Pump → Heating Load + Buffer Tank"] = get_series("hp_heat_to_load")
        else:
            results["Heat Pump → Heating Load"] = get_series("hp_heat_to_load")
        results["Heat Pump → Cooling Load"] = get_series("hp_cool_to_load")
        results["Heat Pump → Buffer Tank"] = get_series("hp_to_buffer")


        results["Buffer Tank → Heating Load"] = get_series("buffer_to_load")
        results["Buffer Tank SOE"] = get_series("buffer_soe")


        if self.solar_collector_generation is not None and np.sum(self.solar_collector_generation) > 0:
            results["Solar Collector Generation"] = self.solar_collector_generation

        results["Solar Collector → Buffer Tank"] = get_series("solar_to_buffer")
        results["Unmet Solar Collector → Buffer Tank"] = get_series("solar_curtail")


        results["Unmet Electricity Demand"] = get_series("unmet_electricity_demand")
        results["Unmet Heating Demand"] = get_series("unmet_heating_demand")
        results["Unmet Cooling Demand"] = get_series("unmet_cooling_demand")
        results["PV Lost"] = get_series("pv_lost")
        results["Wind Lost"] = get_series("wind_lost")

        # Include input data
        if self.electricity_demand is not None and np.sum(self.electricity_demand) > 0:
            results["Electricity Demand"] = self.electricity_demand

        if self.heating_demand is not None and np.sum(self.heating_demand) > 0:
            results["Heating Demand"] = self.heating_demand

        if self.cooling_demand is not None and np.sum(self.cooling_demand) > 0:
            results["Cooling Demand"] = self.cooling_demand

        # Always store both price series: with a buy-back factor of 0 (no feed-in payment) "Sell Price" was
        # missing and the run failed with KeyError 'Sell Price' (MODEL_DET-10, RESULTS-08).
        results["Buy Price"] = self.buy_price
        results["Sell Price"] = self.sell_price

        # if self.thermal_price is not None and np.sum(self.thermal_price) > 0:
        results["Thermal Price"] = self.thermal_price


        # Revenue: exported electricity
        results["Revenue"] = (
            arr("PV → Grid") +
            arr("Wind → Grid") +
            arr("Battery → Grid")
        ) * results["Sell Price"]

        # Cost: imported electricity
        results["Cost"] = (
            arr("Grid → Load") +
            arr("Grid → Battery") +
            arr("Grid → Heat Pump (heating)") +
            arr("Grid → Heat Pump (cooling)")
        ) * results["Buy Price"]

        results["Savings"] = ((
            arr("PV → Load") +
            arr("PV → Heat Pump (heating)") +
            arr("PV → Heat Pump (cooling)") +
            arr("Battery → Load") +
            arr("Battery → Heat Pump (heating)") +
            arr("Battery → Heat Pump (cooling)") +
            arr("Wind → Load") +
            arr("Wind → Heat Pump (heating)") +
            arr("Wind → Heat Pump (cooling)")
            ) * results["Buy Price"])
        # Collector heat is not added here: its value is inside the full fuel saving (D1, RESULTS-09).

        results["Net profit"] = results["Revenue"] - results["Cost"]

        #FILTER OUT VARIABLES WITH ALL ZEROS
        results = {
            k: v for k, v in results.items()
            if not isinstance(v, np.ndarray) or np.any(v)
        }

        return results

class SolveError(Exception):
    """The solver gave no optimal solution."""


class Cancelled(Exception):
    """The user stopped the run."""


def _setup_solver():
    solver = pye.SolverFactory('cbc', executable=get_cbc_executable_path())
    solver.options.update({"seconds": 300, "ratio": 0.01})
    return solver


def build(preparator):
    return preparator.add_constraints_and_objective(preparator.create_model_variables(pye.ConcreteModel(), preparator))


def solve(preparator, should_stop=lambda: False, model=None):
    """Builds the model (unless a built one is given), runs CBC, checks the status and returns
    extract_results(model) (no Qt). The objective value is left in preparator.objective. Raises Cancelled or SolveError."""
    if should_stop():
        raise Cancelled("Optimization cancelled by user.")
    if model is None:
        model = build(preparator)
    result = _setup_solver().solve(model, tee=False)
    if should_stop():
        raise Cancelled("Optimization cancelled by user.")
    if result.solver.status != pye.SolverStatus.ok:
        raise SolveError("Optimization failed or was infeasible.")
    # status 'ok' alone also passed solves that stopped early (MODEL_DET-16)
    if result.solver.termination_condition != pye.TerminationCondition.optimal:
        raise SolveError("The solver stopped without an optimal solution "
                         f"(termination: {result.solver.termination_condition}).")
    preparator.objective = pye.value(model.obj)
    return preparator.extract_results(model)


class OptimizationRunner(QThread):
    finished = pyqtSignal(dict, dict, dict)
    failed = pyqtSignal(str)

    def __init__(self, preparator, metadata, selected_inputs):
        super().__init__()
        self.preparator = preparator
        self.input_metadata = metadata
        self.selected_inputs = selected_inputs
        self._stop_requested = False

    def request_stop(self):
        self._stop_requested = True

    def run(self):
        try:
            results = solve(self.preparator, lambda: self._stop_requested)
            self.finished.emit(results, self.input_metadata, self.selected_inputs)
        except Exception as e:
            self.failed.emit(str(e))

class OptimizationPopup(QDialog):
    """Progress window of a deterministic run: what is happening, the time so far, and Stop (UI Phase 4: the text
    used to be invisible because a busy progress bar does not draw its format text)."""

    def __init__(self, parent, preparator):
        super().__init__(parent)
        self.setWindowTitle("Optimization in Progress")
        self.setModal(True)
        self.setFixedSize(380, 150)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(8)

        self.status_label = QLabel("Solving the optimisation for 8,760 hours…")
        self.status_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)                    # busy: the solver gives no progress
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(10)
        layout.addWidget(self.progress_bar)

        self.time_label = QLabel("Elapsed 0:00 · usually 10–60 s")
        self.time_label.setStyleSheet("color: #52606D;")
        layout.addWidget(self.time_label)
        layout.addStretch()

        button_row = QHBoxLayout()
        button_row.addStretch()
        self.stop_button = QPushButton("Stop")
        self.stop_button.setFixedWidth(90)
        self.stop_button.clicked.connect(self.stop_optimization)
        button_row.addWidget(self.stop_button)
        layout.addLayout(button_row)

        self._seconds = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)

        self.runner_thread = OptimizationRunner(preparator, parent.input_metadata, parent.selected_inputs)
        self.runner_thread.finished.connect(self.on_finished)
        self.runner_thread.failed.connect(self.on_failed)
        self.runner_thread.start()

    def _tick(self):
        self._seconds += 1
        m, s = divmod(self._seconds, 60)
        self.time_label.setText(f"Elapsed {m}:{s:02d} · usually 10–60 s")

    def stop_optimization(self):
        self.runner_thread.request_stop()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.status_label.setText("Stopping the optimisation…")
        self.stop_button.setDisabled(True)

    def on_finished(self, results_dict, metadata, selected_inputs):
        self._timer.stop()
        self.accept()
        QMessageBox.information(self, "Optimization Completed", "Optimization finished successfully.")

        # All four result panels get the run, or none of them (a KPI error used to leave them out of step and,
        # escaping this slot, could close the app; RESULTS-14/15). The error is shown and logged.
        try:
            add_run(self.parent(), results_dict, metadata, selected_inputs)
        except Exception as e:
            show_error(self.parent(), "Results could not be shown", e, "computing the financial and emission results")
            return
        # input warnings of the reported result (fuel price 0 with heating demand, D12; unmet demand; ...)
        warnings = self.parent().runs[-1].warnings
        if warnings:
            QMessageBox.warning(self.parent(), "Optimization: please check", "\n\n".join(warnings))

    def on_failed(self, message):
        self._timer.stop()
        self.reject()
        QMessageBox.critical(self, "Optimization Failed", message)