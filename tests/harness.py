"""Headless runner for regression tests: builds the same inputs as the dialogs, solves with the app's own LP and
computes the app's own KPIs. Ported from the runner that produced the frozen V1.1 results, but runs the code in
`GREENADVISE/` (or `src/GREENADVISE/`) and returns the result instead of writing it.

Inputs: the GUI reference run (`reference/v1.1/gui_reference_run_results.pkl`) + cached 2023 weather for Zagreb
(`reference/v1.1/inputs_weather_2023/`), so no network is needed.

Use a Python with the packages of requirements.txt (or the portable package's python\\python.exe):
    python -m unittest discover -s tests -v
"""
import copy
import json
import os
import pickle
import sys
import tempfile
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.environ.get("GREENADVISE_APP") or next(
    (p for p in (os.path.join(REPO, "GREENADVISE"), os.path.join(REPO, "src", "GREENADVISE"))
     if os.path.isfile(os.path.join(p, "main_app.py"))), os.path.join(REPO, "GREENADVISE"))
REF = os.path.join(HERE, "reference", "v1.1")                  # frozen V1.1 inputs + results (baseline of the review)
REF_RESULTS = os.path.join(REF, "results")
WEATHER = os.path.join(REF, "inputs_weather_2023")
CURRENT = "v1.7.1"                                             # reference of the current model (R3 + collector loop loss)
CURRENT_RESULTS = os.path.join(HERE, "reference", CURRENT, "results")

# Never touch the user's real config / logs from a test run: scratch APPDATA with a dummy key (nothing is fetched,
# weather comes from the cache below), and no window may ever appear on the user's screen (offscreen platform,
# message boxes recorded instead of shown).
os.environ["APPDATA"] = os.path.join(tempfile.gettempdir(), "greenadvise_test_appdata")
os.makedirs(os.path.join(os.environ["APPDATA"], "GREENADVISE"), exist_ok=True)
with open(os.path.join(os.environ["APPDATA"], "GREENADVISE", "config.json"), "w") as _f:
    json.dump({"ninja_api_key": "dummy-key-for-tests"}, _f)
os.environ["LOCALAPPDATA"] = os.environ["APPDATA"]            # Ninja cache writes stay in the scratch folder
os.environ.pop("RENEWABLES_NINJA_API_KEY", None)
os.environ["QT_QPA_PLATFORM"] = "offscreen"

if APP not in sys.path:
    sys.path.insert(0, APP)
os.chdir(APP)                      # cbc_path_resolver / data files are resolved relative to the app

from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402
_qapp = QApplication.instance() or QApplication(sys.argv[:1])

MESSAGE_BOXES = []                 # (kind, title, text) of every message box the app tried to show


def _record(kind):
    def box(parent, title, text, *a, **k):
        MESSAGE_BOXES.append((kind, str(title), " ".join(str(text).split())))
        return QMessageBox.Yes if kind == "question" else QMessageBox.Ok
    return staticmethod(box)


for _kind in ("critical", "warning", "information", "question"):
    setattr(QMessageBox, _kind, _record(_kind))

import pyomo.environ as pye  # noqa: E402
from greenadvise.optimization import deterministic as OD  # noqa: E402
from greenadvise.inputs import thermal as Thermal_simulator  # noqa: E402
from greenadvise.inputs.technology_simulator import TechnologySimulator  # noqa: E402
from greenadvise.inputs.prices import PriceGenerator  # noqa: E402
from greenadvise.ui.results_workspace import EmissionsWorkspaceManager, FinancialWorkspaceManager  # noqa: E402

