import numpy as np

from PyQt5.QtCore import QThread, pyqtSignal, Qt, QTimer
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QProgressBar, QPushButton,
    QMessageBox, QLabel, QFrame, QSizePolicy, QSpacerItem, QWidget
)
import pyomo.environ as pye
from greenadvise.optimization.cbc_path import get_cbc_executable_path
import traceback
from greenadvise.errors import show_error
from greenadvise.core.numparse import parse_number
from greenadvise.ui.results_workspace import add_run
from greenadvise.core import kpi as kpi
from greenadvise.optimization import deterministic as OptDet
from greenadvise.core import model_builder as model_builder


class OptimizationInputPreparator(OptDet.OptimizationInputPreparator):
    """Scenario version of the deterministic model: the same inputs, checks and LP (model_builder.py), one copy of
    the LP per scenario, weighted by the scenario probabilities (decision D10: stochastic method unchanged; agreed
    objective and reported B in every scenario)."""

    def _unpack_inputs(self):
        super()._unpack_inputs()
        buyback_str = (self.inputs.get("Price Data Inputs") or {}).get("buyback")
        self.buyback_factor = self.buyback if buyback_str not in (None, "") else None

    def get_scenarios(self):
        stoch = self.inputs.get("stochastic", {})
        if not stoch:
            # nema stohastike -> 1 scenarij iz determinističkih inputa
            scenario = {}
            for k in ["Price Data", "PV Generation", "Wind Generation",
                      "Solar Collector Generation", "Electricity Demand",
                      "Sell Price", "Thermal Price"]:
                if k in self.inputs:
                    scenario[k] = self.inputs[k]
            if "Thermal Demand" in self.inputs:
                td = self.inputs["Thermal Demand"]
                scenario["Thermal Demand"] = {
                    "heating": td.get("heating"),
                    "cooling": td.get("cooling"),
                }
            return [scenario], [1.0]

        # Odredi broj scenarija iz prve liste koju nađemo (ili iz pod-liste u dictu)
        n_scenarios = None
        for key, val in stoch.items():
            if isinstance(val, list):
                n_scenarios = len(val)
                break
            elif isinstance(val, dict):
                for subk, subv in val.items():
                    if isinstance(subv, list):
                        n_scenarios = len(subv)
                        break
            if n_scenarios is not None:
                break
        if n_scenarios is None:
            raise ValueError("Invalid 'stochastic' structure: no list-of-scenarios found.")

        scenarios = []
        for s in range(n_scenarios):
            sc = {}
            for key, val in stoch.items():
                if isinstance(val, list):
                    sc[key] = val[s]
                elif isinstance(val, dict):
                    sub = {}
                    for subk, subv in val.items():
                        if isinstance(subv, list):
                            sub[subk] = subv[s]
                        else:
                            sub[subk] = subv
                    sc[key] = sub
                else:
                    sc[key] = val

            # deterministički fallback za ključeve koji nisu u 'stochastic'
            for k in ["Price Data", "PV Generation", "Wind Generation",
                      "Solar Collector Generation", "Electricity Demand",
                      "Sell Price", "Thermal Price"]:
                if k not in sc and k in self.inputs:
                    sc[k] = self.inputs[k]
            if "Thermal Demand" not in sc and "Thermal Demand" in self.inputs:
                td = self.inputs["Thermal Demand"]
                sc["Thermal Demand"] = {
                    "heating": td.get("heating"),
                    "cooling": td.get("cooling"),
                }

            scenarios.append(sc)

        # Use Heitsch-Römisch probabilities from scenario generator when available,
        # otherwise fall back to equal weights.
        hr_probs = self.inputs.get("stochastic_probabilities")
        if hr_probs and len(hr_probs) == n_scenarios:
            probs = list(hr_probs)
        else:
            probs = [1.0 / n_scenarios] * n_scenarios
        return scenarios, probs

    def scenario_data(self):
        """Hourly series of every scenario for the shared model (missing series: the deterministic input)."""
        scenarios, probs = self.get_scenarios()

        def arr(v, default):
            return default if v is None else self._to_float_array(v)

        data = []
        for sc in scenarios:
            buy, sell = self._scenario_prices(sc)
            td = sc.get("Thermal Demand") or {}
            data.append(model_builder.ScenarioData(
                electricity=arr(sc.get("Electricity Demand"), self.electricity_demand),
                heating=arr(td.get("heating"), self.heating_demand),
                cooling=arr(td.get("cooling"), self.cooling_demand),
                pv=arr(sc.get("PV Generation"), self.pv_generation),
                wind=arr(sc.get("Wind Generation"), self.wind_generation),
                collector=arr(sc.get("Solar Collector Generation"), self.solar_collector_generation),
                buy=buy, sell=sell, heat_price=self.thermal_price))
        return data, probs

    def create_model_variables(self, model=None, preparator=None):
        """Decision variables over T × S, one scenario per element of S."""
        scenarios, _ = self.get_scenarios()
        return model_builder.build_variables(preparator or self, len(scenarios))

    def _scenario_prices(self, sc):
        buy = np.asarray(sc.get("Price Data", self.buy_price), dtype=float)
        if "Sell Price" in sc:
            sell = np.asarray(sc["Sell Price"], dtype=float)
        else:
            sell = buy * self.buyback
        return buy, sell

    def _compute_stoch_stats(self, model):
        """Reported benefit B (kpi.financials, decision 2026-10-28) of every scenario's own dispatch.

        Each scenario has its own dispatch (no non-anticipativity constraints, D10: method unchanged), so the
        expected value is the probability-weighted B of the scenarios.
        """
        scenarios, probs = self.get_scenarios()
        per_profits = [kpi.financials(self.scenario_results(model, s), {}, self.inputs)["_benefit"]
                       for s in range(len(scenarios))]
        ss = sum(probs[s] * per_profits[s] for s in range(len(scenarios)))
        return {
            "stoch_profit_expected": ss,
            "stoch_profit_min":      min(per_profits),
            "stoch_profit_max":      max(per_profits),
            "stoch_profit_p10":      float(np.percentile(per_profits, 10)),
            "stoch_profit_p90":      float(np.percentile(per_profits, 90)),
            "stoch_n_scenarios":     len(scenarios),
            "stoch_per_profits":     per_profits,
            "stoch_probs":           probs,
        }

    # result key -> model variable (the same names as in the deterministic extract_results)
    RESULT_VARS = {
        "PV → Load": "pv_to_load", "PV → Grid": "pv_to_grid", "PV → Battery": "pv_to_batt",
        "PV → Heat Pump (heating)": "pv_to_hp_heat", "PV → Heat Pump (cooling)": "pv_to_hp_cool",
        "Wind → Load": "wind_to_load", "Wind → Grid": "wind_to_grid", "Wind → Battery": "wind_to_batt",
        "Wind → Heat Pump (heating)": "wind_to_hp_heat", "Wind → Heat Pump (cooling)": "wind_to_hp_cool",
        "Grid → Load": "grid_to_load", "Grid → Battery": "grid_to_batt",
        "Grid → Heat Pump (heating)": "grid_to_hp_heat", "Grid → Heat Pump (cooling)": "grid_to_hp_cool",
        "Battery → Load": "batt_to_load", "Battery → Grid": "batt_to_grid",
        "Battery → Heat Pump (heating)": "batt_to_hp_heat", "Battery → Heat Pump (cooling)": "batt_to_hp_cool",
        "Solar Collector → Buffer Tank": "solar_to_buffer", "Unmet Solar Collector → Buffer Tank": "solar_curtail",
        "Unmet Electricity Demand": "unmet_electricity_demand", "Unmet Heating Demand": "unmet_heating_demand",
        "Unmet Cooling Demand": "unmet_cooling_demand", "PV Lost": "pv_lost", "Wind Lost": "wind_lost",
        # heat delivered by the new system, split by source (kpi.heat_delivered)
        "Heat Pump → Heating Load + Buffer Tank": "hp_heat_to_load", "Heat Pump → Buffer Tank": "hp_to_buffer",
        "Buffer Tank → Heating Load": "buffer_to_load",
    }

    def scenario_results(self, model, s):
        """Flows, demands and prices of scenario s in the result-dict format that kpi.py reads."""
        scenarios, _ = self.get_scenarios()
        sc = scenarios[s]
        n = self.required_length
        out = {}
        for key, var in self.RESULT_VARS.items():
            if hasattr(model, var):
                v = getattr(model, var)
                out[key] = np.array([pye.value(v[t, s]) or 0.0 for t in range(1, n + 1)], dtype=float)
        buy, sell = self._scenario_prices(sc)
        out["Buy Price"], out["Sell Price"] = buy, sell
        for key in ("PV Generation", "Wind Generation", "Electricity Demand"):
            if key in sc:
                out[key] = np.asarray(sc[key], dtype=float)
        td = sc.get("Thermal Demand") or {}
        if td.get("heating") is not None:
            out["Heating Demand"] = np.asarray(td["heating"], dtype=float)
        if td.get("cooling") is not None:
            out["Cooling Demand"] = np.asarray(td["cooling"], dtype=float)
        return out

    def extract_results(self, model):
        import pyomo.environ as pye
        results = {}

        T_range = range(1, 8761)
        scenarios, probs = self.get_scenarios()
        S_range = range(len(scenarios))
    
        # helperi za scenarijski prosjek
        def _scen_avg_simple(key):
            try:
                arrays = []
                for s, sc in enumerate(scenarios):
                    if key not in sc:
                        return None
                    arr = np.array(sc[key], dtype=float)
                    if arr.shape[0] != self.required_length:
                        return None
                    arrays.append(arr * probs[s])
                return sum(arrays)
            except Exception:
                return None
    
        def _scen_avg_thermal(subkey):
            try:
                arrays = []
                found_any = False
                for s, sc in enumerate(scenarios):
                    td = sc.get("Thermal Demand")
                    if not isinstance(td, dict) or subkey not in td:
                        # dopuštamo scenarije bez tog subkeya, ali tada nema doprinosa
                        continue
                    arr = np.array(td[subkey], dtype=float)
                    if arr.shape[0] != self.required_length:
                        return None
                    arrays.append(arr * probs[s])
                    found_any = True
                return sum(arrays) if found_any else None
            except Exception:
                return None
    
        def _scen_avg_electricity():
            out = _scen_avg_simple("Electricity Demand")
            if out is not None:
                return out

    
        # Pyomo varijable -> očekivanja
        def get_series(var):
            if not hasattr(model, var):
                return None
            var_obj = getattr(model, var)
            try:
                return np.array([
                    sum(pye.value(var_obj[t, s]) * probs[s] for s in S_range)
                    for t in T_range
                ])
            except:
                return None
    
        def arr(name):
            a = results.get(name)
            return a if isinstance(a, np.ndarray) else np.zeros(self.required_length)
    
        # Ulazne serije (scenarijski prosjek)
        pv_gen = _scen_avg_simple("PV Generation")
        wind_gen = _scen_avg_simple("Wind Generation")
        sc_gen = _scen_avg_simple("Solar Collector Generation")
    
        if pv_gen is None and np.any(self.pv_generation): pv_gen = self.pv_generation
        if wind_gen is None and np.any(self.wind_generation): wind_gen = self.wind_generation
        if sc_gen is None and np.any(self.solar_collector_generation): sc_gen = self.solar_collector_generation
    
        if pv_gen is not None and np.any(pv_gen): results["PV Generation"] = pv_gen
        if wind_gen is not None and np.any(wind_gen): results["Wind Generation"] = wind_gen
        if sc_gen is not None and np.any(sc_gen): results["Solar Collector Generation"] = sc_gen
    
        elec_dem = _scen_avg_electricity()
        heat_dem = _scen_avg_thermal("heating")
        cool_dem = _scen_avg_thermal("cooling")

        if elec_dem is None and np.any(self.electricity_demand): elec_dem = self.electricity_demand
        if heat_dem is None and np.any(self.heating_demand): heat_dem = self.heating_demand
        if cool_dem is None and np.any(self.cooling_demand): cool_dem = self.cooling_demand

        if elec_dem is not None and np.any(elec_dem): results["Electricity Demand"] = elec_dem
        if heat_dem is not None and np.any(heat_dem): results["Heating Demand"] = heat_dem
        if cool_dem is not None and np.any(cool_dem): results["Cooling Demand"] = cool_dem

        # Cijene: Buy kao E[Price Data]; Sell preferira E[Sell Price], inače buyback * E[Buy]; Thermal E[Thermal Price]
        results["Buy Price"] = np.array([
            sum(scenarios[s]["Price Data"][t] * probs[s] for s in S_range)
            for t in range(self.required_length)
        ])
    
        sell_avg = _scen_avg_simple("Sell Price")
        if sell_avg is not None:
            results["Sell Price"] = sell_avg
        elif self.buyback_factor is not None:
            results["Sell Price"] = results["Buy Price"] * self.buyback_factor
        else:
            results["Sell Price"] = self.sell_price
    
        thermal_avg = _scen_avg_simple("Thermal Price")
        results["Thermal Price"] = thermal_avg if thermal_avg is not None else self.thermal_price
    
        # Transferi (očekivanja varijabli)
        results["PV → Load"] = get_series("pv_to_load")
        results["PV → Grid"] = get_series("pv_to_grid")
        results["PV → Battery"] = get_series("pv_to_batt")
        results["PV → Heat Pump (heating)"] = get_series("pv_to_hp_heat")
        results["PV → Heat Pump (cooling)"] = get_series("pv_to_hp_cool")
    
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
    
        results["Solar Collector → Buffer Tank"] = get_series("solar_to_buffer")
        results["Unmet Solar Collector → Buffer Tank"] = get_series("solar_curtail")
    
        results["Unmet Electricity Demand"] = get_series("unmet_electricity_demand")
        results["Unmet Heating Demand"] = get_series("unmet_heating_demand")
        results["Unmet Cooling Demand"] = get_series("unmet_cooling_demand")
        results["PV Lost"] = get_series("pv_lost")
        results["Wind Lost"] = get_series("wind_lost")
    
        # Financije
        results["Revenue"] = (
            arr("PV → Grid") +
            arr("Wind → Grid") +
            arr("Battery → Grid")
        ) * results["Sell Price"]
    
        results["Cost"] = (
            arr("Grid → Load") +
            arr("Grid → Battery") +
            arr("Grid → Heat Pump (heating)") +
            arr("Grid → Heat Pump (cooling)")
        ) * results["Buy Price"]
    
        results["Savings"] = (
            (
                arr("PV → Load") +
                arr("PV → Heat Pump (heating)") +
                arr("PV → Heat Pump (cooling)") +
                arr("Battery → Load") +
                arr("Battery → Heat Pump (heating)") +
                arr("Battery → Heat Pump (cooling)") +
                arr("Wind → Load") +
                arr("Wind → Heat Pump (heating)") +
                arr("Wind → Heat Pump (cooling)")
            ) * results["Buy Price"]
        )   # collector heat is not added: its value is inside the full fuel saving (D1)
    
        results["Net profit"] = results["Revenue"] - results["Cost"]
    
        # makni prazne nizove
        results = {k: v for k, v in results.items() if not isinstance(v, np.ndarray) or np.any(v)}
        return results


