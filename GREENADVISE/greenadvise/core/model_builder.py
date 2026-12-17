"""The GREENADVISE dispatch LP, built once for the deterministic and the stochastic model.

One year of hourly dispatch (t = 1..8760) for every scenario s in S. The deterministic model is the same LP with one
scenario (probability 1); the stochastic model has one independent copy per scenario, weighted by its probability
(decision D10: method unchanged). Capacities are parameters, the LP decides the hourly flows.

    max Σ_s prob_s · Σ_t [ p·(RES→L + RES→HP + B→L + B→HP) + b·p·(RES→G + B→G) − p·(G→B + G→HP)
                           + (f/η)·collector→buffer ]
        − unmet_penalty · unmet demand − curtailment_cost · curtailed PV, wind, collector heat

Decisions: objective 2026-10-28 (kept 2026-12-04; G→L is not in it), D1 collector at f/η, D2 battery η per direction,
D3 LP, D4 curtailment_cost, D5 one grid limit (imports + exports), D6 storage starts half full, end free.
Inputs come from a preparator (OptimizationDeterministic.OptimizationInputPreparator or its scenario subclass):
capacities and efficiencies as attributes, hourly series per scenario as ScenarioData.
"""
from dataclasses import dataclass

import numpy as np
import pyomo.environ as pye

HOURS = 8760
NN = pye.NonNegativeReals


@dataclass
class ScenarioData:
    """Hourly series of one scenario (numpy arrays of 8760 values)."""
    electricity: np.ndarray
    heating: np.ndarray
    cooling: np.ndarray
    pv: np.ndarray
    wind: np.ndarray
    collector: np.ndarray
    buy: np.ndarray            # p, €/kWh
    sell: np.ndarray           # b·p, €/kWh
    heat_price: np.ndarray     # f/η, € per kWh of heat from the old heating (collector term, D1)


# price of each flow in the objective: "p" buy price, "s" sell price (b·p), "f" heat price f/η,
# "unmet" unmet_penalty, "curtail" curtailment_cost
OBJECTIVE_TERMS = (
    # savings (own use of RES and battery energy), +p
    ("pv_to_load", "p", +1), ("wind_to_load", "p", +1), ("batt_to_load", "p", +1),
    ("pv_to_hp_heat", "p", +1), ("pv_to_hp_cool", "p", +1), ("wind_to_hp_heat", "p", +1),
    ("wind_to_hp_cool", "p", +1), ("batt_to_hp_heat", "p", +1), ("batt_to_hp_cool", "p", +1),
    # earnings, +b·p (one buy-back factor for every export)
    ("pv_to_grid", "s", +1), ("wind_to_grid", "s", +1), ("batt_to_grid", "s", +1),
    # costs, −p (G→L is not in the objective)
    ("grid_to_batt", "p", -1), ("grid_to_hp_heat", "p", -1), ("grid_to_hp_cool", "p", -1),
    # solar collector heat used, +f/η (D1)
    ("solar_to_buffer", "f", +1),
    # penalties
    ("unmet_electricity_demand", "unmet", -1), ("unmet_heating_demand", "unmet", -1),
    ("unmet_cooling_demand", "unmet", -1),
    ("pv_lost", "curtail", -1), ("wind_lost", "curtail", -1), ("solar_curtail", "curtail", -1),
)

IMPORTS = ("grid_to_load", "grid_to_batt", "grid_to_hp_heat", "grid_to_hp_cool")
EXPORTS = ("pv_to_grid", "wind_to_grid", "batt_to_grid")


def _sum(m, t, s, names):
    """Sum of the variables in `names` that exist in the model (0 if none)."""
    return sum(getattr(m, n)[t, s] for n in names if hasattr(m, n))


