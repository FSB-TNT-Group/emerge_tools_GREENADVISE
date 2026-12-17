# Changelog

Changes since V1.1. The methods behind every item are described in the
[Technical Manual](docs/manual/GREENADVISE_Technical_Manual.md).

## Unreleased

New model type; results of ordinary runs unchanged.

- **Battery size sweep (deterministic)**: runs the deterministic model over a grid of battery capacities and powers
  (ranges, steps and CapEX per kWh and per kW can be set) and shows the most profitable capacity and power, net value
  over 20 years, a capacity × power map, a table, *Open selected battery as run* and Excel export (Technical Manual
  6.10, Getting Started Task 6). The model is built and its LP file written once; between the points only the
  battery capacity and power change (about 1.9 s per point instead of 4–5 s for a PV + battery system).
- *Storage → Battery*: **Sweep optimization** saves a battery without a size, for a sweep.
- **Save / Open inputs** (header of *Configured inputs*): every configured input and the map location are saved to a
  `.json` file and opened again later (Getting Started 9.4).

## V1.2.4 – 2026-12-07

Fixes; results unchanged.

- *Select inputs*: choosing the second entry of an input group (for example market prices after a single tariff) left
  both entries unticked, and the run stopped with "No price data selected". Present since V1.1.
- API key dialog showed formatting tags as text; title of the annual benefit pie chart shortened; legend of the
  Financial panel on its own row; wording of the stochastic report note.
- Manuals: Technical Manual and Getting Started (`docs/manual/`).

## V1.2.1 – V1.2.3 – 2026-12-06/07

Analysis Report; results unchanged.

- The report again shows the V1.1 content, now with the V1.2 definitions: three pie charts (self-sufficiency, annual
  benefit by kind, CO₂ balance), bar chart of the annual benefit by term, profitability, energy performance, annual
  financial summary, system diagnostics, stochastic spread and VSS, CO₂ and health, external costs before, after and
  saved.
- Numbered section bands and numbers highlighted by meaning (blue investment, green savings and earnings, orange
  costs, red failures).

## V1.2 – 2026-12-05

Revision of V1.1: model, reported results, data, code structure and user interface. Results change on purpose; the
regression tests compare every case with stored reference results.

### Model

- New objective function: own use of renewable and battery energy (load and heat pump) at the hourly price, exports
  at the buy-back share of the price, minus grid purchases for the battery and the heat pump. Grid purchases for the
  load are paid with and without the investment and are not part of the objective; CAPEX is not part of the
  objective. One buy-back factor for every export.
- Solar collector heat valued at fuel price divided by the efficiency of the previous heating; curtailment of PV,
  wind and collector heat with its own cost parameter.
- Battery and buffer tank start the year at 50 % state of energy, the end state is free. Buffer tank heat loss in
  %/day (default 1 %/day).
- Deterministic and stochastic runs use one model builder (`core/model_builder.py`); the stochastic model is one copy
  of the deterministic model per scenario, with the same objective.

### Reported results

- Annual benefit = energy bill without the investment − energy bill with it: fuel saving for the heat delivered,
  own use of renewable and battery energy, export earnings, minus grid purchases for the battery and the heat pump.
  The bill check is shown with every run.
- One module (`core/kpi.py`) computes every reported number; panels, report and Excel export read it from there.
- Self-sufficiency = 1 − grid imports / (electric demand + heat pump electricity); self-consumption of the renewable
  generation.
- CO₂ and external (health) costs per energy term; the climate cost is counted once; emissions after the investment
  include all grid imports and the previous heating still in use.

### Data

- Renewables.ninja: the user's own API key is used (no fixed key in the code). One client with checks, a pause
  between requests and a cache per 1 kW; failed or empty downloads are never cached; temperature from the weather
  data.
- Shipped Zagreb weather data 2003–2022 with real temperatures (stochastic mode).
- Solar collector efficiency with the hourly outdoor temperature and the heating-water temperature (default 45 °C);
  loop heat loss before the buffer tank (default 0.1).
- CSV upload: separator detection, row checks, exactly 8,760 hours (a leap-year file without 29 February), MWh
  values refused. Corrected fuel CO₂ table.

### Code structure

- Package `greenadvise/` (core, optimization, inputs, services, ui) and `main_app.py` replace the V1.1 modules.
- Error handling: session log, each error shown once, the application keeps running after an error in a dialog.
- Number fields accept a decimal comma and are checked before saving.

### User interface

- New start screen; toolbar in steps (system inputs, emissions, the situation before the investment); one
  *CO₂ and Externalities* dialog; *Previous system* dialog for the previous heating.
- Result panels with headline cards, tables and linked tabs; time-series plots by week, month or year with one chart
  per unit.
- Offline map (Leaflet 1.9.4 bundled), map pre-warm at start.

### Tests

- 124 `unittest` tests: regression cases, model and reporting checks, data handling, user interface, safety.

## V1.1

Original version, tag [`v1.1`](https://github.com/FSB-TNT-Group/emerge_tools_GREENADVISE/tree/v1.1).
