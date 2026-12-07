"""Regression gate: the code in src/GREENADVISE must reproduce the reference results of the current model
(tests/reference/<harness.CURRENT>/results/*.json): every financial line, every CO2/health line, every annual flow.

History: v1.1 = original app (frozen, baseline of the code review); v1.4 = R1, agreed objective and reported B; v1.5 = R1b, B = bill check
(every difference to v1.1 explained in docs/reports/2026-12-04_r1_model/). A change that alters numbers on purpose
writes a new reference with tests/make_reference.py after the differences are explained.

Run:
    python -m unittest discover -s tests -v
"""
import unittest

import harness


class Regression(unittest.TestCase):
    pass


def _make(name):
    def test(self):
        diffs = harness.compare(harness.run_case(name), harness.current_reference(name))
        self.assertEqual(diffs, [], f"{name}: {len(diffs)} difference(s) to {harness.CURRENT}:\n  "
                         + "\n  ".join(diffs[:40]))
    test.__doc__ = f"{name} = {harness.CURRENT} reference"
    return test


for _name in harness.CASES:
    setattr(Regression, "test_" + _name.replace(".", "_"), _make(_name))


if __name__ == "__main__":
    unittest.main(verbosity=2)