def build_variables(prep, n_scenarios):
    """Pyomo model with the decision variables over T × S. Which variables exist follows the technologies of the
    preparator (its base series and capacities), the same in every scenario."""
    model = pye.ConcreteModel()
    model.T = pye.Set(initialize=range(1, HOURS + 1), ordered=True)
    model.S = pye.Set(initialize=range(n_scenarios), ordered=True)
    T, S = model.T, model.S

    has_batt = bool(prep.battery_capacity)
    hp_heat = bool(prep.heat_pump_heating_capacity)
    hp_cool = bool(prep.heat_pump_cooling_capacity)

    # PV and wind: heat-pump links per mode (MODEL_DET-09: a cooling-only heat pump can use PV/wind);
    # curtailment always possible, at curtailment_cost (D4)
    for src, gen in (("pv", prep.pv_generation), ("wind", prep.wind_generation)):
        if not gen.any():
            continue
        setattr(model, f"{src}_to_load", pye.Var(T, S, domain=NN))
        setattr(model, f"{src}_to_grid", pye.Var(T, S, domain=NN))
        setattr(model, f"{src}_lost", pye.Var(T, S, domain=NN))
        if has_batt:
            setattr(model, f"{src}_to_batt", pye.Var(T, S, domain=NN))
        if hp_heat:
            setattr(model, f"{src}_to_hp_heat", pye.Var(T, S, domain=NN))
        if hp_cool:
            setattr(model, f"{src}_to_hp_cool", pye.Var(T, S, domain=NN))

    # Battery
    if has_batt:
        if hp_heat:
            model.batt_to_hp_heat = pye.Var(T, S, domain=NN)
        if hp_cool:
            model.batt_to_hp_cool = pye.Var(T, S, domain=NN)
        model.grid_to_batt = pye.Var(T, S, domain=NN)
        model.batt_to_load = pye.Var(T, S, domain=NN)
        model.batt_to_grid = pye.Var(T, S, domain=NN)
        model.charge = pye.Var(T, S, domain=NN)
        model.discharge = pye.Var(T, S, domain=NN)
        # capacity and power are mutable: the battery size sweep changes them and solves again (set_battery)
        model.batt_capacity = pye.Param(mutable=True, initialize=prep.battery_capacity)
        model.batt_power = pye.Param(mutable=True, initialize=prep.battery_rated_power)
        model.batt_soe = pye.Var(range(0, HOURS + 1), S, domain=NN, bounds=(0, model.batt_capacity))
        model.x = pye.Var(T, S, bounds=(0, 1))          # LP (D3): charge/discharge share of the hour
        for s in S:
            model.batt_soe[0, s].fix(prep.soe_start * prep.battery_capacity)       # D6

    # Grid
    if prep.electricity_demand.any():
        model.grid_to_load = pye.Var(T, S, domain=NN)
        model.unmet_electricity_demand = pye.Var(T, S, domain=NN)

    # Unmet thermal demand
    if prep.heating_demand.any():
        model.unmet_heating_demand = pye.Var(T, S, domain=NN)
    if prep.cooling_demand.any():
        model.unmet_cooling_demand = pye.Var(T, S, domain=NN)

    # Heat pump (two machines: heating with COP, cooling with EER)
    if hp_heat or hp_cool:
        model.electricity_to_hp_heat = pye.Var(T, S, domain=NN)
        model.electricity_to_hp_cool = pye.Var(T, S, domain=NN)
        model.grid_to_hp_heat = pye.Var(T, S, domain=NN)
        model.grid_to_hp_cool = pye.Var(T, S, domain=NN)
        model.hp_heat_to_load = pye.Var(T, S, domain=NN, bounds=(0, prep.heat_pump_heating_capacity))
        model.hp_cool_to_load = pye.Var(T, S, domain=NN, bounds=(0, prep.heat_pump_cooling_capacity))
        if prep.buffer_capacity:
            model.hp_to_buffer = pye.Var(T, S, domain=NN)

    # Solar collector
    if prep.solar_collector_generation.any():
        model.solar_to_buffer = pye.Var(T, S, domain=NN)
        model.solar_curtail = pye.Var(T, S, domain=NN)

    # Buffer tank
    if prep.buffer_capacity:
        model.buffer_to_load = pye.Var(T, S, domain=NN)
        model.buffer_soe = pye.Var(range(0, HOURS + 1), S, domain=NN, bounds=(0, prep.buffer_capacity))
        for s in S:
            model.buffer_soe[0, s].fix(prep.soe_start * prep.buffer_capacity)     # D6
    return model