LAT, LON = "45.815", "15.9819"
BASE = pickle.load(open(os.path.join(REF, "gui_reference_run_results.pkl"), "rb"))
SEL0, META0 = BASE["selected_inputs"], BASE["metadata"]
PV1 = np.asarray(SEL0["PV Generation"], float) / 5.0          # Renewables.ninja output is linear in capacity
DEM3500 = np.asarray(SEL0["Electricity Demand"], float)        # 'Simulate base curve' profile, linear in demand
TEMP = np.load(os.path.join(WEATHER, "temperature_2023.npy"))
RAD = dict(np.load(os.path.join(WEATHER, "radiance_2023_t30_a180.npz")))
WIND1 = np.load(os.path.join(WEATHER, "wind_1kW_h20_V90_2023.npy"))

# The thermal dialog fetches temperature from Renewables.ninja: serve the cached 2023 series instead
Thermal_simulator.NinjaScraper.fetch_temperature = lambda self: TEMP.copy()


# ── input builders (mirror what each dialog stores) ─────────────────────────────
def base():
    return copy.deepcopy(SEL0), copy.deepcopy(META0)


def s(x):
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)


def set_pv(sel, meta, kw, capex, opex, tilt=30):
    sel["PV Generation"] = PV1 * kw
    meta["PV Generation Type"] = "fetch"
    meta["PV Generation"] = {"dataset": "MEERA-2 (global)", "year": "2023", "capacity": s(kw), "loss": "0.1",
                             "tracking": "None", "tilt": s(tilt), "azimuth": "180", "capex": s(capex),
                             "opex": s(opex), "latitude": LAT, "longitude": LON}


def set_pv_simulate(sel, meta, pmax, noct, gamma, capex, opex):
    inp = {"dataset": "MEERA-2 (global)", "year": "2023", "Pmax": s(pmax), "tilt": "30", "azimuth": "180",
           "NOCT": s(noct), "γ": s(gamma), "capex": s(capex), "opex": s(opex), "latitude": LAT, "longitude": LON}
    sel["PV Generation"] = TechnologySimulator().pv_simulator(inp, RAD)
    meta["PV Generation Type"] = "simulate"
    meta["PV Generation"] = inp


def set_battery(sel, meta, cap=None, power=None, capex=None, eff=90):
    if cap is None:
        sel.pop("Battery Inputs", None)
        meta.pop("Battery Inputs", None)
        return
    b = {"capacity": s(cap), "capex": s(capex), "efficiency": s(eff), "rated_power": s(power)}
    sel["Battery Inputs"] = dict(b)
    meta["Battery Inputs"] = dict(b)


def set_price(sel, meta, kind, buyback="0.6", **kw):
    pg = PriceGenerator()
    if kind == "single":
        inp = {"buyback": buyback, "one_tariff": s(kw["flat"])}
        sel["Price Data"] = pg.generate_price_single_tariff(inp)
    elif kind == "dual":
        inp = {"buyback": buyback, "dual_day": s(kw["day"]), "dual_night": s(kw["night"]),
               "dual_start": s(kw["start"]), "dual_end": s(kw["end"])}
        sel["Price Data"] = pg.generate_price_dual_tariff(inp)
    else:
        inp = {"buyback": buyback, "selected_country": "Croatia"}
        sel["Price Data"] = pg.generate_price_country(inp)
    sel["Price Data Inputs"] = dict(inp)
    meta["Price Type"] = kind
    meta["Price Data Inputs"] = dict(inp)


def set_demand(sel, meta, kwh):
    sel["Electricity Demand"] = DEM3500 * kwh / 3500.0
    meta["Electricity Demand"] = dict(meta["Electricity Demand"], annual_demand=s(kwh))


def set_thermal(sel, meta, heat, cool, t_heat, t_cool):
    inp = {"year": "2023", "heating_threshold": s(t_heat), "cooling_threshold": s(t_cool),
           "annual_heating": s(heat), "annual_cooling": s(cool)}
    h, c = Thermal_simulator.ThermalDemandSimulator(None, float(LAT), float(LON)).simulate_yearly(inp)
    sel["Thermal Demand"] = {"heating": h, "cooling": c}
    meta["Thermal Demand Type"] = "simulate_yearly"
    meta["Thermal Demand"] = dict(inp, latitude=LAT, longitude=LON)