class OptimizationRunner(QThread):
    finished = pyqtSignal(dict, dict, dict)
    failed = pyqtSignal(str)
    progress = pyqtSignal(int, str)

    def __init__(self, preparator, metadata, selected_inputs):
        super().__init__()
        self.preparator = preparator
        self.input_metadata = metadata
        self.selected_inputs = selected_inputs
        self._stop_requested = False

    def request_stop(self):
        self._stop_requested = True

    def _setup_solver(self):
        cbc_path = get_cbc_executable_path()
        solver = pye.SolverFactory('cbc', executable=cbc_path)
        # scaling=3: full geometric scaling improves numerical stability for large LPs.
        # primalSimplex: forces primal simplex which maintains primal feasibility at every
        #   iteration -- if the solver is aborted (seconds or maxIt), the returned solution
        #   is always primal feasible (constraints satisfied), preventing energy-balance errors.
        # maxIt caps LP simplex iterations so the solver never runs indefinitely.
        solver.options.update({"seconds": 1800, "ratio": 0.01,
                               "scaling": 3, "maxIt": 10000000,
                               "primalSimplex": ""})
        return solver
    
    def run(self):
        try:
            if self._stop_requested:
                self.failed.emit("Optimization cancelled by user.")
                return

            self.progress.emit(5, "Building model variables…")
            model = pye.ConcreteModel()
            model = self.preparator.create_model_variables(model, self.preparator)

            self.progress.emit(20, "Adding constraints & objective function…")
            model = self.preparator.add_constraints_and_objective(model)

            scenarios, _ = self.preparator.get_scenarios()
            n_sc = len(scenarios)
            self.progress.emit(28, f"Solving LP ({n_sc} scenario{'s' if n_sc != 1 else ''})…")
            result = self._setup_solver().solve(model, tee=False)

            if self._stop_requested:
                self.failed.emit("Optimization cancelled by user.")
                return

            ok_statuses = {pye.SolverStatus.ok, pye.SolverStatus.aborted}
            if result.solver.status not in ok_statuses:
                self.failed.emit("Optimization failed or was infeasible.")
                return

            self.progress.emit(82, "Extracting results…")
            results = self.preparator.extract_results(model)

            # An aborted solve (time or iteration limit) is still accepted, but no longer silently (STO-17)
            term = result.solver.termination_condition
            if result.solver.status == pye.SolverStatus.aborted or term != pye.TerminationCondition.optimal:
                results["_solver_warning"] = (
                    f"The solver stopped before it proved the optimum (status: {result.solver.status}, "
                    f"termination: {term}). The results may not be optimal.")

            # Guard: detect zero-solution (solver aborted without feasible solution)
            energy_keys = ["PV → Load", "Wind → Load", "Grid → Load", "Battery → Load"]
            has_energy = any(
                isinstance(results.get(k), np.ndarray) and np.any(results[k])
                for k in energy_keys
            )
            if not has_energy:
                self.failed.emit(
                    "Stochastic optimization returned a zero-valued solution.\n\n"
                    "The solver could not produce a valid dispatch within the time limit.\n"
                    "Please try running the stochastic optimization again."
                )
                return

            # Per-scenario stats: read profits directly from LP per-scenario variables
            self.progress.emit(92, "Computing per-scenario statistics…")
            try:
                stoch_stats = self.preparator._compute_stoch_stats(model)
                results.update(stoch_stats)

                self.progress.emit(97, "Computing Value of Stochastic Solution (VSS)…")
                vss_stats = self._compute_vss(stoch_stats)
                results.update(vss_stats)
            except Exception as e:
                results["_stoch_stats_warning"] = str(e)

            self.progress.emit(100, "Complete!")
            self.finished.emit(results, self.input_metadata, self.selected_inputs)

        except Exception as e:
            tb = traceback.format_exc()
            self.failed.emit(f"{str(e)}\n\nTraceback:\n{tb}")

    def _compute_vss(self, stoch_stats):
        """Compute True VSS = SS - EEV.

        EV policy: deterministic LP solved on the probability-weighted mean scenario.
        EEV: forward-simulate that battery/HP policy on each stochastic scenario.
        """
        try:
            from greenadvise.optimization import deterministic as OptDet

            scenarios, probs = self.preparator.get_scenarios()
            n_sc = len(scenarios)
            if n_sc <= 1:
                return {}

            # --- Build mean scenario inputs ---
            mean_inputs = {k: v for k, v in self.selected_inputs.items()
                           if k not in ("stochastic", "stochastic_probabilities")}

            for key in ("PV Generation", "Wind Generation", "Electricity Demand",
                        "Solar Collector Generation", "Price Data"):
                arrays = [np.array(sc[key], dtype=float)
                          for sc in scenarios if key in sc]
                if arrays:
                    mean_inputs[key] = sum(probs[s] * np.array(sc[key], dtype=float)
                                           for s, sc in enumerate(scenarios) if key in sc)

            if any("Thermal Demand" in sc for sc in scenarios):
                mean_heat = sum(probs[s] * np.array(sc["Thermal Demand"]["heating"], dtype=float)
                                for s, sc in enumerate(scenarios) if "Thermal Demand" in sc)
                mean_cool = sum(probs[s] * np.array(sc["Thermal Demand"]["cooling"], dtype=float)
                                for s, sc in enumerate(scenarios) if "Thermal Demand" in sc)
                mean_inputs["Thermal Demand"] = {"heating": mean_heat, "cooling": mean_cool}

            # --- Solve mean-scenario deterministic LP (EV solution) ---
            ev_prep = OptDet.OptimizationInputPreparator(mean_inputs)
            ev_model = pye.ConcreteModel()
            ev_model = ev_prep.create_model_variables(ev_model, ev_prep)
            ev_model = ev_prep.add_constraints_and_objective(ev_model)
            ev_result = self._setup_solver().solve(ev_model, tee=False)

            if ev_result.solver.status != pye.SolverStatus.ok:
                return {}

            ev_profit_on_mean = kpi.financials(ev_prep.extract_results(ev_model), {}, mean_inputs)["_benefit"]

            # --- Forward-simulate EV policy on each stochastic scenario ---
            def ev_series(name):
                v = model_builder.series(ev_model, name, 0)
                return np.zeros(8760) if v is None else np.nan_to_num(v)

            ev_charge, ev_discharge = ev_series("charge"), ev_series("discharge")
            ev_hp_heat_elec = ev_series("electricity_to_hp_heat")
            ev_hp_cool_elec = ev_series("electricity_to_hp_cool")

            bat_cap = self.preparator.battery_capacity or 0.0
            bat_eff = self.preparator.battery_efficiency or 1.0

            # B = bill without − bill with (decision 2026-12-04) = fuel saving + Σ p·electricity demand
            #     − Σ p·grid imports + Σ b·p·exports. Fuel saving of the EV policy (heat it delivers on the mean year).
            fuel_save = kpi.financials(ev_prep.extract_results(ev_model), {}, mean_inputs)["_fuel_save"]
            eev_profits = []
            for s_idx, sc in enumerate(scenarios):
                buy_p = np.array(sc.get("Price Data", np.zeros(8760)), dtype=float)
                buy_p, sell_p = self.preparator._scenario_prices(sc)

                pv_arr   = np.array(sc.get("PV Generation",   np.zeros(8760)), dtype=float)
                wind_arr = np.array(sc.get("Wind Generation", np.zeros(8760)), dtype=float)
                elec_dem = np.array(sc.get("Electricity Demand", np.zeros(8760)), dtype=float)
                hp_elec  = ev_hp_heat_elec + ev_hp_cool_elec
                total_dem = elec_dem + hp_elec

                bat_soe = self.preparator.soe_start * bat_cap      # D6
                profit = fuel_save                                  # same B scale as SS
                for t in range(8760):
                    # Clip EV battery schedule to current feasibility
                    max_chg_soc = (bat_cap - bat_soe) / bat_eff if bat_eff > 0 else 0.0
                    actual_charge = max(0.0, min(ev_charge[t], max_chg_soc))
                    actual_discharge = max(0.0, min(ev_discharge[t], bat_soe))
                    bat_soe += actual_charge * bat_eff - actual_discharge
                    bat_soe = max(0.0, min(bat_cap, bat_soe))

                    net = pv_arr[t] + wind_arr[t] + actual_discharge - actual_charge
                    demand_t = total_dem[t]
                    profit += elec_dem[t] * buy_p[t]                # bill without: all electricity demand
                    if net >= demand_t:
                        profit += (net - demand_t) * sell_p[t]      # bill with: export credit
                    else:
                        profit -= (demand_t - max(0.0, net)) * buy_p[t]   # bill with: grid import

                eev_profits.append(profit)

            eev = sum(probs[s] * eev_profits[s] for s in range(n_sc))
            ss  = stoch_stats["stoch_profit_expected"]
            true_vss = ss - eev

            return {
                "stoch_ev_profit_mean": ev_profit_on_mean,
                "stoch_eev":            eev,
                "stoch_true_vss":       true_vss,
            }

        except Exception:
            return {}

