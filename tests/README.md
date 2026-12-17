# Tests

Run every test from the repository root with a Python that has the packages of `requirements.txt` (the Python of the
portable package also works). The tests use `unittest`; pytest can also collect them.

```
python -m unittest discover -s tests -v
```

About 5 minutes. Nothing appears on screen (Qt runs off screen, message boxes are recorded), no network is used, and
the user's `%APPDATA%\GREENADVISE` (API key, logs) is not touched: a temporary settings folder in `%TEMP%` is used.
The tests find the application in `GREENADVISE/`; set the environment variable `GREENADVISE_APP` to test another copy.

| File | What it checks |
|---|---|
| `harness.py` | Headless runner: builds the dialog inputs, solves with the application's own model and computes the application's own results. Inputs: a reference run of the user interface and cached 2023 Zagreb weather data. |
| `test_regression.py` | **Regression gate.** Every case in `harness.CASES` (PV, battery, day-ahead and flat prices, simulated PV, grid limit, heat pump with and without buffer tank, solar collector, wind, combined systems, yearly fuel mode, buy-back 0) must reproduce the reference results of the current model (`reference/v1.7.1/`): every financial line, CO₂ and health line, and annual flow (to 0.01). |
| `test_r1_model.py` | Objective function and annual benefit, storage start state, buffer tank loss, solar collector, curtailment cost, range checks, self-sufficiency, CO₂ and health per term, stochastic model = deterministic model for one scenario. |
| `test_r1b_benefit.py` | Annual benefit = bill check in every case, fuel saving only for delivered heat, hourly heat balance, buffer tank energy balance and limits, CO₂ and health for uncovered heat. |
| `test_r2_structure.py` | The shared model builder keeps the stochastic results (3-scenario reference `STO_T7_3sc`), no API key in the source, the user's key is used, a missing key gives a message, map pre-warm, removed modules. |
| `test_r3_data.py` | Data handling with faked downloads: PV cached per 1 kW and scaled, temperature from the weather data, empty or short downloads refused and never cached, shipped Zagreb temperatures; collector efficiency; CSV upload checks; fuel table; external costs; wind defaults. |
| `test_option_b.py` | *CO₂ and Externalities* dialog (two tabs), *Previous system* stores the previous heating, both storage places give the same result, toolbar steps. |
| `test_select_inputs.py` | *Select inputs* dialog: exclusive groups (one entry per group, the second entry can be chosen). |
| `test_ui2_results.py` | Every reported line shown once in the result panels, number format, units and calendar months, linked panels, stochastic report, one chart per unit, no imports of V1.1 module names. |
| `test_ui3_dialogs.py` | Number check of the dialogs (decimal comma accepted, wrong fields marked and listed), Save buttons, the battery dialog refuses text and saves nothing. |
| `test_ui4_start.py` | Bundled Leaflet 1.9.4 (hashes checked, no web links), start screen (button, key state, version, steps), progress window. |
| `test_ui5_report.py` | Analysis Report: summary = annual benefit, external costs saved = CO₂ value + health, pie charts, heating cost, highlight colours, section numbers. |
| `test_r0_safety.py` | Robustness: decimal comma, buy-back 0, no API key, error shown once, "too many requests" message, the application survives an error in a button handler, result panels stay in step. |
| `test_sweep.py` | Battery size sweep: a sweep size equals the ordinary run of that size (benefit, CAPEX, ROI, payback), 0 kWh = run without battery, C-rate kept, objective does not fall with size, Stop, settings checks, results window, Excel sheets, select-inputs sweep mode, sweep → open as run. |
| `test_inputs_file.py` | Save / Open inputs: saved inputs come back unchanged (arrays to the bit, stochastic lists, warning mark dropped), wrong files are refused without changing the panel, the buttons' handlers, a run from opened inputs equals the original run. |
| `make_reference.py` | Writes `reference/<current>/results/*.json` from the current code. Run it only after every difference to the previous reference is explained. |
| `reference/v1.1/` | Frozen V1.1 results (76 runs), their inputs and the original runner. Do not edit. |
| `reference/v1.7.1/` | Reference results of the current model (`harness.CURRENT`). |

When results change on purpose: explain every difference to the current reference, then set `harness.CURRENT` to a
new version name and run `make_reference.py`. Keep the older references as they are.