def set_hp(sel, meta, heat_kw, cool_kw, cop, eer, capex, opex):
    hp = {"heating_capacity": s(heat_kw), "cooling_capacity": s(cool_kw), "cop": s(cop), "eer": s(eer),
          "capex": s(capex), "opex": s(opex)}
    sel["Heat Pump Inputs"] = dict(hp)
    meta["Heat Pump Inputs"] = dict(hp)


def set_buffer(sel, meta, cap, power, capex, opex, loss_per_day=1):
    """Buffer tank dialog (R1: heat loss in %/day, decided 1 %/day; V1.1 had 'retention factor' 98 %/h)."""
    b = {"capacity": s(cap), "rated power": s(power), "loss per day": s(loss_per_day), "capex": s(capex),
         "opex": s(opex)}
    sel["Buffer Tank Inputs"] = dict(b)
    meta["Buffer Tank Inputs"] = dict(b)


def set_wind(sel, meta, kw, capex, opex, hub=20):
    sel["Wind Generation"] = WIND1 * kw
    meta["Wind Generation Type"] = "fetch"
    meta["Wind Generation"] = {"dataset": "MEERA-2 (global)", "year": "2023", "capacity": s(kw),
                               "hub_height": s(hub), "turbine_model": "Vestas V90 2000", "capex": s(capex),
                               "opex": s(opex), "latitude": LAT, "longitude": LON}


def set_collector(sel, meta, area, capex, opex):
    inp = {"area": s(area), "loss": "0.1", "water_temp": "45", "capex": s(capex), "opex": s(opex),
           "latitude": LAT, "longitude": LON}                  # dialog defaults: loop loss 0.1, water 45 °C
    sel["Solar Collector Generation"] = TechnologySimulator().solar_collector_simulator(inp, RAD)
    sel["Solar Collector Inputs"] = dict(inp)
    meta["Solar Collector Inputs"] = dict(inp)


def set_boiler(sel, meta, ef=0.22, eff=0.9, fuel_price=0.05):
    """'Previous system' = residential gas boiler (thermal emissions, system type) + thermal external cost Croatia."""
    th = {"emission_price": "0.07000", "fuel_price": s(fuel_price), "system_name": "Residential heat boiler (natural gas)",
          "emission_metric": "kgCO₂e/kWh", "emission_value": ef, "system_efficiency": eff, "mode": "System type"}
    ext = dict(sel["External Cost"]["External Cost Inputs"])
    for d in (sel, meta):
        d["Previous Heating System"] = dict(th)          # Previous system dialog (decision 2026-12-05)
        d["External Cost"]["Thermal External Cost Inputs"] = dict(ext)


# ── the reference cases (same inputs as the V1.1 runner) ─────────────────────
def _t0():
    return base()


def _t1a():
    sel, meta = base(); set_price(sel, meta, "single", flat=0.063); return sel, meta


def _t1b():
    sel, meta = base(); set_price(sel, meta, "dual", day=0.085, night=0.042, start=7, end=21); return sel, meta


def _t2_none():
    sel, meta = base(); set_battery(sel, meta); return sel, meta


def _t4_sim():
    sel, meta = base(); set_pv_simulate(sel, meta, 5, 45, -0.35, 6500, 70); return sel, meta


def _t5b():
    sel, meta = base()
    set_pv(sel, meta, 10, 11050, 140); set_demand(sel, meta, 23750); set_battery(sel, meta, 15, 7.5, 1500)
    sel["Grid Power Limit"] = 4.6
    return sel, meta


def _t6(cop):
    sel, meta = base()
    set_hp(sel, meta, 5, 5, cop, cop, 5750, 150)
    set_thermal(sel, meta, 3750, 1000, 17, 20)
    set_boiler(sel, meta, 0.223, 0.9, 0.05)
    return sel, meta


