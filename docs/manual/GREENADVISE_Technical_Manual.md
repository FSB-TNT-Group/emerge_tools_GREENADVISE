# GREENADVISE Technical Manual

**Model, methods and reported results** · software version V1.2.4

This manual explains how GREENADVISE turns its inputs into results: the data sources and how they are processed, the
linear optimisation model, the stochastic extension, and the exact definition of every number the application
reports. It is written for users who want to know what the results mean and for developers who maintain or extend the
code. For a first hands-on introduction, start with the *Getting Started* manual.

## Contents

1. [Introduction](#1-introduction)
2. [Software architecture](#2-software-architecture)
3. [Input data and pre-processing](#3-input-data-and-pre-processing)
4. [Optimisation model](#4-optimisation-model)
5. [Stochastic model](#5-stochastic-model)
6. [Reported results](#6-reported-results)
7. [Worked example](#7-worked-example)
8. [Verification and tests](#8-verification-and-tests)
9. [Limitations and known issues](#9-limitations-and-known-issues)
10. [Developer notes](#10-developer-notes)
11. [References](#11-references)

Appendices: [A Symbols](#appendix-a-symbols) · [B Result series](#appendix-b-result-series)

## 1 Introduction

### 1.1 Purpose and scope

GREENADVISE evaluates an investment in local energy technologies for one site or one aggregated region. The user
describes the site and the system: location, electricity and heat demand, electricity prices, and the capacities of
the technologies:

- PV, wind turbine;
- battery;
- heat pump for heating and cooling;
- solar thermal collector and buffer tank.

GREENADVISE then computes the cheapest hourly operation of that system over one year (8,760 hours) with a linear
programme. It compares the result with the situation before the investment: all electricity bought from the grid, and
heat from the previous heating system.

The results are given per year and over a 20-year evaluation period:

- **money:** annual benefit (the reduction of the energy bill), investment (CAPEX), operating cost (OPEX), return on
  investment (ROI) and payback time;
- **energy:** self-sufficiency, use of the renewable generation on site, unmet demand, curtailment;
- **environment:** CO₂ avoided, the value of the CO₂ avoided, and external (health) costs of air pollution.

The same model works for a single building or a whole region. Only the size of the inputs changes: the demand, the
capacities and the grid connection limit.

### 1.2 How a run works

<p align="center"><img src="img/tm_pipeline.png" width="100%" alt="Run pipeline"></p>

*Figure 1.1 – From the input dialogs to the result panels. Each box names the module that does the step.*

1. **Input dialogs** (toolbar) create hourly series (8,760 values) and parameter sets. These are stored in the
   *workspace* (left panel, *Configured inputs*).
2. **Select inputs** (*Start optimization*): the user chooses which entries to use, the model type (deterministic or
   stochastic) and the grid connection limit.
3. The **preparator** reads and checks the inputs and builds the hourly series of the run.
4. The **LP model** is built with Pyomo and solved with CBC.
5. **KPIs**: every reported number is computed once, from the optimal flows, in `core/kpi.py`.
6. **Results**: the four result panels and the Excel export all show these same numbers.

### 1.3 Conventions

- Time step: one hour. A year has 8,760 hours (non-leap year; a leap year from a data source loses 31 December).
- Energy per hour is given in kWh. A flow of *x* kWh in one hour equals an average power of *x* kW.
- Prices are in €/kWh. Day-ahead market data are converted from €/MWh.
- Flow names use the form *source→sink*, for example RES→L (renewables to the electric load). The full list of
  symbols is in [Appendix A](#appendix-a-symbols).

## 2 Software architecture

### 2.1 Code layout

```
GREENADVISE/
├── main_app.py                 application window, start screen, toolbar, layout
├── greenadvise/
│   ├── core/
│   │   ├── model_builder.py    the LP: variables, constraints, objective (one place)
│   │   ├── kpi.py              every reported number (financial, energy, CO₂, health)
│   │   ├── report.py           formatting, grouping, highlight colours of the result text
│   │   ├── run_result.py       RunResult: one run with its computed numbers
│   │   └── numparse.py         number parsing (decimal comma/point)
│   ├── optimization/
│   │   ├── deterministic.py    input preparator, solver thread, progress window
│   │   ├── stochastic.py       scenario version of the preparator, statistics, VSS
│   │   ├── scenario_generator.py  weather scenarios: bootstrap, LSTM-VAE, reduction
│   │   └── cbc_path.py         location of the CBC executable
│   ├── inputs/                 demand and price generators, technology simulators, CSV upload
│   ├── services/               Renewables.ninja client and cache, API-key configuration
│   ├── ui/                     dialogs, workspace tree, result panels, plots, Excel export, theme
│   ├── errors.py               session log, error dialogs
│   └── paths.py                APP_ROOT (folder of main_app.py; data files live there)
├── ENTOSE-price_data/          day-ahead prices per country (CSV)
├── Co2/                        CO₂ factors and external costs (Excel tables)
├── ninja_cache/                shipped weather data for Zagreb 2003–2022 (read only)
├── leaflet/, map.html          offline map
└── app_bin/                    CBC solver
tests/                          unittest suites and regression references
```

### 2.2 Main modules

| Module | Responsibility |
|---|---|
| `ui/toolbar_buttons.py` | Every input dialog. It validates the fields and writes *Input:* (parameters) and *Data:* (hourly series) entries to the workspace. |
| `ui/run_setup.py` | *Select inputs* dialog. Maps the workspace entries to the run inputs and starts scenario generation for stochastic runs. |
| `optimization/deterministic.py` | `OptimizationInputPreparator` unpacks and checks the inputs. `OptimizationRunner` solves in a worker thread. `extract_results` returns the hourly flows. |
| `core/model_builder.py` | Builds the LP over hours *T* and scenarios *S*. The objective is defined by the table `OBJECTIVE_TERMS`. |
| `optimization/stochastic.py` | Subclass of the preparator: one LP copy per scenario, probability weights, per-scenario statistics, EV/EEV/VSS. |
| `core/kpi.py` | Pure functions without Qt: `financials`, `emissions`, `heat_delivered`, `thermal_system`. These are the **only** definitions of the reported numbers. |
| `core/run_result.py` | `RunResult.compute()` calls `kpi` once per run. All panels and the export read the result from there. |
| `ui/results_workspace.py`, `ui/plots.py`, `ui/export.py` | Result panels, analysis report, charts, Excel workbook. |
| `services/ninja.py` | The only client of the Renewables.ninja API: requests, rate limit, checks, cache. |

### 2.3 Data files

| Folder / file | Content | Used by |
|---|---|---|
| `ENTOSE-price_data/<Country>-day_price2023-24.csv` | Hourly day-ahead prices (€/MWh) for Croatia, Germany, Hungary, Spain (2023) and Italy (2021). | *Prices → By country* |
| `Co2/co2_country.xlsx` | Grid emission factors per country (g CO₂/kWh), five metrics. | CO₂, grid electricity |
| `Co2/co2_fules.xlsx` | Fuel emission factors (IPCC 2006 defaults) per kWh and per physical unit. | CO₂ of electricity or old heating *by fuel* |
| `Co2/co2_production_type.xlsx`, `co2_heating_production_type.xlsx` | Efficiency and emission factor per generation or heating technology. | *By system type* |
| `Co2/External_cost_*.xlsx` | External costs of particulate matter and human toxicity (€/MWh) per country and per technology, for electricity and for heating. | *External cost* options |
| `ninja_cache/` | PV (30° tilt, south, 10 % loss), wind (Vestas V80, 80 m) and air temperature for Zagreb, 2003–2022. | Offline use and stochastic runs for Zagreb |

## 3 Input data and pre-processing

All series are hourly with 8,760 values. Every input dialog has a **?** button with a short explanation of its fields.

### 3.1 Location and weather data

The location is set on the map (click) or by latitude and longitude. Weather-dependent inputs are fetched from
**Renewables.ninja** [1, 2]. This service uses the MERRA-2 reanalysis [3]. The PV and wind data endpoints return the
hourly output of a modelled system. The *raw* option of the same endpoints returns irradiance on the module plane and
wind speed, and the weather endpoint returns the air temperature 2 m above ground (t2m).

The client in `services/ninja.py` works as follows:

- It uses the user's own API key, entered in the start dialog and stored in `%APPDATA%\GREENADVISE\config.json`.
  Without a key, *Fetch* is not available; upload works without a key.
- It keeps at least 1.1 s between requests and stops with a clear message when the hourly limit is reached (HTTP 429).
- It checks every series before use: complete, finite, not all zero, temperature in a plausible range. A failed
  download is never cached.
- It caches PV and wind **per 1 kW**. The output of Renewables.ninja is linear in capacity, so the cached series is
  multiplied by the capacity and one download serves every system size. New downloads go to
  `%LOCALAPPDATA%\GREENADVISE\ninja_cache`. The shipped Zagreb cache is only read, never written.

> [!NOTE]
> The PV and wind series are requested without the `local_time` option, so they are in UTC. Prices and temperature
> are in local time. In Central Europe this shifts PV by one to two hours against the price profile (see
> [section 9](#9-limitations-and-known-issues)).

### 3.2 Electricity demand

**Simulate (yearly input).** The user gives the annual demand $D_{year}$ and chooses one of two daily shapes:

- *Simulate base curve* (default): a smooth daily profile with a morning peak $h_1$, an evening peak $h_2$ and a
  midday dip $h_d$ (defaults 7, 19 and 14 h), multiplied by a seasonal factor that is highest in late January:

$$
f(h)=0.6+0.25\,e^{-\left(\frac{h-h_1}{2}\right)^2}+0.4\,e^{-\left(\frac{h-h_2}{2.5}\right)^2}-0.2\,e^{-\left(\frac{h-h_d}{2}\right)^2},
\qquad
g(d)=1+0.1\cos\!\left(\frac{2\pi\,(d-20)}{365}\right)
$$

$$
D_t = D_{year}\,\frac{f(h_t)\,g(d_t)}{\sum_{\tau=1}^{8760} f(h_\tau)\,g(d_\tau)}
$$

- *Built in base curve*: a fixed shape of 24 hourly shares, the same every day, scaled to $D_{year}$.

**Simulate (monthly input).** The same shapes, scaled so that every month matches its given total.

**Upload CSV.** A header row and 8,760 rows. The separator is `;`, `,` or tab. Other columns, such as a time stamp,
are ignored. The parser reports the row numbers of non-numeric values.

| Input | Column name(s) | Unit |
|---|---|---|
| Electricity demand | `electricity_demand` | kWh per hour |
| Heating and cooling demand | `heating_demand`, `cooling_demand` | kWh per hour |
| PV / wind generation | `pv_generation` / `wind_generation` | kWh per hour |
| Electricity price | `buy_price` | €/kWh (a file with a median above 2 is refused as €/MWh) |
| Stochastic upload (up to five scenarios) | the same names with suffix `1`–`5`, e.g. `pv_generation1` | as above |

### 3.3 Heating and cooling demand

The heating and cooling demand is simulated with the **degree-hour method**. The user gives annual (or monthly) totals
$Q_{year}$, a heating threshold $T_h$ (default 20 °C) and a cooling threshold $T_c$ (default 25 °C). The hourly air
temperature $T_t$ of the chosen year is fetched from Renewables.ninja (MERRA-2 t2m, local time).

$$
H_t = Q^{heat}_{year}\,\frac{\max(0,\,T_h-T_t)}{\sum_\tau \max(0,\,T_h-T_\tau)},
\qquad
C_t = Q^{cool}_{year}\,\frac{\max(0,\,T_t-T_c)}{\sum_\tau \max(0,\,T_\tau-T_c)}
$$

In monthly mode the sums run over the hours of each month, and each month is scaled to its own total. Heating and
cooling demand are **useful heat and cold** (kWh thermal), not fuel or electricity.

### 3.4 Electricity prices

| Option | Hourly buy price $p_t$ |
|---|---|
| Single tariff | Constant price (default 0.15 €/kWh). |
| Dual tariff | Day price between the start and end hour (default 7–22 h, 0.20 €/kWh), night price otherwise (0.10 €/kWh). |
| By country (market prices) | Day-ahead market price of the selected country, divided by 1,000 (€/MWh → €/kWh). Contains negative hours. |
| Upload CSV | Any hourly series in €/kWh. |

Every option includes the **buy-back factor** $b$ (0 to 1, default 0.6). Exported electricity is paid at the sell price
$s_t = b\,p_t$. The same factor applies to every export, from PV, wind and the battery.

> [!IMPORTANT]
> Day-ahead prices are wholesale prices without network fees, taxes and levies. They vary much more than a retail
> tariff, and they give a battery a strong incentive to buy cheap grid energy and use or sell it later
> ([section 4.6](#46-properties-of-the-solution)).

### 3.5 Technologies

**PV, fetched.** Renewables.ninja PV model for the given year, capacity (kW), system loss (fraction, default 0.1),
tracking (none, single or dual axis), tilt and azimuth (180° = south).

**PV, simulated.** Plane-of-array irradiance $G_t$ (direct + diffuse, W/m²) and air temperature come from
Renewables.ninja (*raw*). The cell temperature uses the NOCT model, and the output includes a temperature coefficient
$\gamma$ (%/°C) and a fixed performance ratio $PR = 0.9$:

$$
T_{cell,t}=T_{air,t}+\frac{NOCT-20}{800}\,G_t,
\qquad
P_t = P_{max}\,\frac{G_t}{1000}\,\Big[1+\frac{\gamma}{100}\,(T_{cell,t}-25)\Big]\,PR
$$

**Wind, fetched.** Renewables.ninja wind model for a turbine type (power curve) and hub height, scaled to the
capacity.

**Wind, simulated.** Wind speed at hub height $v_t$ from Renewables.ninja, with air density $\rho = 1.225$ kg/m³,
power coefficient $C_p = 0.4$ and rotor area $A=\pi r^2$:

$$
P_t=\begin{cases}
\min\!\left(\tfrac12\,\rho\,A\,v_t^3\,C_p,\;P_r\right) & v_{in}\le v_t < v_r\\
P_r & v_r \le v_t < v_{out}\\
0 & \text{otherwise}
\end{cases}
$$

**Solar thermal collector.** Flat-plate collector with a linear efficiency curve (EN 12975 form without the quadratic
term): $\eta_0 = 0.8$, $a_1 = 3.975$ W/(m²·K), heating-water temperature $T_w$ (default 45 °C, 35 °C for floor
heating), collector area $A$, and a loop heat loss $\ell$ (pipes and heat exchanger, default 0.1):

$$
\eta_t=\min\!\Big(1,\max\!\Big(0,\;\eta_0-a_1\,\frac{T_w-T_{air,t}}{G_t}\Big)\Big),
\qquad
Q^{col}_t=\eta_t\,G_t\,A\,(1-\ell)
$$

$Q^{col}_t$ is the heat that reaches the buffer tank. A collector needs a buffer tank: without one, the model cannot
use its heat.

**Battery.** Capacity $E$ (kWh), efficiency $\eta$ (%) applied **on charge and on discharge** (90 % gives 81 %
round trip), rated power $P$ (kW, same for charge and discharge), CAPEX. The battery has no OPEX input.

**Heat pump.** Heating capacity $\bar Q^{h}$ and cooling capacity $\bar Q^{c}$ (kW thermal), COP (heating) and EER
(cooling), both constant over the year. Heating and cooling are modelled as two machines that may run in the same
hour.

**Buffer tank.** Capacity (kWh thermal), rated power (kW thermal, same limit for charge and discharge), heat loss in
%/day (default 1). The loss becomes the hourly retention $r = 1 - \ell_{day}/100/24$.

Every technology dialog also asks for **CapEX (€)** and, except the battery, **OpEX (€/year)**.

### 3.6 Previous system (before the investment)

The *Previous system* dialog describes how heat was supplied before the investment. All electricity is assumed to
have come from the grid. The old heating gives two quantities: the cost of one kWh of heat $c$ (€/kWh heat) and its
CO₂ factor $F_{th}$ (kg/kWh heat):

| Option | $c$ | $F_{th}$ |
|---|---|---|
| By fuel, *Fuels in (kgCO₂/kWh)*: efficiency $\eta_{old}$, fuel price $c_f$ (€/kWh fuel) | $c_f/\eta_{old}$ | $EF_{fuel}/\eta_{old}$ |
| By fuel, *Fuels in (kgCO₂/physical units)*: yearly consumption $V$, price per unit | $V\,c_{unit}/H$ | $V\,EF_{unit}/H$ |
| By system type (list): efficiency, fuel price; factor per kWh delivered | $c_f/\eta_{old}$ | $EF_{system}$ |
| Custom values: efficiency, fuel price, CO₂ factor per kWh fuel | $c_f/\eta_{old}$ | $EF/\eta_{old}$ |

Here $H = \sum_t H_t$ is the annual heating demand. In yearly-consumption mode the old fuel bill is $V\,c_{unit}$
directly.

> [!WARNING]
> If the run covers heating demand but the previous system is missing, or its fuel price is 0, the fuel saving is 0.
> GREENADVISE shows a warning after the run.

### 3.7 CO₂ and externalities

**Grid electricity.** The CO₂ factor $F_{el}$ (kg/kWh) can be set in four ways:

- *by country*, choosing one of five metrics: combined-margin intermittent generation (default), firm
  generation/consumption, or consumption including HV, MV or LV network losses;
- *by fuel type*, divided by the plant efficiency;
- *by system type*;
- *custom* value.

**CO₂ price** $\lambda$ (€/kg, default 0.07). The same value is used for electricity and heat.

**External costs** (health effects of air pollution: particulate matter and human toxicity) are given in €/kWh. They
can be chosen *by country*, *by fuel type* (technology table), or entered as *custom* values, separately for grid
electricity ($h_{el}$) and for the old heating ($h_{th}$). Climate change is valued only through the CO₂ price, so it
is not counted twice.

### 3.8 Run settings

- **Grid power limit** (kW): the maximum of imports plus exports in each hour. The default is *inf*, which means no
  limit.
- **Model type**: *Deterministic* (one year, [chapter 4](#4-optimisation-model)) or *Two-stage stochastic*
  (weather scenarios, [chapter 5](#5-stochastic-model)).
- In each group of the *Select inputs* dialog (PV, wind, thermal demand, electricity demand, price), only one entry
  can be used per run. Technology inputs, CO₂ and external-cost inputs and the previous system are used when
  checked.

### 3.9 Input checks

Before solving, the preparator rejects inputs that would give wrong results or a solver failure:

- buy-back factor outside 0–1;
- negative grid limit, capacities or power ratings;
- battery efficiency not in (0, 100] %;
- buffer loss outside 0–100 %/day;
- COP or EER ≤ 0;
- negative values in any demand or generation series;
- series that do not have 8,760 values.

## 4 Optimisation model

### 4.1 Overview

The model is a **linear programme (LP)** over the hours $t = 1,\dots,8760$, written in Pyomo [4] and solved with the
COIN-OR CBC solver [5]. The capacities are parameters. The decision variables are the hourly energy flows and the
storage states. A deterministic run has 10⁴–10⁵ variables, depending on the technologies, and usually solves in
10–60 s.

<p align="center"><img src="img/tm_energy_flows.png" width="100%" alt="Energy flows"></p>

*Figure 4.1 – Energy flows of the model. Every labelled flow is a non-negative variable per hour.*

The variables exist only for the technologies in the run. For example, without a battery there are no battery flows.
The electric flows are:

| From \ to | Electric load (L) | Heat pump (HP) | Battery (B) | Grid export (G) | Curtailed |
|---|---|---|---|---|---|
| PV, wind (RES) | RES→L | RES→HP (heating, cooling) | RES→B | RES→G | yes |
| Battery (B) | B→L | B→HP (heating, cooling) | – | B→G | – |
| Grid (G) | G→L | G→HP (heating, cooling) | G→B | – | – |

RES stands for each of PV and wind: the model has separate variables `pv_to_load`, `wind_to_load` and so on.
Results and reports add them up.

### 4.2 Constraints

The constraints below hold for every hour $t$ (and every scenario $s$ in the stochastic model).

**Electricity balance of the load** ($U^{el}_t$ = unmet electricity, penalised):

$$
E^{RES\to L}_t+E^{B\to L}_t+E^{G\to L}_t+U^{el}_t = D_t
$$

**Allocation of PV and wind** (each separately; curtailment allowed, penalised):

$$
E^{PV\to L}_t+E^{PV\to B}_t+E^{PV\to G}_t+E^{PV\to HP,h}_t+E^{PV\to HP,c}_t+E^{PV,curt}_t = P^{PV}_t
$$

**Battery.** The charge $C_t = E^{RES\to B}_t + E^{G\to B}_t$ and the discharge
$Q^{dis}_t = E^{B\to L}_t + E^{B\to G}_t + E^{B\to HP}_t$ change the state of energy:

$$
SOE_t = SOE_{t-1} + \eta\,C_t - \frac{Q^{dis}_t}{\eta},\qquad 0\le SOE_t\le E,\qquad SOE_0 = 0.5\,E
$$

$$
C_t \le P\,x_t,\qquad Q^{dis}_t \le P\,(1-x_t),\qquad 0\le x_t\le 1
$$

$x_t$ is the share of the hour used for charging. It is continuous (LP), so charging and discharging in the same hour
is possible in principle. The losses make that unattractive. The final state of energy is free.

**Heat pump.** The heating and cooling output follow from the electricity input:

$$
Q^{HP,h}_t = COP\cdot E^{HP,h}_t \le \bar Q^{h},
\qquad
Q^{HP,c}_t = EER\cdot E^{HP,c}_t \le \bar Q^{c}
$$

$$
E^{HP,h}_t = E^{G\to HP,h}_t + E^{RES\to HP,h}_t + E^{B\to HP,h}_t \qquad(\text{same for cooling})
$$

**Heat balance.** The heat-pump output $Q^{HP,h}_t$ includes the part sent to the buffer tank, so
$Q^{HP\to buf}_t \le Q^{HP,h}_t$. $U^{h}_t$ is the heat the new system does not cover:

$$
Q^{HP,h}_t + Q^{buf\to L}_t + U^{h}_t = H_t + Q^{HP\to buf}_t
$$

**Cooling balance:** $Q^{HP,c}_t + U^{c}_t = C^{dem}_t$.

**Solar collector:** $Q^{col\to buf}_t + Q^{col,curt}_t = Q^{col}_t$.

**Buffer tank** (retention $r$, rated power $P_{buf}$, capacity $\bar S$):

$$
S_t = r\,S_{t-1} + Q^{HP\to buf}_t + Q^{col\to buf}_t - Q^{buf\to L}_t,
\qquad 0 \le S_t \le \bar S,\qquad S_0 = 0.5\,\bar S
$$

$$
Q^{HP\to buf}_t + Q^{col\to buf}_t \le P_{buf},\qquad Q^{buf\to L}_t \le P_{buf}
$$

**Grid connection limit:** imports and exports together stay within the limit $P_{grid}$:

$$
E^{G\to L}_t + E^{G\to B}_t + E^{G\to HP}_t + E^{RES\to G}_t + E^{B\to G}_t \le P_{grid}
$$

### 4.3 Objective function

$$
\begin{aligned}
\max\;\sum_{t=1}^{8760}\Big[\,
&p_t\big(E^{RES\to L}_t+E^{RES\to HP}_t+E^{B\to L}_t+E^{B\to HP}_t\big)
+ b\,p_t\big(E^{RES\to G}_t+E^{B\to G}_t\big)\\
&- p_t\big(E^{G\to B}_t+E^{G\to HP}_t\big)
+ c\,Q^{col\to buf}_t\Big]\\
&- M_u\sum_t\big(U^{el}_t+U^{h}_t+U^{c}_t\big)
- M_c\sum_t\big(E^{curt}_t+Q^{col,curt}_t\big)
\end{aligned}
$$

with $M_u = M_c = 10{,}000$ €/kWh, and $c$ the cost of one kWh of heat from the old heating
([section 3.6](#36-previous-system-before-the-investment)). In the code the terms are listed in the table
`OBJECTIVE_TERMS` in `core/model_builder.py`:

| Term | Price | Sign | Meaning |
|---|---|---|---|
| RES→L, B→L | $p_t$ | + | own electricity replaces grid electricity for the load |
| RES→HP, B→HP (heating and cooling) | $p_t$ | + | own electricity runs the heat pump |
| RES→G, B→G | $b\,p_t$ | + | exports earn the sell price |
| G→B, G→HP (heating and cooling) | $p_t$ | − | new grid purchases caused by the investment |
| collector→buffer | $c$ | + | collector heat replaces heat from the old heating |
| unmet electricity, heat, cold | $M_u$ | − | penalty: demand must be met |
| curtailed PV, wind, collector heat | $M_c$ | − | penalty: available generation should be used |

**Why the objective has this form.**

- **Self-consumption first.** The model is meant to use PV and battery energy on site, for the load and for the heat
  pump, before exporting. Own use of electricity is valued at the full buy price $p_t$, exports only at $b\,p_t$.
- **G→L is not in the objective.** Grid electricity bought for the load is the remainder. It is paid both with and
  without the investment, so it does not affect the comparison.
- **RES→HP and B→HP are valued at the grid price.** Each kWh of own electricity in the heat pump replaces one kWh that
  would otherwise come from the grid. This keeps the heat pump on own energy when it is available.
- **The collector is valued at $c$,** the cost of the heat it replaces. With this term, collector heat is preferred
  to heat-pump heat when both are available.
- **No CAPEX and no wear term.** The capacities are fixed, so CAPEX is a constant. Investment figures are added after
  the optimisation (chapter 6).
- **High penalties** make unmet demand and curtailment a last resort. They appear only when the system cannot do
  otherwise, for example when the grid limit is too low, or the heat pump plus buffer is too small for the coldest
  hours.

> [!NOTE]
> The objective guides the **dispatch**. It is not the reported annual benefit. The reported benefit
> ([section 6.2](#62-annual-benefit)) is the difference between the energy bills with and without the investment,
> and it is computed from the optimal flows.

### 4.4 Solver and status

CBC runs with a time limit of 300 s for deterministic runs and 1,800 s for stochastic runs, with a relative gap of
1 %. The stochastic runs also use primal simplex and full scaling. A run is accepted only when the solver reports
*optimal*. Any other status (infeasible, time limit) is shown as an error, and no results are reported.

### 4.5 Model size

Each technology adds 8,760 variables per flow. A system with PV, battery, heat pump and buffer has about 20 flow
variables per hour, which is roughly 175,000 variables and a similar number of constraints. A stochastic run with
10 scenarios is ten times larger.

### 4.6 Properties of the solution

- **Flat price, battery:** the battery charges only from PV and wind. Buying grid energy at $p$ to use it later at
  $p$ loses the round-trip losses.
- **Varying price (dual tariff, day-ahead), battery:** the battery may buy grid energy in cheap hours and use or sell
  it in expensive hours (arbitrage). This is optimal under the given prices, and it shows in the results as G→B.
- **Negative prices:** buying at a negative price earns money, and exporting costs money. The model uses both when
  it can.
- **Battery and heat pump, grid energy routed through the battery.** B→HP is valued at $+p_t$ in the objective
  (section 4.3). One kWh bought for the battery therefore costs $p$ but returns $\eta^2 p$ when it runs the heat pump,
  a net objective value of $-(1-\eta^2)\,p$, while one kWh bought directly for the heat pump costs $-p$. When PV and
  the battery cannot cover the heat pump, the model buys the missing energy through the battery, also at a flat
  price. The bill pays $p/\eta^2$ per kWh that reaches the heat pump instead of $p$. Example (Getting Started,
  Task 5 with the battery): 1,034 kWh grid → battery (155.14 €). The same energy bought directly would cost about
  29 € less per year. The behaviour follows from the agreed objective and is kept on purpose: it makes the battery
  serve the heat pump with own energy first. The reported benefit and the bill check include the extra cost.
- **Alternative optima:** with constant prices many dispatch schedules have the same objective value. Two solver
  runs can then show slightly different flows with identical totals.
- **End of year:** storage starts half full, and its final state is free. A run may end with the storage empty.

## 5 Stochastic model

### 5.1 Purpose

A deterministic run uses one weather year. The stochastic model shows how the result changes with the weather: it
solves the same system for ten representative weather years and reports the expected value and the spread of the
annual benefit.

<p align="center"><img src="img/tm_stochastic_pipeline.png" width="100%" alt="Stochastic pipeline"></p>

*Figure 5.1 – Scenario generation and the stochastic run.*

### 5.2 Historical data

When PV or wind is fetched or simulated, GREENADVISE downloads (or reads from the cache) **20 years (2003–2022)** of
hourly PV and wind output for the configured system and location, plus the air temperature. A first run for a new
location costs about 40 API requests. After that, the data are cached.

### 5.3 Scenario generation

1. **Daily profiles.** Each year is reduced to 365 daily values per variable: daily sums of PV and wind, and the daily
   mean temperature. The values are normalised to [0, 1]. Four seasonal mean daily shapes (DJF, MAM, JJA, SON) are
   kept as diurnal templates.
2. **LSTM-VAE.** A variational autoencoder with a bidirectional LSTM encoder, temporal attention and an LSTM decoder
   is trained on the normalised years, with day-of-year encoding, data augmentation and cyclical KL annealing [7]. It
   is trained once per location, set of years and data, and cached in `models/lstm_vae_weights.pt`. In V1.2.4 it
   supplies the normalisation parameters and the diurnal templates. Its own Monte Carlo samples are **not used**:
   with 20 training years the latent space collapses, and the samples become nearly identical. If PyTorch is not
   available, the same parameters are computed with NumPy.
3. **Bootstrap, 1,000 samples.** Each sample is built from the real years with one of three strategies, chosen at
   random:
   - a copy of one year;
   - a season mix, with each season taken from a randomly chosen year;
   - a cross-variable mix, with PV from one year and wind and temperature from another.

   Each variable is then scaled by a factor drawn from N(1, 0.07), clipped to [0.78, 1.22].
4. **Reduction to 10 scenarios.** Heitsch–Römisch backward reduction [6] is applied to features made of monthly means
   and standard deviations (72 features). It repeatedly removes the scenario with the smallest
   probability × distance to its nearest neighbour, and gives its probability to that neighbour.
5. **Tail scenarios.** If the best and worst samples by annual PV + wind energy are not represented within 5 % of the
   range, they replace the most central scenarios. Each gets half of the freed probability (at least 1/40), and the
   probabilities are normalised again.
6. **Hourly reconstruction.** Each daily value is spread over the hours with the seasonal template: PV and wind are
   scaled to the daily total, and temperature is shifted to the daily mean.

Only PV and wind vary between the scenarios. Prices, demand and collector heat are the same in every scenario.

**Uploaded data.** If PV and wind are not fetched or simulated, scenarios come from the uploaded stochastic columns
(up to five). Simulated demand and prices then get small random variations: normal noise of 2 % of the hourly
value on demand and of 0.005 €/kWh on prices. Simulated heating and cooling demand use the temperature of
neighbouring years.

### 5.4 Stochastic LP

The LP of chapter 4 is built once per scenario $s$ with its own series, and the objectives are weighted by the scenario
probabilities $\pi_s$:

$$
\max \sum_{s=1}^{10}\pi_s\,J_s(\text{flows}_s)
$$

The model has no first-stage variables shared by the scenarios (no non-anticipativity constraints). Each scenario
therefore has its own optimal dispatch, and the result is a **wait-and-see** solution: the expected value of ten
perfect-foresight years.

### 5.5 Reported statistics

| Statistic | Definition |
|---|---|
| Expected annual benefit (SS) | $\sum_s \pi_s B_s$, with $B_s$ the annual benefit (section 6.2) of scenario $s$ |
| Best / worst | $\max_s B_s$, $\min_s B_s$ |
| P10 / P90 | 10th and 90th percentile of the ten $B_s$, unweighted. Eight of ten scenarios lie between them. |
| EV | Annual benefit of a deterministic run on the probability-weighted mean scenario |
| EEV | The EV dispatch replayed on every scenario (simplified replay, see below), weighted by $\pi_s$ |
| VSS | SS − EEV |

The hourly series shown in the result panels for a stochastic run are probability-weighted averages over the
scenarios.

> [!CAUTION]
> The EEV replay is a simplified forward simulation. It keeps the EV battery and heat-pump schedule, clips the
> battery to its limits, and settles the rest with the grid. It is not an LP, so EEV can exceed SS and VSS can be
> negative (Getting Started, Task 4: VSS = −31 €). Read VSS as an indication only
> ([section 9](#9-limitations-and-known-issues)).

## 6 Reported results

All reported numbers are computed in `core/kpi.py` from the optimal hourly flows of the run. Sums are over the
8,760 hours.

### 6.1 Energy terms

| Term | Result series added |
|---|---|
| RES→L | PV → Load + Wind → Load |
| RES→HP | PV and wind → heat pump, heating and cooling |
| RES→B | PV → Battery + Wind → Battery |
| RES→G | PV → Grid + Wind → Grid |
| B→L, B→HP, B→G | battery discharge to load, heat pump (heating and cooling), grid |
| G→L, G→HP, G→B | grid imports to load, heat pump (heating and cooling), battery |
| RES curtailed | PV Lost + Wind Lost |
| Unmet electricity / heating / cooling | the unmet-demand variables |

### 6.2 Annual benefit

The **annual benefit** $B$ is the amount by which the yearly energy bill falls because of the investment: the
electricity bill plus the fuel bill of the old heating. It is the basis of ROI and payback.

$$
\begin{aligned}
B = {}&\underbrace{(H-U)\,c}_{\text{fuel saving}}
+ \underbrace{\sum_t p_t\big(E^{RES\to L}_t+E^{B\to L}_t\big)}_{\text{electricity savings}}
+ \underbrace{\sum_t b\,p_t\big(E^{RES\to G}_t+E^{B\to G}_t\big)}_{\text{earnings}}\\
&- \underbrace{\sum_t p_t\big(E^{G\to HP}_t+E^{G\to B}_t\big)}_{\text{costs}}
\;\Big[-\sum_t p_t\,U^{el}_t\Big]
\end{aligned}
$$

- $H$ is the annual heating demand, $U = \sum_t U^h_t$ the heat the new system does not cover, and $c$ the cost per
  kWh of heat of the old heating. $(H-U)$ is the heat delivered by the new system, and its fuel is no longer bought.
- The bracketed term appears only when electricity demand is left unmet. That energy is counted as bought.
- **Not in B:**
  - G→L is on both bills.
  - RES→HP and B→HP are already counted: the heat they produce is valued by the fuel saving.
  - RES→B is counted when the battery discharges.
  - The fuel for $U$ is on both bills.

The fuel saving is shown as two lines, *heat from the heat pump* and *heat from the solar collector*. Heat from the
buffer tank is split in proportion to what each source put into the tank over the year:

$$
Q^{col}_{deliv} = \min\!\Big(Q^{buf\to L}\,\frac{Q^{col\to buf}}{Q^{HP\to buf}+Q^{col\to buf}},\;H-U\Big),
\qquad
Q^{HP}_{deliv} = (H-U) - Q^{col}_{deliv}
$$

The financial panel lists the lines of $B$:

| Line | Formula |
|---|---|
| Fuel saving: heat from the heat pump | $Q^{HP}_{deliv}\,c$ |
| Fuel saving: heat from the solar collector | $Q^{col}_{deliv}\,c$ |
| Savings: RES → Load | $\sum p_t E^{RES\to L}_t$ |
| Savings: Battery → Load | $\sum p_t E^{B\to L}_t$ |
| Earnings: RES → Grid | $\sum b\,p_t E^{RES\to G}_t$ |
| Earnings: Battery → Grid | $\sum b\,p_t E^{B\to G}_t$ |
| Cost: Grid → Heat Pump (heating / cooling) | $-\sum p_t E^{G\to HP}_t$ |
| Cost: Grid → Battery | $-\sum p_t E^{G\to B}_t$ |
| **Annual benefit** | sum of the lines |

Lines of technologies that are not in the run are hidden.

### 6.3 Bill check

The financial panel also shows a **check** that is computed independently, from the two bills:

$$
\text{Bill}_{without} = \sum_t p_t D_t + H\,c
$$

$$
\text{Bill}_{with} = \sum_t p_t\big(E^{G\to L}_t+E^{G\to HP}_t+E^{G\to B}_t+U^{el}_t\big)
- \sum_t b\,p_t\big(E^{RES\to G}_t+E^{B\to G}_t\big) + U\,c
$$

Because of the electricity balance $D_t = E^{RES\to L}_t+E^{B\to L}_t+E^{G\to L}_t+U^{el}_t$,
$\text{Bill}_{without}-\text{Bill}_{with} = B$ exactly. The test suite checks this identity for every reference case.

### 6.4 Investment, ROI and payback

$$
CAPEX = \sum_{i\neq \text{battery}} CAPEX_i + 2\cdot CAPEX_{battery},
\qquad
OPEX = \sum_{i\neq \text{battery}} OPEX_i
$$

$$
ROI_{20} = \frac{20\,(B-OPEX) - CAPEX}{CAPEX}\cdot 100\,\%,
\qquad
\text{Payback} = \frac{CAPEX}{B-OPEX}
$$

- The battery CAPEX is counted twice: one replacement within 20 years.
- $ROI_{20}$ is the **total** return over 20 years, not an annual rate. A value of 0 % means the investment is just
  paid back after 20 years.
- The payback is ∞ when $B \le OPEX$.
- The panel also shows the 20-year totals: OPEX, cost (CAPEX + OPEX), benefit, and benefit − OPEX.

### 6.5 Energy performance

$$
SS = 1-\frac{\sum_t\big(E^{G\to L}_t+E^{G\to HP}_t+E^{G\to B}_t\big)}{D+E_{HP}},
\qquad
RSC = \frac{\sum_t\big(E^{RES\to L}_t+E^{RES\to HP}_t+E^{RES\to B}_t\big)}{\sum_t \big(P^{PV}_t+P^{wind}_t\big)}
$$

- **Self-sufficiency** $SS$ is the share of the electricity demand covered by own supply. The demand is the load $D$
  plus the heat-pump electricity $E_{HP}$. The measure is *gross*: all imports count, including grid → battery, and
  exports are not netted. *Demand imported from the grid* is $1-SS$.
- **RES self-consumption** $RSC$ is the share of the renewable generation used on site. Curtailed energy is included
  in the generation.
- **Annual heating cost:** the old fuel bill $H\,c$ before, and after, the fuel still used for $U$ plus the grid
  electricity for heat-pump heating.

### 6.6 CO₂

The CO₂ saved is counted per term. Grid electricity uses $F_{el}$, the old heating $F_{th}$:

| Term | kg CO₂ | Sign |
|---|---|---|
| old heating no longer used | $(H-U)\,F_{th}$ (yearly mode: the same share of the yearly CO₂) | avoided (+) |
| RES → Load | $E^{RES\to L}\,F_{el}$ | avoided (+) |
| Battery → Load | $E^{B\to L}\,F_{el}$ | avoided (+) |
| Grid → Heat Pump | $E^{G\to HP}\,F_{el}$ | added (−) |
| Grid → Battery | $E^{G\to B}\,F_{el}$ | added (−) |

$$
CO_2^{before} = D\,F_{el} + H\,F_{th},
\qquad
CO_2^{after} = \big(E^{G\to L}+E^{G\to HP}+E^{G\to B}+U^{el}\big)F_{el} + U\,F_{th}
$$

- **CO₂ saved** is the sum of the terms, which equals before − after.
- **CO₂ reduction** = saved / before.
- **Value of the CO₂ saved** = saved × $\lambda$.
- **Exports are not credited.** Exported energy may displace generation elsewhere. That amount is shown as an
  *Info: export credit, not included* line only.

### 6.7 External costs

**Health benefit** (particulate matter + human toxicity) uses the same terms as CO₂, with the factors $h_{el}$ and
$h_{th}$ (€/kWh):

$$
\text{Health} = (H-U)\,h_{th} + \big(E^{RES\to L}+E^{B\to L}-E^{G\to HP}-E^{G\to B}\big)\,h_{el}
$$

The report table *External costs per year* shows each category before and after the investment, and the difference:

| Category | Before | After |
|---|---|---|
| Climate change | $CO_2^{before}\,\lambda$ | $CO_2^{after}\,\lambda$ |
| Particulate matter, toxicity (each) | $D\,h_{el} + H\,h_{th}$ | $(\text{grid imports} + U^{el})\,h_{el} + U\,h_{th}$ |

The saved total equals the value of the CO₂ saved plus the health benefit. Climate change is counted once.

### 6.8 Warnings and diagnostics

After a run, GREENADVISE shows a message, and the report adds a diagnostic line, when:

- part of the electricity, heating or cooling demand is unmet (the value is given in kWh);
- generation is curtailed;
- heating demand is given but no heat pump or collector supplies it;
- the previous system is missing, or its fuel price is 0;
- a yearly fuel consumption is entered but the run has no heating demand.

### 6.9 Where the numbers appear

<p align="center"><img src="img/tm_results_window.png" width="100%" alt="Result view"></p>

*Figure 6.1 – Result view: analysis report (centre), financial and CO₂ panels, result series (right).*

| Place | Content |
|---|---|
| **Financial analysis** panel | Lines of $B$ (6.2), bill check (6.3), OPEX per technology, CAPEX, 20-year totals, ROI, payback, self-sufficiency, RES self-consumption, unmet and curtailed energy, warnings. |
| **CO₂ emissions** panel | CO₂ per term, before and after, saved, reduction, CO₂ price and value, health benefit, factors. |
| **Analysis report** | Headline cards; three pie charts (self-sufficiency, annual benefit by kind, CO₂ balance); bar chart *Annual benefit by term*; numbered sections: Profitability, Energy performance, Annual financial summary, System diagnostics, Stochastic (if used), CO₂ and health, External costs per year; *About these numbers*. Numbers are highlighted by meaning: blue = investment, green = savings and benefits, orange = costs, red = failures. |
| **Optimization results** | Every hourly series of the run (flows, storage states, demands, prices), grouped; plots with week, month or year views. |
| **Export to Excel** | *Optimization* (hourly series), *Financial Summary* (with energy per term), *Emissions Summary*, *CO₂ Emissions*, *External Cost*, the input series, *INPUT* (all inputs), *Information* (units and descriptions). |

### 6.10 Battery size sweep

The model type **Battery size sweep (deterministic)** repeats the deterministic run (section 4) over a grid of
battery capacities $E$ and powers $P$: capacity from *From* to *To* in steps (default 0 to twice the entered
capacity, or 0 to 20 kWh, step 1 kWh), power from 0.5 to 20 kW (default step 2 kW, the last value is always *To*).
Every capacity above 0 is run with every power; $E = 0$ is run once, without a battery (no CAPEX, no battery
variables). At most 1,000 runs. A battery saved with **Sweep optimization** in *Storage → Battery* needs only its
efficiency; it can be used by a sweep only.

**The LP is not changed.** The battery capacity and power are mutable parameters of the model. The model with a
battery is built, solved and written to an LP file once; for every further point only the numbers of the battery
capacity (state bound, start state $0.5\,E$, section 4.2) and power (charge and discharge limits) are replaced in that
file before CBC solves it with the same options as an ordinary run. Each point gives exactly the result of an ordinary
run of that battery (tested, also for a system with every technology). Per point of a PV + battery system this takes
about 1.9 s instead of 4–5 s: building the model (0.8 s) and writing the LP file (1.5 s) are no longer repeated.

For each point the battery CAPEX is

$$
CAPEX_{battery}(E,P) = c_E\,E + c_P\,P
$$

with the sweep's **CapEX** per kWh $c_E$ (default 400 €/kWh) and per kW $c_P$ (default 0 €/kW); it replaces the CapEX
of the battery dialog. With $c_P = 0$ more power is never worse, so the best power is the largest one tried; enter
a cost per kW (inverter) to find the best power.

From each run the reported numbers of section 6 are taken as they are (never the objective value, section 4.3):

$$
NET_{20}(E,P) = 20\,\big(B(E,P)-OPEX\big) - CAPEX(E,P),
\qquad
\Delta B(E,P) = B(E,P) - B(0)
$$

with $CAPEX(E,P)$ as in 6.4 (battery counted twice, other technologies included). $NET_{20}$ is the numerator of
$ROI_{20}$, so ROI and payback of a point are those of section 6.4. The **most profitable battery** is the point with
the largest $NET_{20}$; the capacities that reach within 5 % of it (relative to its absolute value) at some power are
reported as the flat range. The CAPEX of the other technologies is the same for every point: it moves $NET_{20}$ and
ROI, not the position of the best battery. $\Delta B$, the *battery benefit*, shows what the battery alone adds.

The results window gives the best capacity and power, a chart of $NET_{20}$ per capacity (at its best power), a map
of $NET_{20}$ over capacity × power, and a table (capacity, power, annual benefit, battery benefit, battery CapEX,
net 20 y, ROI, payback, self-sufficiency, cycles/year = discharged energy / $E$). **Open selected battery as run**
solves that point as an ordinary run, whose Financial panel shows the same numbers. **Export to Excel** writes the
sheets *Sweep settings* and *Sweep results*.

Limitations:

- **Perfect foresight:** the dispatch of each point knows the whole year in advance (section 4), so the recommended
  size is an upper bound.
- **No degradation and no discounting**; the cycles per year help judge whether the battery lasts the 20 years.
- **Battery and heat pump:** the grid energy routed through the battery (section 4.6) can lower the reported benefit
  of larger batteries. A point with a lower reported benefit than a smaller one is shown as computed.
- **Duration:** one solve per point, about 2–8 s each depending on the system; the setup dialog shows the number of
  runs and the expected time.

## 7 Worked example

This chapter follows one run from the optimal flows to every reported number. It is Task 5 of the *Getting Started*
manual: Zagreb, weather year 2023, PV 6 kW, heat pump 6 kW (COP 3.5), no battery. All results below are those of
V1.2.4 and can be recomputed with a calculator from the energy terms in table 7.2.

### 7.1 Inputs

| Input | Value | Symbol |
|---|---|---|
| Electricity demand | 4,000 kWh/year, simulated base curve | $D$ |
| PV | 6 kW, fetched (tilt 30°, azimuth 180°, loss 0.1), 7,754.67 kWh/year; CAPEX 6,000 €, OPEX 60 €/year | $P^{PV}$ |
| Heating demand | 9,000 kWh/year, simulated from 2023 temperatures, no cooling | $H$ |
| Heat pump | 6 kW heating, COP 3.5; CAPEX 7,000 €, OPEX 100 €/year | |
| Price | single tariff 0.15 €/kWh, buy-back factor 0.6 | $p$, $b$ |
| Previous system | natural gas, efficiency 0.9, 0.06 €/kWh fuel, 0.20196 kg CO₂/kWh fuel | |
| Grid electricity | Croatia: 0.327 kg CO₂/kWh; particulate matter 3.11448 €/MWh, toxicity 0 | $F_{el}$, $h_{el}$ |
| Old heating, external costs | Croatia: particulate matter 46.56509 €/MWh, toxicity 10.06395 €/MWh | $h_{th}$ |
| CO₂ price | 0.07 €/kg | $\lambda$ |

Derived values:

$$
c = \frac{0.06}{0.9} = 0.0\overline{6}\ \text{€/kWh}_{heat},\qquad
F_{th} = \frac{0.20196}{0.9} = 0.2244\ \text{kg/kWh}_{heat},\qquad
b\,p = 0.09\ \text{€/kWh}
$$

$h_{el} = 0.00311448$ €/kWh and $h_{th} = 0.04656509 + 0.01006395 = 0.05662904$ €/kWh. The factors of the old heating
are applied per kWh of heat delivered. Country factors are used as listed; only custom factors are divided by the
efficiency (section 3.7).

### 7.2 Optimal energy flows

| Term | kWh/year | Check |
|---|---|---|
| RES → Load | 1,359.20 | |
| RES → Heat pump | 709.26 | |
| RES → Grid | 5,686.22 | PV: 1,359.20 + 709.26 + 5,686.22 = 7,754.67 (no curtailment) |
| Grid → Load | 2,640.80 | load: 1,359.20 + 2,640.80 = 4,000 |
| Grid → Heat pump (heating) | 1,862.17 | heat pump: 709.26 + 1,862.17 = 2,571.43 = 9,000 / 3.5 |
| Heat delivered by the heat pump | 9,000 | $U = 0$: all heating demand is met |

The heat pump runs whenever there is heating demand. PV covers 28 % of its electricity.
At a flat price, RES → Load and RES → Heat pump have the same value in the objective, so the split of PV between them
in a given hour is one of several equally good solutions (section 4.6).

### 7.3 Annual benefit and bill check

| Line | Calculation | €/year |
|---|---|---|
| Fuel saving: heat from the heat pump | $(H-U)\,c$ = 9,000 × 0.0667 | 600.00 |
| Savings: RES → Load | 1,359.20 × 0.15 | 203.88 |
| Earnings: RES → Grid | 5,686.22 × 0.09 | 511.76 |
| Cost: Grid → Heat Pump (heating) | −1,862.17 × 0.15 | −279.33 |
| **Annual benefit $B$** | | **1,036.31** |
| Info: Grid → Load (not in $B$) | 2,640.80 × 0.15 | 396.12 |

$$
\text{Bill}_{without} = 4{,}000 \times 0.15 + 9{,}000 \times 0.0\overline{6} = 600.00 + 600.00 = 1{,}200.00\ \text{€}
$$

$$
\text{Bill}_{with} = (2{,}640.80 + 1{,}862.17)\times 0.15 - 5{,}686.22 \times 0.09 = 675.45 - 511.76 = 163.69\ \text{€}
$$

$$
\text{Bill}_{without} - \text{Bill}_{with} = 1{,}036.31\ \text{€} = B
$$

The PV electricity used by the heat pump (709.26 kWh) does not appear as a line. Its value is part of the fuel saving:
without it, the heat pump would have bought those 709.26 kWh from the grid, and the cost line would be 106.39 € higher.

### 7.4 Investment indicators

$$
CAPEX = 6{,}000 + 7{,}000 = 13{,}000\ \text{€},\qquad OPEX = 60 + 100 = 160\ \text{€/year}
$$

$$
ROI_{20} = \frac{20\,(1{,}036.31-160) - 13{,}000}{13{,}000} = \frac{17{,}526.26 - 13{,}000}{13{,}000} = 34.82\ \%
$$

$$
\text{Payback} = \frac{13{,}000}{1{,}036.31 - 160} = \frac{13{,}000}{876.31} = 14.83\ \text{years}
$$

The 20-year totals in the financial panel: OPEX 3,200 €, total cost 16,200 €, benefit 20,726.26 €, benefit − OPEX
17,526.26 €.

### 7.5 Energy performance

$$
SS = 1 - \frac{2{,}640.80 + 1{,}862.17}{4{,}000 + 2{,}571.43} = 1 - \frac{4{,}502.97}{6{,}571.43} = 31.48\ \%
$$

$$
RSC = \frac{1{,}359.20 + 709.26}{7{,}754.67} = 26.67\ \%
$$

The same PV system without the heat pump (Getting Started, Task 1) has $SS$ = 38.32 %: the heat pump adds 2,571 kWh
of demand, mostly in winter.

### 7.6 CO₂ and external costs

| Term | Calculation | kg CO₂/year |
|---|---|---|
| Old heating no longer used | 9,000 × 0.2244 | 2,019.60 |
| RES → Load | 1,359.20 × 0.327 | 444.46 |
| Grid → Heat Pump | −1,862.17 × 0.327 | −608.93 |
| **CO₂ saved** | | **1,855.13** |

$CO_2^{before}$ = 4,000 × 0.327 + 9,000 × 0.2244 = 3,327.60 kg and $CO_2^{after}$ = 4,502.97 × 0.327 = 1,472.47 kg, so
before − after = 1,855.13 kg, a reduction of 55.75 %. The value of the CO₂ saved is 1,855.13 × 0.07 = 129.86 €.
The 5,686 kWh exported are not credited: the line *Info: export credit, not included* shows 1,859.39 kg.

$$
\text{Health} = 9{,}000 \times 0.05662904 + (1{,}359.20 - 1{,}862.17)\times 0.00311448 = 509.66 - 1.57 = 508.09\ \text{€}
$$

| External costs per year | Before | After | Saved |
|---|---|---|---|
| Climate change | 3,327.60 × 0.07 = 232.93 € | 1,472.47 × 0.07 = 103.07 € | 129.86 € |
| Particulate matter | 4,000 × 0.00311 + 9,000 × 0.04657 = 431.54 € | 4,502.97 × 0.00311 = 14.02 € | 417.52 € |
| Human toxicity | 9,000 × 0.01006 = 90.58 € | 0 € | 90.58 € |
| **Total** | **755.05 €** | **117.09 €** | **637.96 €** |

The saved total equals the value of the CO₂ saved plus the health benefit (129.86 + 508.09 = 637.95 €; the last digit
differs by rounding).

## 8 Verification and tests

The tests use Python's `unittest`, because the portable interpreter has no pytest. Run them from the repository root:

```
python -m unittest discover -s tests -v
```

| Suite | What it checks |
|---|---|
| `test_regression.py` | Reference cases (PV, battery, heat pump with and without buffer, collector, wind, prices, stochastic) against the stored results in `tests/reference/` (current reference set: `harness.CURRENT`). |
| `test_r1_model.py`, `test_r1b_benefit.py` | Objective terms, the annual benefit = bill check identity in every case, the fuel-saving split, the buffer tank balance hour by hour. |
| `test_r2_structure.py` | One LP for both model types; stochastic reference case. |
| `test_r3_data.py` | Renewables.ninja client (with faked HTTP), cache, CSV upload parser, collector model. |
| `test_r0_safety.py` | Error handling, input parsing, no message box from worker threads. |
| `test_ui*.py`, `test_option_b.py`, `test_select_inputs.py` | Result panels, report content, dialogs, start screen, input selection. |

`tests/harness.py` builds the inputs of every reference case without the GUI. It solves them with the same code as
the application, and it runs Qt off screen with a temporary settings folder. `tests/make_reference.py` writes a new
reference set after an intended model change. Every difference to the previous set must be explained before it is
accepted.

## 9 Limitations and known issues

| Topic | Description |
|---|---|
| Time zone of PV and wind | Renewables.ninja PV and wind are in UTC, prices and temperature in local time. PV is shifted by 1–2 h against the price profile. This matters most with day-ahead prices. |
| Perfect foresight | One year is optimised at once with known demand, weather and prices. Real operation achieves less. |
| No sizing | Capacities are inputs. Compare sizes by repeated runs. |
| Simple economics | No discounting, inflation or price escalation. Battery CAPEX × 2 stands in for a replacement. |
| Battery | No degradation and no minimum state of charge. The efficiency applies in both directions. Charging and discharging in the same hour is not excluded by an integer variable. |
| Heat pump | COP and EER are constant (no dependence on outdoor or supply temperature). |
| Grid limit | One limit for imports + exports together. |
| Emission factors | One constant grid factor for the year. A CO₂ price does not change the timing of the dispatch, and CO₂ and health costs are not in the objective. |
| Stochastic | Only PV and wind vary. Wait-and-see solution (no non-anticipativity). The LSTM-VAE samples are not used (bootstrap instead). Scenario sampling is not seeded, so repeated runs differ slightly. EEV/VSS use a simplified replay. |
| Collector | Linear efficiency curve, no incidence-angle modifier, no stagnation. |
| Data year | The fetch dialogs offer one data year (2023). The shipped cache holds Zagreb 2003–2022 for stochastic runs. |

## 10 Developer notes

**Adding a flow to the objective.** Create the variable in `model_builder.build_variables`, add it to the relevant
constraints in `add_constraints`, and add one row to `OBJECTIVE_TERMS` (name, price key, sign). The deterministic and
stochastic models both use the change.

**Adding a reported number.** Add it in `core/kpi.py` (`financials` or `emissions`). Keys that start with `_` are
internal. Format and group it in `core/report.py`. The panels, the report and the Excel export read it from
`RunResult`. Add a test case to `tests/harness.py` if the change affects numbers, then run `make_reference.py` and
explain every difference.

**Adding a technology.** Add the dialog (`ui/toolbar_buttons.py`), the workspace keys, the mapping in
`ui/run_setup.py`, the preparator fields in `optimization/deterministic.py`, the model parts and the KPI lines. Then
add the CAPEX/OPEX key to `kpi.TECH_KEYS`.

**Rules that keep the numbers consistent.**

- One LP for both model types (`model_builder.py`).
- One definition of every reported number (`kpi.py`).
- The annual benefit must equal the bill check in every test case.
- Never log or print the Renewables.ninja API key.

**Screenshots and GUI checks.** `tools/tour` drives the real application off screen and saves screenshots. It never
captures the user's screen.

## 11 References

1. S. Pfenninger, I. Staffell (2016). Long-term patterns of European PV output using 30 years of validated hourly
   reanalysis and satellite data. *Energy* 114, 1251–1265.
2. I. Staffell, S. Pfenninger (2016). Using bias-corrected reanalysis to simulate current and future wind power
   output. *Energy* 114, 1224–1239.
3. R. Gelaro et al. (2017). The Modern-Era Retrospective Analysis for Research and Applications, Version 2 (MERRA-2).
   *Journal of Climate* 30, 5419–5454.
4. M. L. Bynum, G. A. Hackebeil, W. E. Hart et al. (2021). *Pyomo — Optimization Modeling in Python*, 3rd ed.
   Springer.
5. J. Forrest et al. COIN-OR Branch and Cut (CBC) solver. https://github.com/coin-or/Cbc
6. H. Heitsch, W. Römisch (2003). Scenario reduction algorithms in stochastic programming. *Computational
   Optimization and Applications* 24, 187–206.
7. H. Fu et al. (2019). Cyclical annealing schedule: a simple approach to mitigating KL vanishing. *NAACL-HLT 2019*.
8. ENTSO-E Transparency Platform, day-ahead prices. https://transparency.entsoe.eu
9. IPCC (2006). *2006 IPCC Guidelines for National Greenhouse Gas Inventories*, Volume 2, Energy.

## Appendix A Symbols

| Symbol | Meaning | Unit |
|---|---|---|
| $t$, $s$ | hour (1…8,760), scenario | – |
| $p_t$, $b$, $s_t=b\,p_t$ | buy price, buy-back factor, sell price | €/kWh, –, €/kWh |
| $D_t$, $D$ | electricity demand (hourly, annual) | kWh |
| $H_t$, $H$; $C^{dem}_t$ | heating demand; cooling demand | kWh thermal |
| $U$, $U^{el}$, $U^{c}$ | unmet heating, electricity, cooling | kWh |
| $E^{X\to Y}_t$ | electricity from X to Y in hour t (RES, B, G, L, HP) | kWh |
| $Q^{X\to Y}_t$ | heat from X to Y (HP, col, buf, L) | kWh thermal |
| $E$, $\eta$, $P$, $SOE_t$ | battery capacity, efficiency per direction, rated power, state of energy | kWh, –, kW, kWh |
| $COP$, $EER$, $\bar Q^h$, $\bar Q^c$ | heat-pump efficiencies and capacities | –, kW thermal |
| $\bar S$, $S_t$, $r$, $P_{buf}$ | buffer capacity, state, hourly retention, rated power | kWh, kWh, –, kW |
| $c$ | cost of one kWh of heat from the old heating | €/kWh heat |
| $F_{el}$, $F_{th}$ | CO₂ factor of grid electricity, of old heating | kg/kWh |
| $\lambda$ | CO₂ price | €/kg |
| $h_{el}$, $h_{th}$ | external (health) cost factors | €/kWh |
| $E_{HP}$ | total heat-pump electricity | kWh |
| $M_u$, $M_c$ | penalty for unmet demand, curtailment | €/kWh |
| $\pi_s$ | scenario probability | – |

## Appendix B Result series

| Series (as listed in *Optimization results*) | Meaning |
|---|---|
| PV Generation, Wind Generation, Solar Collector Generation | available generation (input) |
| PV → Load / Grid / Battery / Heat Pump (heating, cooling); same for Wind | electric flows |
| Grid → Load / Battery / Heat Pump (heating, cooling) | grid imports |
| Battery → Load / Grid / Heat Pump (heating, cooling); Battery charge, discharge, SOE | battery flows and state |
| Heat Pump → Heating Load (+ Buffer Tank), Heat Pump → Cooling Load, Heat Pump → Buffer Tank | heat-pump output |
| Buffer Tank → Heating Load, Buffer Tank SOE | buffer flows and state |
| Solar Collector → Buffer Tank, Unmet Solar Collector → Buffer Tank | collector heat used, curtailed |
| PV Lost, Wind Lost; Unmet Electricity / Heating / Cooling Demand | curtailment, unmet demand |
| Electricity Demand, Heating Demand, Cooling Demand; Buy Price, Sell Price, Thermal Price | inputs of the run |
| Revenue, Cost, Savings, Net profit | hourly money flows of the model (€ per hour): exports × sell price; imports × buy price; own use × buy price; revenue − cost |

Series that are zero over the whole year are not listed.