def set_battery(model, prep, capacity, power):
    """New battery capacity (kWh) and power (kW) in a built model (capacity > 0; the start state follows, D6)."""
    model.batt_capacity = capacity
    model.batt_power = power
    for s in model.S:
        model.batt_soe[0, s].fix(prep.soe_start * capacity)
    prep.battery_capacity, prep.battery_rated_power = capacity, power


def add_constraints(model, prep, data):
    """Physical constraints of every scenario; `data` = list of ScenarioData, one per element of model.S."""
    T, S = model.T, model.S
    m_ = model

    # Grid limit: imports + exports per hour (D5: one limit)
    if any(hasattr(m_, n) for n in IMPORTS + EXPORTS):
        model.grid_power_limit = pye.Constraint(
            T, S, rule=lambda m, t, s: _sum(m, t, s, IMPORTS + EXPORTS) <= prep.grid_limit)

    # Electricity balance
    if prep.electricity_demand.any():
        model.power_balance = pye.Constraint(T, S, rule=lambda m, t, s: _sum(
            m, t, s, ("pv_to_load", "wind_to_load", "batt_to_load", "grid_to_load", "unmet_electricity_demand"))
            == data[s].electricity[t - 1])

    # PV and wind allocation
    for src, attr in (("pv", "pv"), ("wind", "wind")):
        if hasattr(model, f"{src}_to_load"):
            names = tuple(f"{src}_{d}" for d in ("to_load", "to_batt", "to_grid", "to_hp_heat", "to_hp_cool", "lost"))
            model.add_component(f"{src}_allocation", pye.Constraint(
                T, S, rule=lambda m, t, s, names=names, attr=attr: _sum(m, t, s, names)
                == getattr(data[s], attr)[t - 1]))

    # Battery: efficiency per direction (D2: 90 % → 81 % round trip); charge and discharge share the hour (D3)
    if hasattr(model, "charge"):
        eff, power = prep.battery_efficiency, model.batt_power
        model.charge_link = pye.Constraint(T, S, rule=lambda m, t, s: m.charge[t, s] == _sum(
            m, t, s, ("pv_to_batt", "wind_to_batt", "grid_to_batt")))
        model.discharge_link = pye.Constraint(T, S, rule=lambda m, t, s: m.discharge[t, s] == _sum(
            m, t, s, ("batt_to_load", "batt_to_grid", "batt_to_hp_heat", "batt_to_hp_cool")))
        model.soe_balance = pye.Constraint(T, S, rule=lambda m, t, s: m.batt_soe[t, s] == m.batt_soe[t - 1, s]
                                           + m.charge[t, s] * eff - m.discharge[t, s] / eff)
        model.charge_limit = pye.Constraint(T, S, rule=lambda m, t, s: m.charge[t, s] <= power * m.x[t, s])
        model.discharge_limit = pye.Constraint(
            T, S, rule=lambda m, t, s: m.discharge[t, s] <= power * (1 - m.x[t, s]))

    # Heat pump
    if hasattr(model, "electricity_to_hp_heat"):
        cop, eer = prep.heat_pump_cop, prep.heat_pump_eer
        model.heat_output_eq_heat = pye.Constraint(
            T, S, rule=lambda m, t, s: m.hp_heat_to_load[t, s] == cop * m.electricity_to_hp_heat[t, s])
        model.heat_output_eq_cool = pye.Constraint(
            T, S, rule=lambda m, t, s: m.hp_cool_to_load[t, s] == eer * m.electricity_to_hp_cool[t, s])
        model.hp_heat_allocation = pye.Constraint(T, S, rule=lambda m, t, s: m.electricity_to_hp_heat[t, s] == _sum(
            m, t, s, ("grid_to_hp_heat", "pv_to_hp_heat", "wind_to_hp_heat", "batt_to_hp_heat")))
        model.hp_cool_allocation = pye.Constraint(T, S, rule=lambda m, t, s: m.electricity_to_hp_cool[t, s] == _sum(
            m, t, s, ("grid_to_hp_cool", "pv_to_hp_cool", "wind_to_hp_cool", "batt_to_hp_cool")))
        if hasattr(model, "hp_to_buffer"):
            # heat into the buffer is part of the heat-pump output (else buffer → load → buffer could circulate)
            model.hp_buffer_share = pye.Constraint(
                T, S, rule=lambda m, t, s: m.hp_to_buffer[t, s] <= m.hp_heat_to_load[t, s])
        model.elec_bound_heat = pye.Constraint(T, S, rule=lambda m, t, s: m.electricity_to_hp_heat[t, s]
                                               <= prep.heat_pump_heating_capacity / cop)
        model.elec_bound_cool = pye.Constraint(T, S, rule=lambda m, t, s: m.electricity_to_hp_cool[t, s]
                                               <= prep.heat_pump_cooling_capacity / eer)

    # Heat and cold balances whenever something can produce heat/cold, also when the demand is zero
    # (MODEL_DET-02: without them the heat pump ran all year for nothing).
    if any(hasattr(model, n) for n in ("hp_heat_to_load", "buffer_to_load", "unmet_heating_demand")):
        model.heat_balance = pye.Constraint(T, S, rule=lambda m, t, s: _sum(
            m, t, s, ("hp_heat_to_load", "buffer_to_load", "unmet_heating_demand"))
            == data[s].heating[t - 1] + _sum(m, t, s, ("hp_to_buffer",)))
    if any(hasattr(model, n) for n in ("hp_cool_to_load", "unmet_cooling_demand")):
        model.cool_balance = pye.Constraint(T, S, rule=lambda m, t, s: _sum(
            m, t, s, ("hp_cool_to_load", "unmet_cooling_demand")) == data[s].cooling[t - 1])

    # Solar collector: heat goes to the buffer or is curtailed (at curtailment_cost)
    if hasattr(model, "solar_to_buffer"):
        model.solar_allocation = pye.Constraint(T, S, rule=lambda m, t, s: m.solar_to_buffer[t, s]
                                                + m.solar_curtail[t, s] == data[s].collector[t - 1])

    # Buffer tank
    if hasattr(model, "buffer_soe"):
        ret, power = prep.buffer_retention, prep.buffer_rated_power
        model.heat_soe_balance = pye.Constraint(T, S, rule=lambda m, t, s: m.buffer_soe[t, s] == ret
                                                * m.buffer_soe[t - 1, s]
                                                + _sum(m, t, s, ("hp_to_buffer", "solar_to_buffer"))
                                                - m.buffer_to_load[t, s])
        if hasattr(model, "hp_to_buffer") or hasattr(model, "solar_to_buffer"):
            model.heat_ch_limit = pye.Constraint(
                T, S, rule=lambda m, t, s: _sum(m, t, s, ("hp_to_buffer", "solar_to_buffer")) <= power)
        model.heat_dch_limit = pye.Constraint(T, S, rule=lambda m, t, s: m.buffer_to_load[t, s] <= power)
    elif hasattr(model, "solar_to_buffer"):
        # collector without a buffer tank: no storage to put the heat in
        model.solar_no_buffer = pye.Constraint(T, S, rule=lambda m, t, s: m.solar_to_buffer[t, s] == 0)
    return model