def _t7():
    sel, meta = base()
    set_hp(sel, meta, 4, 4, 3, 4, 4600, 120)
    set_thermal(sel, meta, 5500, 1400, 19, 21)
    set_buffer(sel, meta, 15, 9, 1500, 5)
    set_boiler(sel, meta, 0.223, 0.9, 0.05)
    return sel, meta


def _t8(pv, wind, hp, batt, buf):
    sel, meta = base()
    set_demand(sel, meta, 5000)
    set_pv(sel, meta, pv, 1100 * pv, 75)
    set_wind(sel, meta, wind, 2500 * wind, 110)
    set_hp(sel, meta, hp, hp, 3, 3, 1150 * hp, 150)
    set_thermal(sel, meta, 6000, 1000, 19, 21)
    set_battery(sel, meta, batt, 0.5 * batt, 150 * batt)
    set_buffer(sel, meta, buf, 0.5 * buf, 100 * buf, 15)
    set_boiler(sel, meta, 0.22, 0.9, 0.05)
    return sel, meta


def _t9():
    sel, meta = base(); set_price(sel, meta, "single", flat=0.15); return sel, meta


def _t0p_buyback():
    sel, meta = base()
    sel["Price Data Inputs"]["buyback"] = meta["Price Data Inputs"]["buyback"] = "0.66"
    return sel, meta


# ── R1 cases (no V1.1 reference; they check the R1 fixes) ───────────────────────
def _r1_heat_only():
    """Heating demand only, heat pump with heating AND cooling capacity: no cooling may be produced (MODEL_DET-02)."""
    sel, meta = base()
    set_hp(sel, meta, 5, 5, 3, 3, 5750, 150)
    set_thermal(sel, meta, 3750, 1000, 17, 20)
    sel["Thermal Demand"]["cooling"] = np.zeros(8760)
    set_boiler(sel, meta, 0.223, 0.9, 0.05)
    return sel, meta


def _r1_collector():
    """T7 system + 6 m² solar collector into the buffer tank (D1: collector at f/η in the objective, not in B)."""
    sel, meta = _t7()
    set_collector(sel, meta, 6, 3000, 30)
    return sel, meta


def _r1_yearly_pv_only():
    """T0 (no heat system) + thermal CO₂ dialog in 'yearly fuel consumption' mode: no fuel saving (RESULTS-05)."""
    sel, meta = base()
    th = {"emission_price": "0.07", "fuel_name": "Natural gas", "fuel_price": "1.2", "emission_metric": "kg/m3",
          "emission_value": 2.0, "system_efficiency": "", "fuel_consumption": "1000", "mode": "yearly fuel consumption"}
    for d in (sel, meta):        # kept in the pre-2026-12-05 place on purpose: tests kpi's fallback
        d["CO₂ Emissions"]["Thermal Emission Inputs"] = dict(th)
    return sel, meta


def _r1_buyback0():
    sel, meta = base()
    sel["Price Data Inputs"]["buyback"] = meta["Price Data Inputs"]["buyback"] = "0"
    return sel, meta


def _r1_t6_nobatt():
    """T6 without battery: the heat pump buys grid electricity (RESULTS-01: G→HP was subtracted twice)."""
    sel, meta = _t6(3)
    set_battery(sel, meta)
    return sel, meta


# ── R1b cases (B = bill check; heat the new system cannot cover; collector without heat pump) ──
def _r1b_hp1kw():
    """T6 with the heating side of the heat pump cut to 1 kW: 250 kWh of heat stay with the old boiler."""
    sel, meta = _t6(3)
    set_hp(sel, meta, 1, 5, 3, 3, 5750, 150)
    return sel, meta


def _r1b_t7_hp1kw():
    """T7 (heat pump + 15 kWh buffer tank) with a 1 kW heating side: the buffer tank shifts heat to the peaks."""
    sel, meta = _t7()
    set_hp(sel, meta, 1, 4, 3, 4, 4600, 120)
    return sel, meta


