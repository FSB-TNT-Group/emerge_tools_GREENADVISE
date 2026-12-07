"""R1b checks (decision 2026-12-04): B = bill without − bill with the investment; fuel saving only for the heat the new
system delivers (heat pump, buffer tank, solar collector); the old heating keeps the rest, in the bill and in CO₂.

Run:
    python -m unittest discover -s tests -v
"""
import unittest

import numpy as np

import harness
from greenadvise.core import kpi as kpi
from test_r1_model import run, total

C_GAS = 0.05 / 0.9                     # € per kWh of heat from the gas boiler of the test cases (set_boiler)


class BenefitEqualsBill(unittest.TestCase):
    def test_b_equals_bill_check_in_every_case(self):
        for name in harness.CASES:
            fin = run(name)[3]
            self.assertAlmostEqual(fin["_benefit"], fin["_bill_check"], places=6, msg=name)

    def test_b_is_the_sum_of_its_lines(self):
        for name in ("T0_reference", "T7_deterministic", "R1_collector", "R1b_hp1kW", "R1b_collector_only"):
            fin = run(name)[3]
            self.assertAlmostEqual(sum(fin["_lines"].values()), fin["_benefit"], places=6, msg=name)

    def test_terms_not_in_b(self):
        """G→L is on both bills; RES→HP and B→HP replace fuel that the fuel saving already counts."""
        fin = run("T6_cop3")[3]
        for label in ("Cost: Grid → Load", "Savings: RES → Heat Pump", "Savings: Battery → Heat Pump"):
            self.assertNotIn(label, fin["_lines"])


class FuelSaving(unittest.TestCase):
    def test_full_cover_gives_the_whole_old_fuel_bill(self):
        for name in ("T6_cop3", "T7_deterministic", "R1_collector"):
            fin = run(name)[3]
            self.assertAlmostEqual(fin["_fuel_save"], fin["_old_fuel_bill"], places=4, msg=name)

    def test_heat_pump_too_small(self):
        """The old boiler covers U; only (H − U)·c is saved, and U·c stays on the bill with the investment."""
        for name in ("R1b_hp1kW", "R1b_t7_hp1kW"):
            _, _, r, fin, _, _ = run(name)
            u = total(r, "Unmet Heating Demand")
            self.assertGreater(u, 100, msg=name)
            self.assertAlmostEqual(fin["_fuel_save"], (total(r, "Heating Demand") - u) * C_GAS, places=4, msg=name)
            self.assertAlmostEqual(fin["Info: old heating fuel still paid [€]"], round(u * C_GAS, 2), places=2)
            self.assertTrue(any("cannot cover" in w for w in fin["_warnings"]), msg=name)

    def test_buffer_tank_reduces_the_uncovered_heat(self):
        """T7 heat demand: 1 kW heat pump + 15 kWh buffer covers more than the 1 kW heat pump alone would at the
        peak hour (the tank stores heat from mild hours)."""
        _, _, r, _, _, _ = run("R1b_t7_hp1kW")
        h = np.asarray(r["Heating Demand"], float)
        self.assertLess(total(r, "Unmet Heating Demand"), np.clip(h - 1.0, 0, None).sum() - 1.0)
        self.assertGreater(total(r, "Buffer Tank → Heating Load"), 500)

    def test_solar_collector_counts_like_the_heat_pump(self):
        """Collector without a heat pump: fuel saving = heat delivered from the collector via the tank × c."""
        _, _, r, fin, _, _ = run("R1b_collector_only")
        delivered = total(r, "Heating Demand") - total(r, "Unmet Heating Demand")
        self.assertAlmostEqual(fin["Fuel saving: heat from the solar collector [€]"], round(delivered * C_GAS, 2),
                               places=2)
        self.assertNotIn("Fuel saving: heat from the heat pump", fin["_lines"])
        self.assertAlmostEqual(fin["Info: of which from the solar collector [kWh]"], round(delivered, 1), places=1)