def objective_expr(model, prep, data, probs):
    """Probability-weighted objective (see module docstring); prices of each scenario from its ScenarioData."""
    unmet = float(prep.unmet_penalty)
    curtail = float(prep.curtailment_cost)
    terms = []
    for s in model.S:
        d, w = data[s], float(probs[s])
        prices = {"p": d.buy, "s": d.sell, "f": d.heat_price}
        for name, pk, sign in OBJECTIVE_TERMS:
            if not hasattr(model, name):
                continue
            var = getattr(model, name)
            if pk in prices:
                price = prices[pk]
                terms.extend(w * sign * float(price[t - 1]) * var[t, s] for t in model.T if price[t - 1] != 0)
            else:
                c = w * sign * (unmet if pk == "unmet" else curtail)
                terms.extend(c * var[t, s] for t in model.T)
    return pye.quicksum(terms) if terms else 0.0


def add_objective(model, prep, data, probs):
    model.obj = pye.Objective(expr=objective_expr(model, prep, data, probs), sense=pye.maximize)
    return model


def series(model, name, s=0):
    """Hourly values of variable `name` in scenario s (None when the model has no such variable)."""
    if not hasattr(model, name):
        return None
    var = getattr(model, name)
    return np.array([pye.value(var[t, s]) for t in range(1, HOURS + 1)], dtype=float)