def _r1b_collector_only():
    """Heating only (5,500 kWh), no heat pump: 10 m² solar collector + 15 kWh buffer tank, gas boiler covers the rest."""
    sel, meta = _t7()
    for d in (sel, meta):
        d.pop("Heat Pump Inputs", None)
    sel["Thermal Demand"]["cooling"] = np.zeros(8760)
    set_collector(sel, meta, 10, 5000, 50)
    return sel, meta


# name of the result file -> input builder. Together they cover every technology and price type.
CASES = {
    "T0_reference": _t0,                                    # PV + battery, day-ahead Croatia
    "T0p_buyback": _t0p_buyback,                            # buy-back 0.66
    "T1a_single": _t1a,                                     # single tariff
    "T1b_dual": _t1b,                                       # dual tariff
    "T2_none": _t2_none,                                    # PV only
    "T4_simulate": _t4_sim,                                 # PV simulated from radiance
    "T5_B": _t5b,                                           # larger system, grid limit binding
    "T6_cop3": lambda: _t6(3),                              # heat pump heating + cooling, gas boiler before
    "T7_deterministic": _t7,                                # heat pump + buffer tank
    "T8_pv11_w0.5_hp3_b11_buf5": lambda: _t8(11, 0.5, 3, 11, 5),   # PV + wind + HP + battery + buffer
    "T9_flat015": _t9,                                      # flat retail price
    "R1_heat_only": _r1_heat_only,                          # heating demand only, HP with cooling capacity
    "R1_collector": _r1_collector,                          # T7 + solar collector
    "R1_yearly_pv_only": _r1_yearly_pv_only,                # yearly fuel mode without a heat system
    "R1_buyback0": _r1_buyback0,                            # no feed-in payment
    "R1_t6_nobatt": _r1_t6_nobatt,                          # heat pump without battery
    "R1b_hp1kW": _r1b_hp1kw,                                # heat pump too small: old boiler covers the rest
    "R1b_t7_hp1kW": _r1b_t7_hp1kw,                          # same with a buffer tank
    "R1b_collector_only": _r1b_collector_only,              # solar collector + buffer, no heat pump
}
V11_CASES = [n for n in CASES if not n.startswith("R1")]    # cases with a frozen V1.1 result


# ── running ─────────────────────────────────────────────────────────────────────
def solve_det(sel):
    prep = OD.OptimizationInputPreparator(sel)
    m = pye.ConcreteModel()
    m = prep.create_model_variables(m, prep)
    m = prep.add_constraints_and_objective(m)
    solver = pye.SolverFactory("cbc", executable=OD.get_cbc_executable_path())
    solver.options.update({"seconds": 300, "ratio": 0.01})          # same as OptimizationRunner
    res = solver.solve(m, tee=False)
    if res.solver.status != pye.SolverStatus.ok or res.solver.termination_condition != pye.TerminationCondition.optimal:
        raise RuntimeError(f"solver status {res.solver.status} / {res.solver.termination_condition}")
    solve_det.last_objective = pye.value(m.obj)
    return prep.extract_results(m)


