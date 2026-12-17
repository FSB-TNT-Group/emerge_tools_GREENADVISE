# GREENADVISE Getting Started

**First steps and guided tasks** · software version V1.2.4

This guide takes a new user from installation to a first complete evaluation in about one hour. After a short tour of
the main window, five tasks build one example system step by step: PV first, then a battery, market prices, weather
uncertainty and finally heating with a heat pump. Each task lists the inputs, the exact steps in the application, the
results to expect and what to look at in them.

The *Technical Manual* explains the methods behind every number. References to it are given as
"Technical Manual, section x".

## Contents

1. [Before you start](#1-before-you-start)
2. [The main window](#2-the-main-window)
3. [How a study is built](#3-how-a-study-is-built)
4. [Task 1 – PV system](#4-task-1--pv-system)
5. [Task 2 – Add a battery](#5-task-2--add-a-battery)
6. [Task 3 – Market prices](#6-task-3--market-prices)
7. [Task 4 – Weather uncertainty](#7-task-4--weather-uncertainty)
8. [Task 5 – Heating with a heat pump](#8-task-5--heating-with-a-heat-pump)
9. [Working with results](#9-working-with-results)
10. [Troubleshooting](#10-troubleshooting)
11. [Next steps](#11-next-steps)

Appendix: [Summary of the task results](#appendix-summary-of-the-task-results)

## 1 Before you start

### 1.1 What you need

| Item | Notes |
|---|---|
| Computer | Windows 10 or 11, 64-bit, 8 GB RAM. About 1.5 GB of free disk space for the unpacked package. |
| Internet connection | For weather data (Renewables.ninja) and the map tiles. Downloaded data are cached, so each series is fetched only once. |
| Renewables.ninja account | Free registration at [www.renewables.ninja](https://www.renewables.ninja). The API key (token) is on your profile page. |
| Time | About one hour for all five tasks. The stochastic run of Task 4 alone takes 5 to 10 minutes. |

### 1.2 Installation

GREENADVISE is distributed as a **portable package**. Nothing is installed: Python and all libraries are inside the
package, and no Python already on the computer is used or changed.

1. Download `GREENADVISE_V1.2.4_portable.zip` from the
   [Releases page](https://github.com/FSB-TNT-Group/emerge_tools_GREENADVISE/releases) of the repository.
2. Right-click the ZIP file, choose **Extract All…** and extract it to a **short path**, for example `C:\GREENADVISE`.
   Do not start the program from inside the ZIP, and avoid long paths such as deep folders on the Desktop or in
   OneDrive: the extraction can fail there.
3. Open the extracted folder and double-click **`GREENADVISE.exe`**.
4. If Windows shows *Windows protected your PC*, click **More info → Run anyway**. This is needed only the first time.

The first start takes 15 to 20 seconds.

> [!TIP]
> Do not extract the package into a write-protected folder such as `C:\Program Files`. The stochastic mode stores its
> trained model in the application folder.

**Running from source.** Developers can run the code from the repository with Python 3.11 or newer (the portable
package uses 3.12). Install the packages once with `python GREENADVISE_installer.py` or
`pip install -r requirements.txt` (PyQt5 with QtWebEngine, Pyomo, NumPy, pandas, Matplotlib, openpyxl, requests,
PyTorch), then start `GREENADVISE/main_app.py`. The CBC solver is included in `GREENADVISE/app_bin/`.

### 1.3 Renewables.ninja API key

At the first start, GREENADVISE asks for the Renewables.ninja API key. Paste the key and click **Continue**. It is
stored in `%APPDATA%\GREENADVISE\config.json`, so it is entered only once. **Skip** starts without a key; the data
download is then not available, but every other input works.

<p align="center"><img src="img/gs_api_key.png" width="55%" alt="API key dialog"></p>

*Figure 1.1 – The API key dialog.*

The start screen shows whether a key is set. **Change…** opens the dialog again. Click **Start a new project** to
open the main window.

<p align="center"><img src="img/gs_start_screen.png" width="85%" alt="Start screen"></p>

*Figure 1.2 – Start screen.*

> [!NOTE]
> The tasks in this guide use weather data for 2023. The package contains cached Zagreb data for 2003–2022 only,
> which the stochastic model uses, so the 2023 series are downloaded once with your key.

## 2 The main window

<p align="center"><img src="img/gs_main_window.png" width="100%" alt="Main window with numbered areas"></p>

*Figure 2.1 – Main window after the inputs of Task 1 are entered. The numbers refer to the table below.*

| No. | Area | Use |
|---|---|---|
| 1 | **Toolbar, group 1 · System inputs** | Generation, Storage, Thermal, Electricity, Prices. Each button opens a menu with the input methods. A green tick shows that the step has data. |
| 2 | **Group 2 · Emissions** | **CO₂ and Externalities**: the CO₂ factor and the external costs of grid electricity and of the old heating. |
| 3 | **Group 3 · Before the investment** | **Previous system**: the heating system that the new system replaces (fuel, efficiency, price). |
| 4 | **Start optimization** | Opens the run setup and starts the calculation. |
| 5 | **Configured inputs** | Everything entered so far, grouped by topic. *Settings* rows hold the dialog values, *Data* rows the hourly series. Double-click a row to inspect it; right-click to delete it. |
| 6 | **Location** | Latitude and longitude of the site. Click on the map or type the coordinates and click **Go to location**. **Hide map** gives more room to the results. |
| 7 | **Analysis report** | The written report of the selected run, with headline numbers and charts. |
| 8 | **Results** | **Financial analysis**, **CO₂ emissions analysis** and **Optimization results** (all hourly series), one tab per run. **Export to Excel** saves the selected run. |

Every input dialog has a **?** button with help on its fields, and a green **Save** button. Numbers can be typed with a
decimal point or a decimal comma. If a field holds a value that is not a valid number, **Save** lists the field in a
message and outlines it in red; nothing is saved until it is corrected.

## 3 How a study is built

A study always follows the same order:

<p align="center"><img src="img/gs_workflow.png" width="100%" alt="Workflow"></p>

*Figure 3.1 – Workflow of a study.*

1. **Location.** Set the site on the map. Weather data and the CO₂ defaults depend on it.
2. **System inputs.** Enter the technologies with their capacities and costs, the electricity demand (and heat demand,
   if any) and the electricity prices.
3. **Emissions and the previous system.** Enter the CO₂ factor and external costs, and, if heat is supplied, the old
   heating system.
4. **Run.** **Start optimization** opens *Select Inputs for Optimization*: choose the model type, the grid connection
   limit and which of the configured inputs take part in the run.
5. **Read the results.** Each run adds a tab named *Optimization n* to every result panel.

Inputs stay in *Configured inputs* until they are deleted, so a study is extended run by run. This guide uses that:
every task adds one element to the system of the task before.

> [!IMPORTANT]
> Capacities are inputs, not results. GREENADVISE computes the best **operation** of the system you describe and
> evaluates the investment. To compare sizes, run the same study with different capacities.

## 4 Task 1 – PV system

**Goal:** evaluate a 6 kW PV system for a consumer with an annual electricity demand of 4,000 kWh, at a fixed
electricity price.

### 4.1 Inputs

| Input | Value |
|---|---|
| Location | Zagreb (default: 45.8150° N, 15.9819° E) |
| PV | 6 kW, fetched from Renewables.ninja; tilt 30°, azimuth 180° (south), system loss 0.1; CAPEX 6,000 €, OPEX 60 €/year |
| Electricity demand | 4,000 kWh/year, simulated profile (*Simulate base curve*, peaks at 7 h and 19 h) |
| Price | Single tariff 0.15 €/kWh; buy-back factor 0.6 (exports are paid 0.09 €/kWh) |
| CO₂ | Grid electricity of Croatia, 0.327 kg CO₂/kWh; external costs of Croatia |

### 4.2 Steps

1. **PV.** Click **Generation → PV**, then **Fetch from Renewables.ninja**. In *Fetch PV Input* enter
   **Capacity (kW)** `6`, **CapEX (€)** `6000` and **OpEX (€/year)** `60`. Keep the other fields. Click **Save** and
   wait for the confirmation (the download takes a few seconds).

   <p align="center"><img src="img/gs_menus.png" width="62%" alt="Generation menu and PV data source"></p>

   *Figure 4.1 – Generation menu and the choice of the PV data source.*

   <p align="center"><img src="img/gs_t1_pv_fetch.png" width="48%" alt="Fetch PV Input"></p>

   *Figure 4.2 – Fetch PV Input.*

2. **Electricity demand.** Click **Electricity → Simulate (yearly or monthly totals) → Yearly input**. Keep
   **Simulate base curve** ticked, enter **Annual electricity demand (kWh)** `4000` and click **Save**.

   <p align="center"><img src="img/gs_t1_demand.png" width="48%" alt="Yearly electricity demand"></p>

   *Figure 4.3 – Yearly electricity demand.*

3. **Price.** Click **Prices → Single tariff**. Enter **Buy-back factor** `0.6` and **Single tariff (€/kWh)**
   `0.15`, then **Save**.

4. **CO₂ and external costs.** Click **CO₂ and Externalities**. On the tab **Grid electricity**:
   - tick **Emissions by Electricity generation based on country**, select **Croatia — 0.32700** and click **Save**;
   - tick **External cost based on country**, select **Croatia** and click **Save**.

   Close the dialog. The CO₂ price (default 0.07 €/kg) is at the top of the tab.

   <p align="center"><img src="img/gs_t1_co2.png" width="100%" alt="CO2 and Externalities dialog"></p>

   *Figure 4.4 – CO₂ and Externalities (left) and the country list for the grid CO₂ factor (right).*

5. **Check the inputs.** *Configured inputs* now lists PV, the electricity demand, the single tariff and the CO₂
   inputs (Figure 2.1). Double-click the **PV · Data** row and choose **Hourly values (opens on one week)** to see the
   downloaded generation.

   <p align="center"><img src="img/gs_t1_pv_data.png" width="80%" alt="PV data plot"></p>

   *Figure 4.5 – Inspecting the PV series. The Data row shows the annual total: 7,755 kWh for 6 kW.*

6. **Run.** Click **Start optimization**. In *Select Inputs for Optimization* keep **Deterministic Model**, keep the
   **Grid Power Limit (kW)** at `inf` (no limit), check that every input is ticked, and click **Continue**. The run
   takes a few seconds and ends with *Optimization finished successfully*.

   <p align="center"><img src="img/gs_t1_select.png" width="50%" alt="Select Inputs for Optimization"></p>

   *Figure 4.6 – Select Inputs for Optimization.*

### 4.3 Results

<p align="center"><img src="img/gs_t1_results.png" width="100%" alt="Results of Task 1"></p>

*Figure 4.7 – Results of Task 1: analysis report, financial and CO₂ panels, hourly series.*

| Result | Value |
|---|---|
| Annual benefit | **789.89 €/year** = savings 229.92 € (PV → load) + earnings 559.97 € (PV → grid) |
| Investment (CAPEX) / OPEX | 6,000 € / 60 €/year |
| ROI (20 years) / payback | **143.30 %** / **8.2 years** |
| Self-sufficiency | 38.32 % |
| RES self-consumption | 19.77 % (the rest of the 7,755 kWh is exported) |
| CO₂ saved | 501.2 kg/year (38.32 % less than without the investment) |

<p align="center"><img src="img/gs_t1_report.png" width="88%" alt="Top of the analysis report"></p>

*Figure 4.8 – Top of the analysis report: headline numbers, three pie charts and the annual benefit by term.*

### 4.4 What to notice

- **The annual benefit is the bill reduction.** The financial panel shows a *Bill check* line, computed from the two
  energy bills. It always equals the annual benefit.
- **Exports dominate.** PV produces almost twice the demand, but most of it comes at midday, when the demand is low.
  80 % of the PV energy is sold at 0.09 €/kWh instead of saving 0.15 €/kWh.
- **Grid → Load is not a cost of the investment.** The line *Info: Grid → Load* (370.08 €) is paid with and without
  the PV system, so it is not part of the benefit.
- **ROI is the total return over 20 years**, not a yearly rate: 143 % means the net benefit over 20 years is 2.4 times
  the investment.

> [!TIP]
> **Try yourself.** Fetch the PV again with 3 kW (**Generation → PV → Fetch from Renewables.ninja**; the new input
> replaces the old one) and run again. Compare the self-sufficiency and the RES self-consumption with the 6 kW
> result: which one changes more, and why?

## 5 Task 2 – Add a battery

**Goal:** see how a battery shifts PV energy from midday to the evening.

### 5.1 Steps

1. Click **Storage → Battery**. Enter **Capacity (kWh)** `6`, **Efficiency (%)** `90`, **Rated Power (kW)** `3` and
   **CapEX (€)** `3000`. Click **Save**.

   <p align="center"><img src="img/gs_t2_battery.png" width="48%" alt="Battery input"></p>

   *Figure 5.1 – Battery input.*

2. Click **Start optimization**. The battery is now in the list (**Input: Battery Inputs**, ticked). Click
   **Continue**.

### 5.2 Results

| Result | Task 1 | Task 2 |
|---|---|---|
| Savings: RES → Load | 229.92 € | 229.92 € |
| Savings: Battery → Load | – | 266.37 € |
| Earnings: RES → Grid | 559.97 € | 362.96 € |
| **Annual benefit** | **789.89 €** | **859.24 €** |
| CAPEX | 6,000 € | **12,000 €** |
| ROI (20 years) / payback | 143.30 % / 8.2 years | **33.21 %** / **15.0 years** |
| Self-sufficiency | 38.32 % | **82.71 %** |
| CO₂ saved | 501.2 kg | 1,081.9 kg |

<p align="center"><img src="img/gs_t2_report.png" width="88%" alt="Report of Task 2"></p>

*Figure 5.2 – Report of Task 2: almost three quarters of the grid electricity bought for the load in Task 1 is now
supplied by the battery.*

### 5.3 What to notice

- **Self-sufficiency more than doubles**, and the CO₂ saved doubles too.
- **The benefit grows only by 69 €.** Each kWh stored saves 0.15 € in the evening but is no longer sold for 0.09 € at
  midday, and 19 % of it is lost: the efficiency of 90 % applies on charging and again on discharging.
- **CAPEX doubles: the battery is counted twice** (3,000 € now and a replacement within 20 years). The battery has no
  OPEX.
- **The battery does not buy from the grid.** At a flat price, buying grid energy to use it later would only add
  losses (*Cost: Grid → Battery* is 0).

## 6 Task 3 – Market prices

**Goal:** replace the flat price by hourly day-ahead market prices and see how the battery operation changes.

### 6.1 Steps

1. Click **Prices → By country (market prices)**. Enter **Buy-back factor** `0.6`, select **Croatia** and click
   **Save**. The configured inputs now hold two prices.

   <p align="center"><img src="img/gs_t3_price.png" width="48%" alt="Price Data Country Input"></p>

   *Figure 6.1 – Day-ahead prices by country.*

2. Click **Start optimization**. Under **Price Data** tick **Data: Country Price Data**. Only one price can take part
   in a run, so the single tariff is unticked automatically. Click **Continue**.

   <p align="center"><img src="img/gs_t3_select.png" width="50%" alt="Choosing the price for the run"></p>

   *Figure 6.2 – The inputs of the run: under Price Data the market prices are ticked, the single tariff is not.*

### 6.2 Results

| Result | Task 2 (flat price) | Task 3 (market prices) |
|---|---|---|
| Savings: RES → Load + Battery → Load | 496.28 € | 364.61 € |
| Earnings: RES → Grid + Battery → Grid | 362.96 € | 283.99 € |
| Cost: Grid → Battery | 0.00 € | −25.53 € |
| **Annual benefit** | **859.24 €** | **623.07 €** |
| ROI (20 years) / payback | 33.21 % / 15.0 years | **−6.15 %** / **21.3 years** |
| Self-sufficiency | 82.71 % | 54.54 % |

### 6.3 Plot the operation

1. Click **Hide map** to give the results more room.
2. In **Optimization results**, select **Buy Price**, **Battery SOE**, **PV Generation** and **Electricity Demand**
   (click each row; a second click deselects it).
3. Click **Plot together** and choose **Hourly values (opens on one week)**. Use **Previous**, **Next**, **Week**,
   **Month**, **Year** or the **From** and **To** dates to move through the year.

<p align="center"><img src="img/gs_t3_plot.png" width="100%" alt="One week of the run with market prices"></p>

*Figure 6.3 – The first week of January with market prices. In the first hours of 1 January the price is close to
zero and the battery charges from the grid; on the following days it charges from PV around noon and discharges in
the evening price peaks.*

### 6.4 What to notice

- **The result depends strongly on the price data.** The Croatian day-ahead prices of 2023 average about 0.10 €/kWh,
  well below the flat 0.15 €/kWh of Task 2. Every kWh saved is worth less, and the investment no longer pays back
  within 20 years.
- **The battery now trades with the grid.** It buys energy in cheap hours (*Cost: Grid → Battery*, 25.53 €) and
  sells part of its energy at high prices (*Earnings: Battery → Grid*, 51.05 €). This is optimal for the given
  prices.
- **Self-sufficiency falls** because the grid energy bought for the battery counts as an import.
- **Wholesale prices are not a retail bill.** Day-ahead prices have no grid fees or taxes. Use them to study the value
  of flexibility, and a tariff to estimate the bill of a real consumer.

## 7 Task 4 – Weather uncertainty

**Goal:** see how much the result of the Task 2 system depends on the weather year.

A deterministic run uses the weather of one year (2023). The **Two-Stage Stochastic Model (LSTM-VAE)** builds ten
representative weather years from 20 years of history (2003–2022) and solves the system for each of them.

### 7.1 Steps

1. Click **Start optimization** and tick **Two-Stage Stochastic Model (LSTM-VAE)**. The list of inputs is rebuilt.
2. Under **Price Data** tick **Data: Single Tariff Data** (as in Task 2). Click **Continue**.
3. Wait. The first stochastic run for a location downloads the 20 historical years (if not cached), trains the
   scenario model and generates the scenarios: the button shows *Generating 10 scenarios (LSTM-VAE, ~5 min), please
   wait…*. Later runs at the same location are faster.

<p align="center"><img src="img/gs_t4_select.png" width="50%" alt="Stochastic model selected"></p>

*Figure 7.1 – Stochastic model selected.*

### 7.2 Results

| Result | Value |
|---|---|
| Expected annual benefit (10 scenarios) | **855.01 €** (deterministic 2023: 859.24 €) |
| Worst / best scenario | 702.99 € / 1,024.44 € |
| P10 – P90 (8 out of 10 scenarios lie between) | 787.89 € – 930.63 € |
| ROI (20 years) / payback, expected | 32.50 % / 15.1 years |
| Self-sufficiency, expected | 81.87 % |

<p align="center"><img src="img/gs_t4_stochastic.png" width="88%" alt="Stochastic section of the report"></p>

*Figure 7.2 – Section *Stochastic scenario analysis* of the report.*

### 7.3 What to notice

- **2023 was an average year** for this system: the expected benefit is only 0.5 % below the deterministic result.
- **The spread is large.** In the worst scenario the benefit is about 18 % lower than expected. This is the range to keep
  in mind when a payback time is close to the lifetime of the system.
- **Your numbers will differ slightly.** The scenarios come from random sampling, so each run gives somewhat different
  scenarios.
- **Only PV and wind vary between the scenarios.** Demand and prices are the same in all of them.
- The value of the stochastic solution (VSS) in the report is an indication only (Technical Manual, section 5.5).

## 8 Task 5 – Heating with a heat pump

**Goal:** add a heating demand of 9,000 kWh per year, today supplied by a natural-gas boiler, and replace the boiler by
a heat pump that uses the PV energy.

### 8.1 Inputs

| Input | Value |
|---|---|
| Heating demand | 9,000 kWh/year, no cooling; heating below 20 °C outdoor temperature (simulated from 2023 temperatures) |
| Heat pump | 6 kW heating, no cooling; COP 3.5; CAPEX 7,000 €, OPEX 100 €/year |
| Previous system | Natural-gas boiler: efficiency 0.9, fuel price 0.06 €/kWh, 0.20196 kg CO₂/kWh of fuel |
| External costs of the old heating | Croatia |

### 8.2 Steps

1. **Heat demand.** Click **Thermal → Simulate (yearly or monthly totals) → Yearly input**. Enter
   **Annual heating (kWh)** `9000` and **Annual cooling (kWh)** `0`. Keep the thresholds and click **Save**. The
   hourly demand is computed from the outdoor temperature of 2023.

2. **Heat pump.** Click **Generation → Heat Pump**. Enter **Heating Capacity (kW)** `6`, **Cooling Capacity (kW)** `0`,
   **COP** `3.5`, **CapEX (€)** `7000` and **OpEX (€/year)** `100`. Click **Save**.

   <p align="center"><img src="img/gs_t5_inputs.png" width="100%" alt="Heat demand and heat pump"></p>

   *Figure 8.1 – Yearly heating and cooling input (left) and heat pump input (right).*

3. **Previous system.** Click **Previous system**. Tick **By fuel: price, efficiency or yearly consumption, CO₂
   factor**, then **Fuels in (kgCO₂/kWh)**. In the dialog enter **System Efficiency** `0.9` and **Fuel price
   (€/kWh)** `0.06`, select **Natural gas — 0.20196** and click **Save**. Close the *Previous system* dialog.

   <p align="center"><img src="img/gs_t5_previous.png" width="100%" alt="Previous system"></p>

   *Figure 8.2 – Previous system (left) and the fuel input (right).*

4. **External costs of the old heating.** Click **CO₂ and Externalities**, open the tab **Old heating**, tick
   **External cost based on country**, select **Croatia** and click **Save**. Close the dialog.

5. **Run.** Click **Start optimization**, keep **Deterministic Model** and **Data: Single Tariff Data**, and
   **untick Input: Battery Inputs**: this task studies PV with a heat pump. Click **Continue**.

### 8.3 Results

| Result | Value |
|---|---|
| Fuel saving (heat from the heat pump) | **600.00 €** (9,000 kWh of heat × 0.06 €/kWh ÷ 0.9) |
| Savings: RES → Load | 203.88 € |
| Earnings: RES → Grid | 511.76 € |
| Cost: Grid → Heat Pump (heating) | −279.33 € |
| **Annual benefit** | **1,036.31 €/year** |
| CAPEX / OPEX | 13,000 € / 160 €/year |
| ROI (20 years) / payback | **34.82 %** / **14.8 years** |
| Self-sufficiency | 31.48 % |
| CO₂ saved | 1,855.1 kg/year (55.75 % less) |
| Health benefit | 508.09 €/year |

<p align="center"><img src="img/gs_t5_report.png" width="88%" alt="Report of Task 5"></p>

*Figure 8.3 – Report of Task 5.*

### 8.4 What to notice

- **The fuel saving is the largest term.** All 9,000 kWh of heat now come from the heat pump, so the gas for them is
  no longer bought.
- **The heat pump electricity is a new cost** when it comes from the grid (*Cost: Grid → Heat Pump*). PV energy used by
  the heat pump is not shown as a separate saving: its value is already in the fuel saving.
- **Self-sufficiency is lower than in Task 1** although the PV system is the same: the heat pump adds
  2,571 kWh of electricity demand, mostly in winter, when PV produces little.
- **The CO₂ saved grows strongly**, because the gas boiler no longer runs (2,019.6 kg of the 1,855.1 kg).
- **The health benefit is large.** With the factors for Croatia, the external cost of one kWh of heat from the old
  heating (0.057 €) is 18 times that of one kWh of grid electricity (0.003 €).

> [!TIP]
> **Try yourself.** Run Task 5 again with **Input: Battery Inputs** ticked. The annual benefit rises to 1,073.19 €,
> but the CAPEX rises by 6,000 € (battery counted twice) and the ROI falls to −3.87 %. Note also that the battery
> now buys grid energy at the flat price (*Cost: Grid → Battery* −155.14 €) and uses it in the heat pump. The
> Technical Manual (section 4.6) explains why the model does this and what it costs.

### 8.5 Task 6 – Find the best battery size

**Goal:** let GREENADVISE try battery capacities from 0 to 12 kWh and powers from 0.5 to 20 kW and show which
battery pays off best.

1. Keep the inputs of Task 5 with the battery of Task 2 (6 kWh, 3 kW). (Without a battery yet: in **Storage →
   Battery** tick **Sweep optimization** and enter only the efficiency; the size is then found by the sweep.)
2. Click **Start optimization** and tick **Battery size sweep (deterministic)** in *Optimization Model Type*. Make
   sure **Input: Battery Inputs** is ticked.
3. The sweep settings appear, one row for the capacity and one for the power, each with **From**, **To**, **Step**
   and **CapEX**: capacity `0` to `12` kWh (twice the entered size), step `1`, `400` €/kWh; power `0.5` to `20` kW,
   step `2`, `0` €/kW. Set the capacity step to `2` and the power CapEX to `100` €/kW (inverter cost; with 0 €/kW
   the largest power always wins). The line below gives the number of runs and the expected time (67 runs, about
   2–9 minutes). Click **Continue**.
4. The progress window shows *Run k of 67 · capacity · power* and the time left. **Stop** ends the sweep after the
   current run and shows the runs solved so far.
5. The results window opens: a summary with the most profitable capacity and power, the net value over 20 years per
   capacity (at its best power), a map of the net value over capacity × power, and a table of all runs (the best one
   highlighted).
6. Select a row and click **Open selected battery as run**. The run appears as *Optimization n (sweep: x kWh, y kW)*;
   its Financial panel shows the same numbers as the table row.

**What to notice**

- The sweep uses costs per kWh and per kW instead of the CapEX of the battery dialog, so every battery is priced the
  same way. The battery is still counted twice (one replacement).
- When the best capacity is 0, a battery does not pay off at that price; try a lower **CapEX**.
- The recommended size is an upper bound: the model knows the whole year in advance (Technical Manual, section 6.10).

## 9 Working with results

### 9.1 Result panels

<p align="center"><img src="img/gs_results_panels.png" width="100%" alt="Financial, CO2 and series panels"></p>

*Figure 9.1 – Financial analysis (left), CO₂ emissions analysis (centre) and Optimization results (right).*

- **Financial analysis** lists every line of the annual benefit, the bill check, OPEX per technology, CAPEX, the
  20-year totals, ROI, payback and the energy indicators. Lines of technologies that are not in the run are hidden.
- **CO₂ emissions analysis** lists the CO₂ saved per term, CO₂ before and after the investment, the value of the CO₂
  saved and the health benefit.
- **Optimization results** lists every hourly series of the run in groups. Select rows and use **Plot together** (one
  chart per unit) or **Plot separately**. **Monthly values (12 months)** gives monthly totals.
- **Analysis report** combines the headline numbers, the charts and a written summary in numbered sections.
  Numbers are highlighted by meaning: **blue** investment, **green** savings and benefits, **orange** costs, **red**
  failures.

### 9.2 Several runs

Each run adds a tab *Optimization n* to all result panels. Selecting a tab in one panel selects the same run in the
others, so runs are compared by switching tabs. Right-click a tab and choose **Delete Optimization Tab** to remove a
run.

### 9.3 Export

**Export to Excel** saves the run of the selected tab in one workbook:

| Sheet | Content |
|---|---|
| Optimization | All hourly series of the run |
| Financial Summary | The financial results, with the energy per term |
| Emissions Summary, CO₂ Emissions, External Cost | The CO₂ and external-cost results |
| input series | The hourly inputs used in the run |
| INPUT | All dialog values of the run |
| Information | Units and descriptions of the series |

### 9.4 Save and open inputs

**Save** in the header of *Configured inputs* writes every configured input (dialog values and the hourly data,
also uploaded files and stochastic scenarios) and the map location to one `.json` file. **Open** reads such a file:
it replaces the configured inputs and moves the map to the saved location, so a study can be run again without
entering it anew. A file that is not a GREENADVISE inputs file is refused and the configured inputs stay as they
were. The dialogs still open with their default values; the run uses the opened inputs. Results and sweep settings
are not saved.

## 10 Troubleshooting

| Problem | Cause and solution |
|---|---|
| The program does not open | Start `Start_GREENADVISE_debug.bat` in the package folder; it shows error messages in a console window. A log of every session is written to `%APPDATA%\GREENADVISE\logs`. |
| *Fetch* fails or reports a missing key | No API key, a wrong key, or no internet connection. Set the key with **Change…** on the start screen. Renewables.ninja also limits the number of requests per hour; wait and try again. |
| The map stays grey | No internet connection (the map tiles are downloaded). Coordinates can still be typed. |
| *No price data selected* (or similar) when starting a run | In *Select Inputs for Optimization*, every group that has data needs one ticked entry. |
| A message reports unmet demand | The system cannot cover the demand in some hours, for example a heat pump that is too small for the coldest hours or a grid limit that is too low. The report gives the unmet energy in kWh. Increase the capacity or the limit. |
| A message reports curtailment | Generation could not be used or exported, usually because of the grid limit. |
| *Save* does nothing | A field holds an invalid value and is marked red. Correct it. |
| The stochastic run takes long | The first run at a location downloads 20 years of data and trains the scenario model (5 to 10 minutes). Later runs reuse both. |
| Text or windows look too small or too large | Windows display scaling is used. Set the environment variable `QT_SCALE_FACTOR` (for example `1.25`) before starting the program. |

## 11 Next steps

- Repeat the tasks for your own location: click on the map before entering the inputs.
- Combine technologies: wind turbine, solar collector with a buffer tank, heat pump with cooling.
- Use your own data: every demand, price and generation input has an **Upload CSV** option (8,760 hourly values).
- Read the *Technical Manual* for the model, the formulas of every reported number and the limitations of the method.

## Appendix Summary of the task results

| Task | System | Price | Annual benefit | CAPEX | ROI (20 y) | Payback | Self-sufficiency | CO₂ saved |
|---|---|---|---|---|---|---|---|---|
| 1 | PV 6 kW | single 0.15 €/kWh | 789.89 € | 6,000 € | 143.30 % | 8.2 y | 38.32 % | 501 kg |
| 2 | + battery 6 kWh | single | 859.24 € | 12,000 € | 33.21 % | 15.0 y | 82.71 % | 1,082 kg |
| 3 | PV + battery | day-ahead, Croatia | 623.07 € | 12,000 € | −6.15 % | 21.3 y | 54.54 % | 713 kg |
| 4 | PV + battery, stochastic | single | 855.01 € (expected) | 12,000 € | 32.50 % | 15.1 y | 81.87 % | 1,071 kg |
| 5 | PV + heat pump, 9,000 kWh heat | single | 1,036.31 € | 13,000 € | 34.82 % | 14.8 y | 31.48 % | 1,855 kg |
| 5b | PV + battery + heat pump | single | 1,073.19 € | 19,000 € | −3.87 % | 20.8 y | 54.33 % | 2,346 kg |

All values were produced with GREENADVISE V1.2.4 at the default location (Zagreb), weather year 2023. Deterministic
runs give the same numbers with the same inputs; stochastic results vary slightly from run to run.

---

*GREENADVISE is developed by the FSB-TNT Group, Faculty of Mechanical Engineering and Naval Architecture, University of
Zagreb.*
