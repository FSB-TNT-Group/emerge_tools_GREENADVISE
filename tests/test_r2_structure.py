"""R2 checks: structure changes that must not change any number.

- one model builder for the deterministic and the stochastic model (the 19 deterministic cases are checked by
  test_regression.py; the scenario model by the 3-scenario reference below);
- no Renewables.ninja token in the source: every fetch uses the user's own key;
- the QtWebEngine pre-warm of the group repository; unused modules removed.

Run:
    python -m unittest discover -s tests -v
"""
import os
import re
import unittest

import harness

SRC = harness.APP


class OneModelBuilder(unittest.TestCase):
    def test_stochastic_model_keeps_its_numbers(self):
        """3-scenario T7 case, reference written with the pre-R2 scenario model (v1.5). The shared builder gives
        the same objective and the same B per scenario to the cent. The hourly dispatch may be another optimum of
        the same LP (the battery limit is written as in the deterministic model: charge ≤ P·x, discharge ≤
        P·(1 − x)); annual flows are compared within 1 %."""
        new, ref = harness.run_stochastic(), harness.stochastic_reference()
        self.assertAlmostEqual(new["objective"], ref["objective"], delta=0.01)
        for a, b in zip(new["stats"]["per_scenario_B"], ref["stats"]["per_scenario_B"]):
            self.assertAlmostEqual(a, b, delta=0.01)
        for k in ("expected_B", "stoch_ev_profit_mean", "stoch_eev", "stoch_true_vss"):
            self.assertAlmostEqual(new["stats"][k], ref["stats"][k], delta=0.01, msg=k)
        self.assertEqual(set(new["flows"]), set(ref["flows"]))
        for k, v in ref["flows"].items():
            self.assertAlmostEqual(new["flows"][k], v, delta=max(1.0, 0.01 * abs(v)), msg=k)

    def test_both_models_use_the_builder(self):
        from greenadvise.optimization import deterministic as OD
        from greenadvise.optimization import stochastic as OS
        from greenadvise.core import model_builder as model_builder
        self.assertIs(OD.OptimizationInputPreparator.OBJECTIVE_TERMS, model_builder.OBJECTIVE_TERMS)
        self.assertTrue(issubclass(OS.OptimizationInputPreparator, OD.OptimizationInputPreparator))
        for name in ("add_constraints_and_objective", "_objective_expr"):
            self.assertNotIn(name, OS.OptimizationInputPreparator.__dict__, name)


class NinjaKey(unittest.TestCase):
    def test_no_token_in_the_source(self):
        """No hard-coded API token anywhere in the app (it was public on GitHub since 6 May 2026)."""
        hits = []
        for d, _, files in os.walk(SRC):
            for f in files:
                if f.endswith((".py", ".spec", ".html", ".json", ".txt")):
                    with open(os.path.join(d, f), encoding="utf-8", errors="ignore") as fh:
                        text = fh.read()
                    if re.search(r"['\"][0-9a-f]{32,64}['\"]", text):
                        hits.append(f)
        self.assertEqual(hits, [])

    def test_scraper_uses_the_given_key(self):
        from greenadvise.services.ninja_scraper import NinjaScraper
        from greenadvise.services import ninja

        class _Resp:
            status_code = 401
        sent = []
        orig = ninja.requests.get
        ninja.requests.get = lambda *a, **k: sent.append(k["headers"]) or _Resp()
        try:
            s = NinjaScraper(api_key=" users-key ", lat=45.8, lon=16.0,
                             pv_inputs={"year": "2023", "capacity": "5", "loss": "0.1", "tracking": "None",
                                        "tilt": "31", "azimuth": "180"})
            self.assertIsNone(s.fetch_pv())
        finally:
            ninja.requests.get = orig
        self.assertEqual(sent, [{"Authorization": "Token users-key"}])

    def test_missing_key_gives_a_message_not_a_request(self):
        from greenadvise.services import ninja_scraper as sn
        from greenadvise.services import ninja
        calls = []
        orig = ninja.requests.get
        ninja.requests.get = lambda *a, **k: calls.append(1)
        try:
            s = sn.NinjaScraper(api_key="", lat=45.8, lon=16.0,
                                pv_inputs={"year": "2023", "capacity": "5", "loss": "0.1", "tracking": "None",
                                           "tilt": "30", "azimuth": "180"})
            self.assertIsNone(s.fetch_pv())
        finally:
            ninja.requests.get = orig
        self.assertEqual(calls, [])
        self.assertIn("API key", s.last_error)


class Housekeeping(unittest.TestCase):
    def test_webengine_prewarm(self):
        with open(os.path.join(SRC, "main_app.py"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("QTimer.singleShot(200, self._prewarm_webengine)", text)
        self.assertIn("def _prewarm_webengine(self):", text)

    def test_unused_modules_removed(self):
        for f in ("Optimization_visualizer.py", "show_config_path.py", "smart_scraper.py", "test_api_status.py",
                  "test_full_complex.py", "test_spread_direct.py", "test_stochastic.py", "test_stochastic_fast.py"):
            self.assertFalse(os.path.exists(os.path.join(SRC, f)), f)


if __name__ == "__main__":
    unittest.main(verbosity=2)