def kpis(r, sel, meta):
    fin = FinancialWorkspaceManager._calculate_financials(None, r, meta, sel)
    em = EmissionsWorkspaceManager._calculate_emissions(types.SimpleNamespace(), r, meta, sel)
    clean = lambda d: {k.strip(): (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()}
    return clean(fin), clean(em)


def flows(r):
    return {k: round(float(np.sum(v)), 2) for k, v in r.items() if isinstance(v, np.ndarray) and v.shape == (8760,)}


def run_case(name):
    sel, meta = CASES[name]()
    meta["model_type"] = "deterministic"
    r = solve_det(sel)
    fin, em = kpis(r, sel, meta)
    return {"financial": public(fin), "emissions": public(em), "flows": flows(r)}


# ── stochastic reference case (R2: the shared model builder must keep the scenario model's numbers) ──
STOCH_CASES = ("STO_T7_3sc",)


def stochastic_case(name="STO_T7_3sc"):
    """T7 system (PV, battery, heat pump, buffer) with 3 hand-made scenarios and Heitsch-Römisch-style probabilities:
    base year; a dull, expensive, cold year; a sunny, cheap, mild year."""
    sel, meta = _t7()
    pv, price = np.asarray(sel["PV Generation"], float), np.asarray(sel["Price Data"], float)
    dem = np.asarray(sel["Electricity Demand"], float)
    heat, cool = (np.asarray(sel["Thermal Demand"][k], float) for k in ("heating", "cooling"))
    f = ((1.0, 1.0, 1.0, 1.0, 1.0), (0.85, 1.15, 1.05, 1.10, 0.8), (1.10, 0.90, 0.95, 0.90, 1.2))
    sel["stochastic"] = {
        "PV Generation": [pv * a for a, _, _, _, _ in f],
        "Price Data": [price * b for _, b, _, _, _ in f],
        "Electricity Demand": [dem * c for _, _, c, _, _ in f],
        "Thermal Demand": {"heating": [heat * d for _, _, _, d, _ in f],
                           "cooling": [cool * e for _, _, _, _, e in f]},
    }
    sel["stochastic_probabilities"] = [0.5, 0.25, 0.25]
    meta["model_type"] = "stochastic"
    return sel, meta


def run_stochastic(name="STO_T7_3sc"):
    """Solve the scenario model like OptimizationRunner.run (same solver options) and return the reported numbers:
    objective, per-scenario B, expected B, EV/EEV/VSS, and the probability-weighted annual flows."""
    from greenadvise.optimization import stochastic as OS
    sel, meta = stochastic_case(name)
    prep = OS.OptimizationInputPreparator(sel)
    m = prep.add_constraints_and_objective(prep.create_model_variables(pye.ConcreteModel(), prep))
    runner = OS.OptimizationRunner(prep, meta, sel)
    res = runner._setup_solver().solve(m, tee=False)
    if res.solver.termination_condition != pye.TerminationCondition.optimal:
        raise RuntimeError(f"solver {res.solver.status} / {res.solver.termination_condition}")
    r = prep.extract_results(m)
    stats = prep._compute_stoch_stats(m)
    vss = runner._compute_vss(stats)
    return {"objective": round(pye.value(m.obj), 4),
            "stats": {"per_scenario_B": [round(x, 4) for x in stats["stoch_per_profits"]],
                      "expected_B": round(stats["stoch_profit_expected"], 4),
                      **{k: round(v, 4) for k, v in vss.items()}},
            "flows": flows(r)}


def stochastic_reference(name="STO_T7_3sc"):
    with open(os.path.join(CURRENT_RESULTS, f"{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def reference(name):
    """Frozen V1.1 result (baseline of the code review)."""
    with open(os.path.join(REF_RESULTS, f"{name}.json"), encoding="utf-8") as f:
        j = json.load(f)
    return {"financial": j["financial"], "emissions": j["emissions"], "flows": j["metrics"]["flows"]}


def current_reference(name):
    """Result of the current model, written by tests/make_reference.py after every difference was explained."""
    with open(os.path.join(CURRENT_RESULTS, f"{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def public(d):
    """Reported lines only (keys starting with '_' are internal)."""
    return {k: v for k, v in d.items() if not str(k).startswith("_")}


def compare(new, ref, tol=0.011):
    """List of differences between two result dicts (numbers within `tol` count as equal)."""
    diffs = []
    for part in ("financial", "emissions", "flows"):
        a, b = new[part], ref[part]
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                diffs.append(f"{part}: '{k}' only in {'new' if k in a else 'reference'}")
                continue
            x, y = a[k], b[k]
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
                if abs(float(x) - float(y)) > tol * max(1.0, abs(float(y)) * 1e-6):
                    diffs.append(f"{part}: '{k}' {y} -> {x}")
            elif x != y:
                diffs.append(f"{part}: '{k}' {y!r} -> {x!r}")
    return diffs