class HeatAndBuffer(unittest.TestCase):
    CASES = ("T7_deterministic", "R1_collector", "R1b_t7_hp1kW", "R1b_collector_only", "T8_pv11_w0.5_hp3_b11_buf5")

    def test_hourly_heat_balance(self):
        """heat-pump heat − heat pump → tank + tank → load + uncovered heat = heating demand, every hour."""
        for name in self.CASES + ("T6_cop3", "R1b_hp1kW"):
            r = run(name)[2]
            s = lambda k: kpi.series(r, k)
            hp = s("Heat Pump → Heating Load + Buffer Tank") + s("Heat Pump → Heating Load")
            err = hp - s("Heat Pump → Buffer Tank") + s("Buffer Tank → Heating Load") \
                + s("Unmet Heating Demand") - s("Heating Demand")
            self.assertLess(np.max(np.abs(err)), 1e-4, msg=name)
            self.assertGreater(np.min(hp - s("Heat Pump → Buffer Tank")), -1e-6, msg=name)

    def test_buffer_energy_balance_and_limits(self):
        """SOE[t] = retention·SOE[t−1] + in − out; start 50 % (D6); in/out ≤ rated power; SOE ≤ capacity."""
        for name in self.CASES:
            sel, _, r, _, _, _ = run(name)
            buf = sel["Buffer Tank Inputs"]
            cap, power = float(buf["capacity"]), float(buf["rated power"])
            ret = 1 - float(buf.get("loss per day", 1)) / 100 / 24
            s = lambda k: kpi.series(r, k)
            soe = s("Buffer Tank SOE")
            prev = np.concatenate([[0.5 * cap], soe[:-1]])
            inflow = s("Heat Pump → Buffer Tank") + s("Solar Collector → Buffer Tank")
            self.assertLess(np.max(np.abs(soe - (ret * prev + inflow - s("Buffer Tank → Heating Load")))), 1e-4,
                            msg=name)
            self.assertLessEqual(np.max(inflow), power + 1e-6, msg=name)
            self.assertLessEqual(np.max(s("Buffer Tank → Heating Load")), power + 1e-6, msg=name)
            self.assertLessEqual(np.max(soe), cap + 1e-6, msg=name)

    def test_collector_heat_split_adds_up(self):
        fin = run("R1_collector")[3]
        heat = fin["_heat"]
        self.assertAlmostEqual(heat["heat_pump"] + heat["collector"], heat["delivered"], places=6)
        self.assertLessEqual(heat["collector"], heat["collector_in_buffer"])


class Emissions(unittest.TestCase):
    def test_old_heating_avoided_only_for_covered_heat(self):
        for name in ("T6_cop3", "R1b_hp1kW", "R1b_t7_hp1kW", "R1b_collector_only"):
            _, _, r, fin, em, _ = run(name)
            delivered = fin["_heat"]["delivered"]
            self.assertAlmostEqual(em["CO₂ avoided: old heating no longer used [kg]"], round(delivered * 0.223, 2),
                                   places=1, msg=name)
            u = fin["_heat"]["unmet"]
            if u > 0.05:
                self.assertAlmostEqual(em["CO₂ still emitted: old heating for heat not covered [kg]"],
                                       round(u * 0.223, 2), places=1, msg=name)

    def test_before_minus_after_equals_saved(self):
        for name in harness.CASES:
            em = run(name)[4]
            self.assertAlmostEqual(em["CO₂ before (no investment) [kg]"]
                                   - em["CO₂ after (grid imports + old heating still used) [kg]"],
                                   em["CO₂ saved [kg]"], delta=0.05, msg=name)

    def test_health_only_for_covered_heat(self):
        _, _, r, fin, em, _ = run("R1b_hp1kW")
        sel = run("R1b_hp1kW")[0]
        h_el, h_th = kpi.health_factors(sel)
        k = fin["_kwh"]
        expected = (fin["_heat"]["delivered"] * h_th + (k["RES→L"] + k["B→L"]) * h_el
                    - (k["G→HP heating"] + k["G→HP cooling"] + k["G→B"]) * h_el)
        self.assertAlmostEqual(em["Health benefit (particulate matter + toxicity) [€]"], round(expected, 2), places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
