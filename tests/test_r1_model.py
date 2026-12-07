"""R1 checks: the agreed objective and reported benefit B (decisions 2026-10-28, 2026-11-03; B = bill check since
2026-12-04, see test_r1b_benefit.py), and the model fixes.

Each test names the decision (D…) or finding (MODEL_DET-…, RESULTS-…, DATA-…) it checks.
Run:
    python -m unittest discover -s tests -v
"""
import unittest

import numpy as np

import harness
from greenadvise.core import kpi as kpi
import pyomo.environ as pye
from greenadvise.optimization import deterministic as OD
from greenadvise.optimization import stochastic as OS

_cache = {}


def run(name):
    """(selected_inputs, metadata, results, financial, emissions, objective) of a harness case, solved once."""
    if name not in _cache:
        sel, meta = harness.CASES[name]()
        r = harness.solve_det(sel)
        _cache[name] = (sel, meta, r, kpi.financials(r, meta, sel), kpi.emissions(r, meta, sel),
                        harness.solve_det.last_objective)
    return _cache[name]


def total(r, key):
    v = r.get(key)
    return float(np.sum(v)) if v is not None else 0.0


class AgreedObjectiveAndB(unittest.TestCase):
    def test_t0_b_equals_bill_and_objective(self):
        """T0: B = bill check = 588.22 € (decision 2026-12-04); no heat pump, so also = objective. ROI 17.78 %."""
        _, _, _, fin, _, obj = run("T0_reference")
        self.assertAlmostEqual(fin["Annual benefit [€]"], 588.22, places=2)
        self.assertAlmostEqual(fin["ROI (20 years) [%]"], 17.78, places=2)
        self.assertAlmostEqual(fin["Bill check: bill without − bill with investment [€]"], 588.22, places=2)
        self.assertAlmostEqual(obj, 588.22, places=2)

    def test_b_is_the_sum_of_its_lines(self):
        for name in ("T0_reference", "T6_cop3", "T7_deterministic", "R1_collector"):
            fin = run(name)[3]
            self.assertAlmostEqual(sum(fin["_lines"].values()), fin["_benefit"], places=6, msg=name)

    def test_flat_price_no_grid_to_battery(self):
        """MODEL_DET-01 / N1: at a flat price the battery is never charged from the grid."""
        r = run("T1a_single")[2]
        self.assertLess(total(r, "Grid → Battery"), 0.5)

    def test_grid_to_load_not_in_objective(self):
        names = [n for n, _, _ in OD.OptimizationInputPreparator.OBJECTIVE_TERMS]
        self.assertNotIn("grid_to_load", names)

    def test_one_buyback_factor_for_every_export(self):
        exports = {n: pk for n, pk, _ in OD.OptimizationInputPreparator.OBJECTIVE_TERMS if n.endswith("_to_grid")}
        self.assertEqual(set(exports.values()), {"s"})

    def test_t6_without_battery_fuel_saving_counted_once(self):
        """RESULTS-01: G→HP heating subtracted once (V1.1 twice); B = bill check 455.52 € (decision 2026-12-04)."""
        fin = run("R1_t6_nobatt")[3]
        self.assertAlmostEqual(fin["Annual benefit [€]"], 455.52, places=2)
        self.assertAlmostEqual(fin["Fuel saving: heat from the heat pump [€]"], 3750 * 0.05 / 0.9, places=2)


