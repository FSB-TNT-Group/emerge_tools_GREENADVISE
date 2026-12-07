"""R3 checks: input data fetched and read as it should be.

- one Renewables.ninja client (services/ninja.py): PV/wind cached per 1 kW, temperature from the weather endpoint,
  a failed or all-zero download is never cached (D10, DATA-14, STO-11); the shipped Zagreb temperatures are real;
- solar collector efficiency with the hourly outdoor temperature and the heating water temperature (DATA-19);
- CSV upload: separator found from the header, bad rows refused with their row numbers, €/MWh refused (DATA-10);
- data tables: fuel CO₂ table corrected (DATA-12), external cost factors not rounded (RESULTS-22), Italy price year
  shown (DATA-06); electricity profile choice remembered (DATA-09, APP-08); wind default rotor fits 1 kW (DATA-20).

Run:
    python -m unittest discover -s tests -v
"""
import os
import re
import shutil
import tempfile
import unittest

import numpy as np

import harness

SRC = harness.APP


class _FakeNinja:
    """Stands in for requests.get: records the calls, answers with an hourly JSON series."""

    def __init__(self, column, values, status=200):
        self.column, self.values, self.status, self.calls = column, np.asarray(values, float), status, []

    def __call__(self, url, headers=None, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        fake = self

        class _R:
            status_code = fake.status

            @staticmethod
            def json():
                return {"data": {f"2023-01-01 {h:05d}": {fake.column: float(v)} for h, v in enumerate(fake.values)}}
        return _R()


class NinjaClient(unittest.TestCase):
    def setUp(self):
        from greenadvise.services import ninja
        self.ninja = ninja
        self.tmp = tempfile.mkdtemp()
        self._env = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = self.tmp
        self._get = ninja.requests.get
        self._interval = ninja.MIN_INTERVAL
        ninja.MIN_INTERVAL = 0

    def tearDown(self):
        self.ninja.requests.get = self._get
        self.ninja.MIN_INTERVAL = self._interval
        os.environ["LOCALAPPDATA"] = self._env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cache_files(self):
        d = self.ninja.user_cache_dir()
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_pv_cached_per_kw_and_scaled(self):
        fake = _FakeNinja("electricity", np.r_[np.zeros(12), np.full(12, 0.5)].tolist() * 365)
        self.ninja.requests.get = fake
        a = self.ninja.fetch_pv("k", 10.0, 20.0, 2023, 5, 0, 30, 180, 0.1)
        b = self.ninja.fetch_pv("k", 10.0, 20.0, 2023, 2, 0, 30, 180, 0.1)
        self.assertEqual(len(fake.calls), 1)                       # second size served from the cache
        self.assertEqual(fake.calls[0][1]["capacity"], 1.0)
        self.assertAlmostEqual(a.sum(), 5 * 0.5 * 12 * 365)
        np.testing.assert_allclose(a / 5, b / 2)

    def test_temperature_from_weather_endpoint(self):
        t = 10 + 8 * np.sin(np.arange(8760) * 2 * np.pi / 24)
        fake = _FakeNinja("t2m", t)
        self.ninja.requests.get = fake
        out = self.ninja.fetch_temperature("k", 10.0, 20.0, 2010)
        np.testing.assert_allclose(out, t)
        self.assertTrue(fake.calls[0][0].endswith("/data/weather"))
        self.assertEqual(fake.calls[0][1]["var_t2m"], "true")

    def test_zero_temperature_refused_and_not_cached(self):
        self.ninja.requests.get = _FakeNinja("t2m", np.zeros(8760))
        with self.assertRaises(self.ninja.NinjaError):
            self.ninja.fetch_temperature("k", 10.0, 20.0, 2010)
        self.assertEqual(self._cache_files(), [])

    def test_short_or_failed_download_not_cached(self):
        self.ninja.requests.get = _FakeNinja("electricity", np.ones(5000))
        with self.assertRaises(self.ninja.NinjaError):
            self.ninja.fetch_pv("k", 10.0, 20.0, 2023, 1)
        self.ninja.requests.get = _FakeNinja("electricity", np.ones(8760), status=503)
        with self.assertRaises(self.ninja.NinjaError):
            self.ninja.fetch_pv("k", 10.0, 20.0, 2023, 1)
        self.assertEqual(self._cache_files(), [])

    def test_history_skips_a_year_instead_of_zeros(self):
        """A year whose temperature cannot be fetched is skipped (before R3 it was used with zeros)."""
        good = 10 + 8 * np.sin(np.arange(8760) * 2 * np.pi / 24)

        def fake(url, headers=None, params=None, timeout=None):
            year = params["date_from"][:4]
            col, vals = ("t2m", good if year != "2021" else np.zeros(8760)) if url.endswith("weather") else \
                ("electricity", np.full(8760, 0.2))
            return _FakeNinja(col, vals)(url, headers, params, timeout)
        self.ninja.requests.get = fake
        msgs = []
        hist = self.ninja.fetch_all_historical_years("k", 10.0, 20.0, 3, 0, progress_callback=msgs.append,
                                                     max_years=3)
        self.assertEqual([h["year"] for h in hist], [2020, 2022])
        self.assertTrue(any(m.startswith("  Skipped year 2021") for m in msgs))
        for h in hist:
            self.assertGreater(np.std(h["temp"]), 1)

    def test_shipped_zagreb_temperatures_are_real(self):
        d = self.ninja.SHIPPED_CACHE
        files = [f for f in os.listdir(d) if f.startswith("t2m_")] if os.path.isdir(d) else []
        if not files:
            self.skipTest("no shipped cache in this copy")
        self.assertEqual(len(files), 20)
        self.assertFalse([f for f in os.listdir(d) if f.startswith("temp_")])      # old all-zero files gone
        for f in files:
            t = np.load(os.path.join(d, f))
            self.assertEqual(t.shape, (8760,))
            self.assertTrue(5 < t.mean() < 15 and t.std() > 5, f)


class SolarCollector(unittest.TestCase):
    def setUp(self):
        from greenadvise.inputs.technology_simulator import TechnologySimulator
        self.sim = TechnologySimulator()
        self.g = np.r_[np.zeros(8), np.linspace(0.1, 0.9, 8), np.zeros(8)].tolist() * 365

    def _q(self, t_air, water=None, loss=None):
        inp = {"area": "10"}
        if loss is not None:
            inp["loss"] = str(loss)
        if water is not None:
            inp["water_temp"] = str(water)
        return self.sim.solar_collector_simulator(
            inp, {"direct": np.array(self.g) * 0.7, "diffuse": np.array(self.g) * 0.3,
                  "temperature": np.full(8760, float(t_air))})

    def test_same_as_before_at_the_old_fixed_difference(self):
        """Old model: eta = 0.8 − 0.7·20 °F / G[BTU/h·ft²], i.e. a fixed difference of 11.1 K."""
        g_btu = np.array(self.g) * 317.1
        with np.errstate(divide="ignore"):
            eta_old = np.clip(np.where(g_btu > 0, 0.8 - 0.7 * 20 / np.where(g_btu > 0, g_btu, 1), 0), 0, 1)
        q_old = eta_old * g_btu * 3.1546 * 10 / 1000
        q_new = self._q(45 - 20 / 1.8, water=45, loss=0)
        self.assertAlmostEqual(q_new.sum() / q_old.sum(), 1, delta=0.001)

    def test_cold_air_and_hot_water_give_less(self):
        self.assertLess(self._q(-5).sum(), self._q(10).sum())
        self.assertLess(self._q(10, water=60).sum(), self._q(10, water=35).sum())
        np.testing.assert_allclose(self._q(10), self._q(10, water=45))    # default 45 °C
        self.assertTrue(np.all(self._q(-20, water=90) >= 0))

    def test_loop_loss(self):
        """The dialog's loss field: share of collector heat lost before the buffer tank (default 0.1)."""
        np.testing.assert_allclose(self._q(10, loss=0.25), 0.75 * self._q(10, loss=0))
        np.testing.assert_allclose(self._q(10), 0.9 * self._q(10, loss=0))          # default 0.1

    def test_dialog_has_the_water_temperature(self):
        from greenadvise.ui.toolbar_buttons import GenerationPopupHandler
        self.assertEqual(GenerationPopupHandler.last_solar_collector_inputs["water_temp"], "45")


class CsvUpload(unittest.TestCase):
    def setUp(self):
        from greenadvise.inputs.upload import DataUpload
        self.up = DataUpload()
        self.tmp = tempfile.mkdtemp()
        self.v = np.round(np.linspace(0, 2, 8760), 4)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _file(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_separators_and_extra_columns(self):
        semi = "time;pv_generation\n" + "\n".join(f"h{i};{str(x).replace('.', ',')}" for i, x in enumerate(self.v))
        comma = "pv_generation,time\n" + "\n".join(f"{x},h{i}" for i, x in enumerate(self.v))
        tab = "pv_generation\ttime\n" + "\n".join(f"{x}\th" for x in self.v) + "\n\n"
        for name, text in (("a.csv", semi), ("b.CSV", comma), ("c.csv", tab)):
            np.testing.assert_allclose(self.up.upload_pv_data(self._file(name, text)), self.v, err_msg=name)

    def test_bad_rows_named_not_dropped(self):
        rows = [str(x) for x in self.v]
        rows[100] = "n/a"
        harness.MESSAGE_BOXES.clear()
        self.up.parent = None
        self.assertIsNone(self.up.upload_pv_data(self._file("d.csv", "pv_generation\n" + "\n".join(rows))))
        self.assertIsNone(self.up.upload_pv_data(self._file("e.csv", "pv_generation\n" +
                                                            "\n".join([str(x) for x in self.v] * 2)[:-1])))

    def test_price_in_mwh_refused(self):
        p = self._file("p.csv", "buy_price\n" + "\n".join(str(80 + x) for x in self.v))
        self.assertIsNone(self.up.upload_price_data(p))
        p = self._file("q.csv", "buy_price\n" + "\n".join(str(0.08 + x / 100) for x in self.v))
        self.assertEqual(len(self.up.upload_price_data(p)), 8760)


class DataTables(unittest.TestCase):
    def test_fuel_table_corrected(self):
        from greenadvise.inputs.upload import CO2DataLoader
        tj, units = CO2DataLoader.get_co2_by_fuel(os.path.join(SRC, "Co2", "co2_fules.xlsx"))
        k = 1e12 / (1000 * 3.6e6)
        self.assertAlmostEqual(tj["Aviation/jet gasoline"]["kg_CO2"] * k, 70.0, places=3)
        self.assertAlmostEqual(tj["Sub bituminous coal"]["kg_CO2"] * k, 96.1, places=3)
        self.assertAlmostEqual(tj["Natural gas"]["kg_CO2"] * k, 56.1, places=3)       # unchanged
        self.assertAlmostEqual(units["Blast furnace gas"]["kg_CO2"], 0.642)
        self.assertEqual(units["Natural gas"]["unit"], "cubic metre (m3)")
        for d in (tj, units):
            for fuel, v in d.items():
                self.assertFalse(np.isnan(float(v["kg_CO2e"])), fuel)

    def test_external_costs_not_rounded(self):
        with open(os.path.join(SRC, "greenadvise", "ui", "toolbar_buttons.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotRegex(text, r"round\(float\([^\n]*\), 4\)")
        self.assertNotIn(":.4f}'", text)

    def test_italy_price_year(self):
        from greenadvise.inputs.prices import PriceGenerator
        g = PriceGenerator()
        g.generate_price_country({"selected_country": "Italy"})
        self.assertEqual(g.last_year, 2021)
        g.generate_price_country({"selected_country": "Croatia"})
        self.assertEqual(g.last_year, 2023)
        with open(os.path.join(SRC, "greenadvise", "ui", "toolbar_buttons.py"), encoding="utf-8") as f:
            self.assertIn('"Italy (2021 prices)"', f.read())

    def test_wind_default_rotor_fits_rated_power(self):
        from greenadvise.ui.toolbar_buttons import GenerationPopupHandler
        d = GenerationPopupHandler.last_wind_simulate_inputs
        p = 0.5 * 1.225 * np.pi * float(d["rotor_radius"]) ** 2 * float(d["rated_wind_speed"]) ** 3 * 0.4 / 1000
        self.assertAlmostEqual(p / float(d["rated_power"]), 1, delta=0.15)


class ElectricityProfile(unittest.TestCase):
    def test_profile_stored_and_restored(self):
        from greenadvise.ui.toolbar_buttons import ElectricityDemandPopupHandler as H
        from greenadvise.inputs.electricity import ElectricityDemandSimulator

        class _WM:
            def __init__(self):
                self.saved = {}

            def update(self, kind, name, value, **k):
                self.saved[(kind, name)] = value

            def show_success(self, *a):
                pass

        class _Dlg:
            def accept(self):
                pass

        class Stub(H):
            def __init__(self):
                self.electricity_simulator = ElectricityDemandSimulator()
                self.workspace_manager = _WM()
        old = H.last_yearly_profile
        try:
            s = Stub()
            s._save_yearly("3500", "7", "19", "14", False, _Dlg())
            self.assertEqual(H.last_yearly_profile, "base")
            self.assertIn("Built in", s.workspace_manager.saved[("Input", "Yearly Electricity Inputs")]["profile"])
            s._save_yearly("3500", "7", "19", "14", True, _Dlg())
            self.assertEqual(H.last_yearly_profile, "simulate")
            self.assertIn("Simulate", s.workspace_manager.saved[("Input", "Yearly Electricity Inputs")]["profile"])
        finally:
            H.last_yearly_profile = old

    def test_noise_is_relative(self):
        from greenadvise.inputs import electricity
        sim = electricity.ElectricityDemandSimulator()
        np.random.seed(1)
        base = sim.simulate_yearly({"annual_demand": "3500"}, use_base_curve=True, noise=False)
        noisy = sim.simulate_yearly({"annual_demand": "3500"}, use_base_curve=True, noise=True)
        self.assertLess(np.std(noisy / base - 1), 0.05)                 # was ~50 % with the absolute noise


if __name__ == "__main__":
    unittest.main()