class OptimizationPopup(QDialog):
    # Solve stage boundaries (progress %)
    _SOLVE_START = 28
    _SOLVE_END   = 82

    def __init__(self, parent, preparator):
        super().__init__(parent)
        self.setWindowTitle("Optimization in Progress")
        self.setModal(True)
        self.setFixedSize(460, 190)
        self.setStyleSheet("background-color: white;")

        self._current_pct   = 0
        self._solving       = False
        self._solve_elapsed = 0.0   # seconds spent in the solve stage
        self._elapsed_secs  = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(0)

        # ── title bar strip ──────────────────────────────────────────────────
        title_bar = QWidget()
        title_bar.setFixedHeight(28)
        title_bar.setStyleSheet("background-color: #1b3a2d; border-radius: 3px;")
        tb_layout = QHBoxLayout(title_bar)
        tb_layout.setContentsMargins(10, 0, 10, 0)
        title_lbl = QLabel("STOCHASTIC OPTIMIZATION")
        title_lbl.setStyleSheet(
            "color: white; font-size: 9px; font-weight: bold;"
            " letter-spacing: 1.5px; background: transparent;"
        )
        tb_layout.addWidget(title_lbl)
        root.addWidget(title_bar)
        root.addSpacing(14)

        # ── stage label ──────────────────────────────────────────────────────
        self.stage_label = QLabel("Initialising…")
        self.stage_label.setStyleSheet(
            "color: #1a1a2e; font-size: 12px; font-weight: bold;"
        )
        root.addWidget(self.stage_label)
        root.addSpacing(8)

        # ── progress bar ─────────────────────────────────────────────────────
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                border: 1px solid #c8c8c8;
                border-radius: 4px;
                background-color: #f0f0f0;
                text-align: center;
                font-size: 11px;
                color: #333;
            }
            QProgressBar::chunk {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #2e7d32, stop:1 #43a047
                );
                border-radius: 3px;
            }
        """)
        root.addWidget(self.progress_bar)
        root.addSpacing(10)

        # ── bottom row: elapsed | estimated | stop ───────────────────────────
        bottom = QHBoxLayout()
        bottom.setSpacing(0)

        self.elapsed_label = QLabel("Elapsed:  0:00")
        self.elapsed_label.setStyleSheet("color: #555; font-size: 11px;")
        bottom.addWidget(self.elapsed_label)

        self.eta_label = QLabel("")
        self.eta_label.setStyleSheet("color: #777; font-size: 11px; margin-left: 14px;")
        bottom.addWidget(self.eta_label)

        bottom.addStretch()

        self.stop_button = QPushButton("Stop")
        self.stop_button.setFixedWidth(72)
        self.stop_button.clicked.connect(self.stop_optimization)
        bottom.addWidget(self.stop_button)

        root.addLayout(bottom)

        # ── timers ───────────────────────────────────────────────────────────
        # 1-second wall-clock for elapsed display
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)
        self._elapsed_timer.start(1000)

        # 200 ms smooth-fill during the LP solve stage
        self._solve_timer = QTimer(self)
        self._solve_timer.timeout.connect(self._tick_solve)

        # ── optimization thread ───────────────────────────────────────────────
        self.runner_thread = OptimizationRunner(
            preparator, parent.input_metadata, parent.selected_inputs
        )
        self.runner_thread.progress.connect(self._on_progress)
        self.runner_thread.finished.connect(self.on_finished)
        self.runner_thread.failed.connect(self.on_failed)
        self.runner_thread.start()

    # ── timer callbacks ───────────────────────────────────────────────────────

    def _tick_elapsed(self):
        self._elapsed_secs += 1
        m, s = divmod(self._elapsed_secs, 60)
        self.elapsed_label.setText(f"Elapsed:  {m}:{s:02d}")

    def _tick_solve(self):
        """Smoothly advance the bar during the black-box LP solve."""
        self._solve_elapsed += 0.2
        # Asymptotic curve: reaches ~63 % of range after 60 s, ~86 % after 120 s
        span = self._SOLVE_END - self._SOLVE_START - 2
        frac = 1.0 - 2.71828 ** (-self._solve_elapsed / 80.0)
        target = int(self._SOLVE_START + frac * span)
        if target > self._current_pct:
            self._current_pct = target
            self.progress_bar.setValue(target)
            # Show ETA once we have enough data (≥ 10 s into solving)
            if self._solve_elapsed >= 10:
                pct_done = (target - self._SOLVE_START) / max(span, 1)
                if pct_done > 0.01:
                    total_est = self._solve_elapsed / pct_done
                    remaining = max(0, total_est - self._solve_elapsed)
                    rm, rs = divmod(int(remaining), 60)
                    self.eta_label.setText(f"·  Est. remaining:  {rm}:{rs:02d}")

    # ── progress signal handler ───────────────────────────────────────────────

    def _on_progress(self, pct, msg):
        self._current_pct = pct
        self.progress_bar.setValue(pct)
        self.stage_label.setText(msg)

        if pct == self._SOLVE_START:
            # Entering LP solve — start smooth fill
            self._solving = True
            self._solve_elapsed = 0.0
            self._solve_timer.start(200)

        elif self._solving and pct > self._SOLVE_START:
            # Leaving LP solve — snap bar and stop smooth fill
            self._solve_timer.stop()
            self._solving = False
            self.eta_label.setText("")

    # ── button ────────────────────────────────────────────────────────────────

    def stop_optimization(self):
        self.runner_thread.request_stop()
        self.stage_label.setText("Stopping — waiting for solver to finish…")
        self.stop_button.setDisabled(True)

    # ── completion handlers ───────────────────────────────────────────────────

    def on_finished(self, results_dict, metadata, selected_inputs):
        self._elapsed_timer.stop()
        self._solve_timer.stop()
        self.accept()
        QMessageBox.information(self, "Optimization Completed", "Optimization finished successfully.")

        # All four result panels get the run, or none of them (a KPI error used to leave them out of step and,
        # escaping this slot, could close the app; RESULTS-14/15). The error is shown and logged.
        try:
            add_run(self.parent(), results_dict, metadata, selected_inputs)
        except Exception as e:
            show_error(self.parent(), "Results could not be shown", e, "computing the financial and emission results")
            return
        # warnings that used to be stored but never shown (STO-17)
        notes = [str(results_dict[k]) for k in ("_solver_warning", "_stoch_stats_warning") if results_dict.get(k)]
        notes += self.parent().runs[-1].warnings
        if notes:
            QMessageBox.warning(self.parent(), "Stochastic optimization: warning", "\n\n".join(notes))

    def on_failed(self, message):
        self._elapsed_timer.stop()
        self._solve_timer.stop()
        self.reject()
        QMessageBox.critical(self, "Optimization Failed", message)