class ModelFixes(unittest.TestCase):
    def test_no_phantom_cooling(self):
        """MODEL_DET-02: zero cooling demand → the heat pump produces no cooling (V1.1: 17,193 kWh)."""
        r = run("R1_heat_only")[2]
        self.assertLess(total(r, "Heat Pump → Cooling Load"), 0.5)

    def test_buffer_loses_one_percent_per_day(self):
        """N5: heat-pump heat = demand + buffer losses (V1.1 with 98 %/h: 7,279 kWh for 5,500 kWh)."""
        r = run("T7_deterministic")[2]
        hp = total(r, "Heat Pump → Heating Load + Buffer Tank")
        self.assertGreaterEqual(hp, 5500 - 0.5)
        self.assertLess(hp, 5500 + 15 * 0.01 * 365)          # at most a full 15 kWh tank losing 1 %/day all year

    def test_buffer_retention_from_loss_per_day(self):
        sel, _ = harness.CASES["T7_deterministic"]()
        prep = OD.OptimizationInputPreparator(sel)
        self.assertAlmostEqual(prep.buffer_retention, 1 - 0.01 / 24)
        sel["Buffer Tank Inputs"] = {"capacity": "15", "rated power": "9", "retention factor": "98"}   # old workspace
        self.assertAlmostEqual(OD.OptimizationInputPreparator(sel).buffer_retention, 1 - 0.01 / 24)

    def test_storage_starts_half_full(self):
        """D6: SOE at the start = 50 % of the capacity (battery and buffer)."""
        sel, _ = harness.CASES["T8_pv11_w0.5_hp3_b11_buf5"]()
        prep = OD.OptimizationInputPreparator(sel)
        m = prep.create_model_variables(pye.ConcreteModel(), prep)
        self.assertTrue(m.batt_soe[0, 0].fixed and m.buffer_soe[0, 0].fixed)
        self.assertAlmostEqual(pye.value(m.batt_soe[0, 0]), 0.5 * 11)
        self.assertAlmostEqual(pye.value(m.buffer_soe[0, 0]), 0.5 * 5)

    def test_collector_in_objective_and_in_the_fuel_saving(self):
        """D1 + decision 2026-12-04: collector heat at f/η in the objective; the fuel saving is split into heat from
        the heat pump and heat from the collector, and adds up to the old fuel bill when all heat is covered."""
        sel, meta, r, fin, _, _ = run("R1_collector")
        t7 = run("T7_deterministic")[3]
        self.assertAlmostEqual(fin["Fuel saving: heat from the heat pump [€]"]
                               + fin["Fuel saving: heat from the solar collector [€]"],
                               t7["Fuel saving: heat from the heat pump [€]"], places=1)
        self.assertGreater(fin["Fuel saving: heat from the solar collector [€]"], 100)
        self.assertIn("Info: of which from the solar collector [kWh]", fin)
        self.assertGreater(total(r, "Solar Collector → Buffer Tank"), 1000)
        terms = {n: pk for n, pk, _ in OD.OptimizationInputPreparator.OBJECTIVE_TERMS}
        self.assertEqual(terms["solar_to_buffer"], "f")
        prep = OD.OptimizationInputPreparator(sel)
        self.assertAlmostEqual(prep.thermal_price[0], 0.05 / 0.9)

    def test_curtailment_has_its_own_cost(self):
        """D4: curtailment_cost on PV, wind and collector; unmet demand keeps unmet_penalty."""
        terms = {n: pk for n, pk, _ in OD.OptimizationInputPreparator.OBJECTIVE_TERMS}
        for n in ("pv_lost", "wind_lost", "solar_curtail"):
            self.assertEqual(terms[n], "curtail")
        self.assertGreaterEqual(OD.OptimizationInputPreparator.curtailment_cost, 1000)

    def test_range_checks(self):
        """MODEL_DET-12: impossible inputs are refused with a readable message before solving."""
        cases = {"efficiency 0": lambda s: s["Battery Inputs"].update(efficiency="0"),
                 "efficiency 120": lambda s: s["Battery Inputs"].update(efficiency="120"),
                 "buy-back 1.5": lambda s: s["Price Data Inputs"].update(buyback="1.5"),
                 "negative capacity": lambda s: s["Battery Inputs"].update(capacity="-5"),
                 "grid limit -1": lambda s: s.update({"Grid Power Limit": "-1"})}
        for label, change in cases.items():
            sel, _ = harness.base()
            change(sel)
            with self.assertRaises(ValueError, msg=label):
                OD.OptimizationInputPreparator(sel)

    def test_buyback_zero_runs(self):
        fin = run("R1_buyback0")[3]
        self.assertEqual(fin["Earnings: RES → Grid [€]"], 0.0)
        self.assertEqual(fin["Earnings: Battery → Grid [€]"], 0.0)


