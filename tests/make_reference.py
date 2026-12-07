"""Write the reference results of the current model (tests/reference/<CURRENT>/results/<case>.json).

Run only after every difference to the previous reference has been explained (CHANGELOG.md and the report page of
the revision step). The regression test (test_regression.py) then checks that later code changes keep these numbers.

    python tests\\make_reference.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402


def main():
    os.makedirs(harness.CURRENT_RESULTS, exist_ok=True)
    for name in harness.CASES:
        out = harness.run_case(name)
        path = os.path.join(harness.CURRENT_RESULTS, f"{name}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"{name}: B {out['financial']['Annual benefit [€]']} € → {os.path.relpath(path, HERE)}")
    for name in harness.STOCH_CASES:
        out = harness.run_stochastic(name)
        path = os.path.join(harness.CURRENT_RESULTS, f"{name}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"{name}: expected B {out['stats']['expected_B']} € → {os.path.relpath(path, HERE)}")


if __name__ == "__main__":
    main()