class Reporting(unittest.TestCase):
    def test_self_sufficiency_gross(self):
        """D11 (confirmed 2026-12-03): 1 − (G→L + G→HP + G→B) / (D + E_HP); B→G not netted."""
        for name in ("T0_reference", "T7_deterministic"):
            _, _, r, fin, _, _ = run(name)
            k = fin["_kwh"]
            imports = k["G→L"] + k["G→HP heating"] + k["G→HP cooling"] + k["G→B"]
            e_hp = k["RES→HP"] + k["B→HP"] + k["G→HP heating"] + k["G→HP cooling"]
            ss = 1 - imports / (total(r, "Electricity Demand") + e_hp)
            self.assertAlmostEqual(fin["Self-sufficiency [%]"], round(100 * ss, 2), places=2, msg=name)
        self.assertAlmostEqual(run("T0_reference")[3]["Self-sufficiency [%]"], 39.45, places=2)

    def test_yearly_fuel_mode_without_heat_system(self):
        """RESULTS-05: yearly fuel consumption with no heating demand gives no fuel saving, and a warning."""
        fin = run("R1_yearly_pv_only")[3]
        self.assertEqual(fin["Fuel saving: heat from the heat pump [€]"], 0.0)
        self.assertAlmostEqual(fin["Annual benefit [€]"], run("T0_reference")[3]["Annual benefit [€]"], places=2)
        self.assertTrue(fin["_warnings"])

    def test_fuel_price_zero_warning(self):
        """D12: heating demand with fuel price 0 → warning."""
        sel, meta, r, _, _, _ = run("T6_cop3")
        sel = dict(sel, **{"Previous Heating System": dict(sel["Previous Heating System"], fuel_price="0")})
        fin = kpi.financials(r, meta, sel)
        self.assertEqual(fin["_fuel_save"], 0.0)
        self.assertTrue(any("Fuel price" in w for w in fin["_warnings"]))

    def test_co2_per_term(self):
        """N7: G→B counted as new grid use; 'System type' factor not divided by η again (DATA-04: 836 kg, not 929)."""
        _, _, r, fin, em, _ = run("T6_cop3")
        self.assertAlmostEqual(em["CO₂ avoided: old heating no longer used [kg]"], 3750 * 0.223, places=1)
        k = fin["_kwh"]
        expected = 3750 * 0.223 + 0.327 * (k["RES→L"] + k["B→L"] - k["G→HP heating"] - k["G→HP cooling"] - k["G→B"])
        self.assertAlmostEqual(em["CO₂ saved [kg]"], expected, delta=0.05)
        self.assertAlmostEqual(em["CO₂ before (no investment) [kg]"] - em["CO₂ after (grid imports + old heating still used) [kg]"],
                               em["CO₂ saved [kg]"], delta=0.05)

    def test_climate_cost_not_repeated(self):
        """RESULTS-10: health benefit = particulate matter + toxicity only."""
        em = run("T0_reference")[4]
        k = run("T0_reference")[3]["_kwh"]
        h_el, _ = kpi.health_factors(run("T0_reference")[0])
        self.assertAlmostEqual(em["Health benefit (particulate matter + toxicity) [€]"],
                               round((k["RES→L"] + k["B→L"] - k["G→B"]) * h_el, 2), places=2)


class Stochastic(unittest.TestCase):
    def test_one_scenario_equals_deterministic(self):
        """D10: the stochastic model uses the same agreed objective and B."""
        sel, meta, r, fin, _, obj = run("T0_reference")
        prep = OS.OptimizationInputPreparator(sel)
        m = prep.add_constraints_and_objective(prep.create_model_variables(pye.ConcreteModel(), prep))
        pye.SolverFactory("cbc", executable=OS.get_cbc_executable_path()).solve(m, tee=False)
        self.assertAlmostEqual(pye.value(m.obj), obj, places=2)
        self.assertAlmostEqual(prep._compute_stoch_stats(m)["stoch_profit_expected"], fin["_benefit"], places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
