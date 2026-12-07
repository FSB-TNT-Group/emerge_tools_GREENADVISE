"""Reported results of one optimisation run: the agreed financial, self-sufficiency, CO2 and health lines.

One place for every reported number, so the financial panel, the emissions panel, the text report, the pie charts and
the Excel export all show the same values. Pure functions, no Qt.

Specification (decided with the user, do not change without a new decision):
  docs/decisions/2026-10-28_objective_and_reporting.md   objective (the reported B of 28 Oct is replaced, see below)
  docs/decisions/2026-11-03_revision_decisions.md        D1 collector, D11 self-sufficiency, D12 fuel-price warning
  docs/decisions/2026-12-04_benefit_equals_bill.md       reported B = bill without − bill with the investment

    B = (H − U)·c                                 fuel saving: heat delivered by the heat pump / buffer / collector
        + p·(RES→L + B→L)                         savings: electricity no longer bought
        + b·p·(RES→G + B→G)                       earnings
        − p·(G→HP + G→B)                          costs: new grid purchases
        [− p·unmet electricity, counted as bought, only when the model leaves electricity demand unmet]
      H heating demand, U heat the new system cannot cover (the old heating still covers it), c = fuel price / η
      (yearly-consumption mode: c = yearly fuel bill / H). G→L, RES→HP and B→HP are not in B: G→L is on both bills,
      the heat-pump own use replaces fuel that the fuel saving already counts.
      B = bill check exactly (tests/test_r1b_benefit.py).
    then OPEX (per technology, battery none), CAPEX (battery × 2 until a discounted cash flow is added), ROI, payback.
    Self-sufficiency = 1 − (G→L + G→HP + G→B) / (D + E_HP)        (gross: B→G is not netted, D11)
    RES self-consumption = (RES→L + RES→HP + RES→B) / RES generated (incl. curtailed)
    CO2 and health per term: old heating avoided for the delivered heat (H − U) + (RES→L + B→L) avoided grid
    − (G→HP + G→B) new grid; "after" includes the old heating still used for U.
"""
import numpy as np

HOURS = 8760
YEARS = 20                    # evaluation period for ROI
BATTERY_REPLACEMENTS = 2      # battery CAPEX counted twice (replacement) until a discounted cash flow is added

# Result series (keys of the optimisation result dict) that make up each reported term.
TERMS = {
    "RES→L": ("PV → Load", "Wind → Load"),
    "RES→HP": ("PV → Heat Pump (heating)", "PV → Heat Pump (cooling)",
               "Wind → Heat Pump (heating)", "Wind → Heat Pump (cooling)"),
    "B→L": ("Battery → Load",),
    "B→HP": ("Battery → Heat Pump (heating)", "Battery → Heat Pump (cooling)"),
    "RES→G": ("PV → Grid", "Wind → Grid"),
    "B→G": ("Battery → Grid",),
    "G→L": ("Grid → Load",),
    "G→HP heating": ("Grid → Heat Pump (heating)",),
    "G→HP cooling": ("Grid → Heat Pump (cooling)",),
    "G→B": ("Grid → Battery",),
    "RES→B": ("PV → Battery", "Wind → Battery"),
    "RES curtailed": ("PV Lost", "Wind Lost"),
    "Unmet electricity": ("Unmet Electricity Demand",),
    "Unmet heating": ("Unmet Heating Demand",),
    "Unmet cooling": ("Unmet Cooling Demand",),
    "Collector → buffer": ("Solar Collector → Buffer Tank",),
    "Collector curtailed": ("Unmet Solar Collector → Buffer Tank",),
    "HP → buffer": ("Heat Pump → Buffer Tank",),
    "Buffer → load": ("Buffer Tank → Heating Load",),
}

# (label, term, price: "p" buy price / "s" sell price, sign)
BENEFIT_LINES = (
    ("Savings: RES → Load", "RES→L", "p", +1),
    ("Savings: Battery → Load", "B→L", "p", +1),
    ("Earnings: RES → Grid", "RES→G", "s", +1),
    ("Earnings: Battery → Grid", "B→G", "s", +1),
    ("Cost: Grid → Heat Pump (heating)", "G→HP heating", "p", -1),
    ("Cost: Grid → Heat Pump (cooling)", "G→HP cooling", "p", -1),
    ("Cost: Grid → Battery", "G→B", "p", -1),
)

TECH_KEYS = {
    "PV": "PV Generation",
    "Wind": "Wind Generation",
    "Heat Pump": "Heat Pump Inputs",
    "Thermal Storage": "Buffer Tank Inputs",
    "Battery": "Battery Inputs",
    "Solar Collector": "Solar Collector Inputs",
}

YEARLY_MODE = "yearly fuel consumption"


# ── small helpers ───────────────────────────────────────────────────────────────
def to_float(x, default=0.0):
    try:
        if x is None or (isinstance(x, str) and x.strip() == ""):
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


def series(results, key):
    """8760-h float array for a result key; zeros when missing or of another shape."""
    v = results.get(key)
    if v is None:
        return np.zeros(HOURS)
    a = np.asarray(v, dtype=float)
    if a.shape == (HOURS,):
        return a
    if a.ndim == 0:
        return np.full(HOURS, float(a))
    return np.zeros(HOURS)


def term_series(results, term):
    return sum((series(results, k) for k in TERMS[term]), np.zeros(HOURS))


def term_kwh(results):
    return {t: float(term_series(results, t).sum()) for t in TERMS}


def _eff(x):
    """Efficiency as a fraction; values outside (0, 1] count as 1 (as the app always did)."""
    e = to_float(x, 1.0)
    return e if 0 < e <= 1 else 1.0


# ── old heating system (fuel cost and CO2 factor) ───────────────────────────────
def old_heating_inputs(selected_inputs):
    """Inputs of the old heating: 'Previous Heating System' (Previous system dialog, decision 2026-12-05); runs set up
    before that decision kept them in the thermal CO₂ dialog ('CO₂ Emissions' → 'Thermal Emission Inputs')."""
    prev = selected_inputs.get("Previous Heating System")
    if isinstance(prev, dict) and prev:
        return prev
    return (selected_inputs.get("CO₂ Emissions") or {}).get("Thermal Emission Inputs") or {}


def thermal_system(selected_inputs, heating_kwh):
    """The heating system that the new system replaces (Previous system dialog).

    Returns dict: mode, fuel_price, efficiency, cost_per_kwh_th (€/kWh heat), fuel_bill (€/yr for heating_kwh),
    co2_per_kwh_th (kg/kWh heat), co2_total (kg/yr), co2_price.
      fuels in kWh / custom / System type: price per kWh of fuel → €/kWh heat = price / η.
      CO2: "System type" factors are already per kWh delivered (DATA-04), the others per kWh of fuel → ÷ η.
      yearly fuel consumption: bill = consumption × price, CO2 = consumption × EF (kg, not × kWh: RESULTS-06);
      per-kWh values = total / heating demand.
    """
    th = old_heating_inputs(selected_inputs)
    mode = th.get("mode", "")
    price = to_float(th.get("fuel_price"))
    ef = to_float(th.get("emission_value"))
    out = {"mode": mode, "fuel_price": price, "co2_price": to_float(th.get("emission_price")),
           "efficiency": None, "cost_per_kwh_th": 0.0, "fuel_bill": 0.0, "co2_per_kwh_th": 0.0, "co2_total": 0.0}
    if mode == YEARLY_MODE:
        consumption = to_float(th.get("fuel_consumption"))
        out["fuel_bill"] = consumption * price
        out["co2_total"] = consumption * ef
        if heating_kwh > 0:
            out["cost_per_kwh_th"] = out["fuel_bill"] / heating_kwh
            out["co2_per_kwh_th"] = out["co2_total"] / heating_kwh
        return out
    eff = _eff(th.get("system_efficiency"))
    out["efficiency"] = eff
    out["cost_per_kwh_th"] = price / eff
    out["fuel_bill"] = heating_kwh * out["cost_per_kwh_th"]
    out["co2_per_kwh_th"] = ef if mode == "System type" else ef / eff
    out["co2_total"] = heating_kwh * out["co2_per_kwh_th"]
    return out


def grid_co2_factor(selected_inputs, electricity_kwh):
    """kg CO2 per kWh of grid electricity, from the electricity CO2 dialog (same unit rules as thermal_system)."""
    el = (selected_inputs.get("CO₂ Emissions") or {}).get("Emission Inputs") or {}
    mode = el.get("mode", "")
    ef = to_float(el.get("emission_value"))
    if mode == YEARLY_MODE:
        total = to_float(el.get("fuel_consumption")) * ef
        return total / electricity_kwh if electricity_kwh > 0 else 0.0
    if mode in ("country", "System type"):
        return ef
    return ef / _eff(el.get("system_efficiency"))


HEALTH_PARTS = (("Particulate matter", "external_pm_cost"), ("Toxicity", "external_ht_cost"))


def health_factor_parts(selected_inputs):
    """{part: (€/kWh electricity, €/kWh heat of the old heating)} for particulate matter and toxicity
    ('External cost manual' ÷ η as before)."""
    ext = selected_inputs.get("External Cost") or {}
    em = selected_inputs.get("CO₂ Emissions") or {}

    def one(inputs, eff_source, key):
        inputs = inputs or {}
        f = to_float(inputs.get(key))
        if inputs.get("mode") == "External cost manual":
            e = to_float((eff_source or {}).get("system_efficiency"), 1.0)
            f /= e if e > 0 else 1.0
        return f

    return {part: (one(ext.get("External Cost Inputs"), em.get("Emission Inputs"), key),
                   one(ext.get("Thermal External Cost Inputs"), old_heating_inputs(selected_inputs), key))
            for part, key in HEALTH_PARTS}


def health_factors(selected_inputs):
    """€/kWh particulate matter + toxicity, electricity and old heating."""
    parts = health_factor_parts(selected_inputs).values()
    return sum(p[0] for p in parts), sum(p[1] for p in parts)


def new_heat_system(selected_inputs):
    """True when the run has a heat pump with heating capacity or a solar collector (supplies the heating)."""
    hp = selected_inputs.get("Heat Pump Inputs") or {}
    return to_float(hp.get("heating_capacity")) > 0 or "Solar Collector Generation" in selected_inputs


def heat_delivered(results):
    """Heat (kWh/yr) that reaches the heating load from the new system, split by source.

    delivered = H − U (heat balance of the model: heat-pump heat + buffer → load + unmet = H + heat pump → buffer).
    Heat-pump heat that goes straight to the load is the heat pump's. Heat from the buffer tank is split between the
    heat pump and the solar collector in proportion to what each put into the tank over the year (the tank mixes
    them; tank losses and the start/end content are shared the same way).
    """
    heating = float(series(results, "Heating Demand").sum())
    unmet = min(float(term_series(results, "Unmet heating").sum()), heating)
    delivered = max(heating - unmet, 0.0)
    hp_in = float(term_series(results, "HP → buffer").sum())
    col_in = float(term_series(results, "Collector → buffer").sum())
    from_buffer = float(term_series(results, "Buffer → load").sum())
    col_share = col_in / (hp_in + col_in) if hp_in + col_in > 0 else 0.0
    collector = min(from_buffer * col_share, delivered)
    return {"heating": heating, "unmet": unmet, "delivered": delivered,
            "collector": collector, "heat_pump": delivered - collector, "from_buffer": from_buffer,
            "hp_in_buffer": hp_in, "collector_in_buffer": col_in}


# ── financial result ────────────────────────────────────────────────────────────
def financials(results, metadata, selected_inputs):
    """Ordered dict of the reported financial lines (display name -> value). Keys starting with '_' are internal."""
    p = series(results, "Buy Price")
    s = series(results, "Sell Price")
    price = {"p": p, "s": s}
    kwh = term_kwh(results)
    heating = float(series(results, "Heating Demand").sum())
    demand = float(series(results, "Electricity Demand").sum())
    warnings = []

    # Fuel saving = old-heating cost of the heat the new system delivers, (H − U)·c (decision 2026-12-04).
    # The old heating still covers the heat U the new system cannot deliver; that fuel stays on the bill.
    th = thermal_system(selected_inputs, heating)
    heat = heat_delivered(results)
    old_fuel_bill = th["fuel_bill"] if heating > 0 else 0.0
    c = old_fuel_bill / heating if heating > 0 else 0.0          # € per kWh of heat from the old heating
    fuel_hp = fuel_col = 0.0
    if heating > 0:
        if not new_heat_system(selected_inputs):
            warnings.append("Heating demand is given but no heat pump or solar collector supplies it: "
                            "no fuel saving is counted.")
        elif not old_heating_inputs(selected_inputs):
            warnings.append("The old heating is not entered (toolbar: Previous system): the fuel saving and the CO₂ "
                            "of the old heating are 0. Enter how heat was supplied before to count them.")
        elif old_fuel_bill <= 0:
            warnings.append("Fuel price of the old heating system is 0 (Previous system): "
                            "the fuel saving is 0. Enter the fuel price there to count it.")      # D12
        else:
            fuel_hp, fuel_col = heat["heat_pump"] * c, heat["collector"] * c
    elif th["mode"] == YEARLY_MODE and th["fuel_bill"] > 0:
        warnings.append("Yearly fuel consumption is entered but the run has no heating demand: "
                        "no fuel saving is counted.")                                       # RESULTS-05
    fuel_save = fuel_hp + fuel_col
    if heat["unmet"] > 0.5:
        warnings.append(f"The new system cannot cover {heat['unmet']:,.0f} kWh of the heating demand: the old "
                        "heating covers it, so its fuel is not counted as saved.")
    if kwh["Unmet electricity"] > 0.5 or kwh["Unmet cooling"] > 0.5:
        warnings.append("Part of the demand is not met (see the Unmet lines); the result is not reliable.")

    has_collector = "Solar Collector Generation" in selected_inputs or heat["collector"] > 0
    has_hp_heating = to_float((selected_inputs.get("Heat Pump Inputs") or {}).get("heating_capacity")) > 0
    lines = {}
    if has_hp_heating or not has_collector:
        lines["Fuel saving: heat from the heat pump"] = fuel_hp
    if has_collector:
        lines["Fuel saving: heat from the solar collector"] = fuel_col
    for label, term, pk, sign in BENEFIT_LINES:
        lines[label] = sign * float((term_series(results, term) * price[pk]).sum())
    unmet_el_cost = float((term_series(results, "Unmet electricity") * p).sum())
    if kwh["Unmet electricity"] > 0.05:
        lines["Cost: unmet electricity, counted as bought"] = -unmet_el_cost
    benefit = sum(lines.values())

    # CAPEX / OPEX per technology (battery: CAPEX × 2, no OPEX)
    used = [t for t, k in TECH_KEYS.items() if k in metadata]
    capex, opex_lines = 0.0, {}
    for tech in used:
        m = metadata.get(TECH_KEYS[tech]) or {}
        try:
            c = float(m.get("capex", 0) or 0)
            o = float(m.get("opex", 0) or 0)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid CapEX/OpEX for {tech}: {m.get('capex')!r} / {m.get('opex')!r}")
        if tech == "Battery":
            capex += c * BATTERY_REPLACEMENTS
        else:
            capex += c
            opex_lines[tech] = o
    opex = sum(opex_lines.values())

    roi = (YEARS * benefit - YEARS * opex - capex) / capex * 100.0 if capex > 0 else None
    payback = capex / (benefit - opex) if benefit - opex > 0 else float("inf")

    # bill check: bill without investment − bill with investment, computed independently of the B lines (= B)
    imports = kwh["G→L"] + kwh["G→HP heating"] + kwh["G→HP cooling"] + kwh["G→B"]
    bill_without = float((series(results, "Electricity Demand") * p).sum()) + old_fuel_bill
    bill_with = (float(((term_series(results, "G→L") + term_series(results, "G→HP heating")
                         + term_series(results, "G→HP cooling") + term_series(results, "G→B")) * p).sum())
                 + unmet_el_cost
                 - float(((term_series(results, "RES→G") + term_series(results, "B→G")) * s).sum())
                 + (old_fuel_bill - fuel_save))                    # old heating still used for the heat U

    e_hp = kwh["RES→HP"] + kwh["B→HP"] + kwh["G→HP heating"] + kwh["G→HP cooling"]
    generated = float(series(results, "PV Generation").sum() + series(results, "Wind Generation").sum())
    ss = 1.0 - imports / (demand + e_hp) if demand + e_hp > 0 else None
    res_sc = (kwh["RES→L"] + kwh["RES→HP"] + kwh["RES→B"]) / generated if generated > 0 else None

    out = {"Technologies Used": ", ".join(used)}
    for k, v in lines.items():
        out[f"{k} [€]"] = round(v, 2) + 0.0          # + 0.0: no "-0.00" lines
    out["Annual benefit [€]"] = round(benefit, 2)
    if heating > 0:
        out["Info: heat delivered by the new system [kWh]"] = round(heat["delivered"], 1)
        if heat["collector"] > 0:
            out["Info: of which from the solar collector [kWh]"] = round(heat["collector"], 1)
        if heat["unmet"] > 0.05:
            out["Info: heat left to the old heating [kWh]"] = round(heat["unmet"], 1)
            out["Info: old heating fuel still paid [€]"] = round(old_fuel_bill - fuel_save, 2)
    if kwh["Collector → buffer"] > 0:
        out["Info: solar collector heat into the buffer tank [kWh]"] = round(kwh["Collector → buffer"], 1)
    if kwh["G→L"] > 0:
        out["Info: Grid → Load, paid with and without the investment [€]"] = round(
            float((term_series(results, "G→L") * p).sum()), 2)
    for tech, o in opex_lines.items():
        out[f"OPEX {tech} [€/year]"] = round(o, 2)
    out["Total OPEX [€/year]"] = round(opex, 2)
    out["Total CAPEX [€]"] = round(capex, 2)
    out[f"Total OPEX ({YEARS} years) [€]"] = round(opex * YEARS, 2)
    out["Total Cost [€]"] = round(capex + opex * YEARS, 2)
    out[f"Total benefit ({YEARS} years) [€]"] = round(benefit * YEARS, 2)
    out[f"Benefit - OPEX ({YEARS} years) [€]"] = round((benefit - opex) * YEARS, 2)
    out[f"ROI ({YEARS} years) [%]"] = round(roi, 2) if roi is not None else "n/a (no CapEX)"
    out["Payback Time [years]"] = round(payback, 2) if payback != float("inf") else "∞"
    out["Bill check: bill without − bill with investment [€]"] = round(bill_without - bill_with, 2)
    out["Self-sufficiency [%]"] = round(100 * ss, 2) if ss is not None else "n/a"
    out["RES self-consumption [%]"] = round(100 * res_sc, 2) if res_sc is not None else "n/a"
    for label, term in (("Unmet electricity demand [kWh]", "Unmet electricity"),
                        ("Unmet heating demand [kWh]", "Unmet heating"),
                        ("Unmet cooling demand [kWh]", "Unmet cooling"),
                        ("Curtailed PV + wind [kWh]", "RES curtailed")):
        if kwh[term] > 0.05:
            out[label] = round(kwh[term], 1)
    for i, w in enumerate(warnings, 1):
        out["Warning" if len(warnings) == 1 else f"Warning {i}"] = w

    out["_benefit"] = benefit
    out["_fuel_save"] = fuel_save
    out["_old_fuel_bill"] = old_fuel_bill
    out["_heat"] = heat
    out["_bill_check"] = bill_without - bill_with
    out["_kwh"] = kwh
    out["_lines"] = lines
    out["_warnings"] = warnings
    out["_capex"], out["_opex"] = capex, opex
    out["_self_sufficiency"], out["_res_self_consumption"] = ss, res_sc
    return out


# ── CO2 and health ──────────────────────────────────────────────────────────────
def emissions(results, metadata, selected_inputs):
    """CO2 and health (particulate matter + toxicity) per term; one CO2 price; climate € is not repeated."""
    kwh = term_kwh(results)
    demand = float(series(results, "Electricity Demand").sum())
    heating = float(series(results, "Heating Demand").sum())
    f_el = grid_co2_factor(selected_inputs, demand)
    th = thermal_system(selected_inputs, heating)
    h_el, h_th = health_factors(selected_inputs)
    el_price = to_float(((selected_inputs.get("CO₂ Emissions") or {}).get("Emission Inputs") or {}).get("emission_price"))
    co2_price = el_price if el_price > 0 else th["co2_price"]
    # old heating: only the heat the new system delivers (H − U) is avoided; U is still heated the old way
    heat = heat_delivered(results)
    old_kg = th["co2_total"] if heating > 0 else 0.0                       # CO2 of the old heating for all of H
    heat_replaced = heat["delivered"] if (heating > 0 and new_heat_system(selected_inputs)) else 0.0
    gas_kg = old_kg * heat_replaced / heating if heating > 0 else 0.0     # avoided (yearly mode: same share)
    g_hp = kwh["G→HP heating"] + kwh["G→HP cooling"]
    imports = kwh["G→L"] + g_hp + kwh["G→B"] + kwh["Unmet electricity"]   # unmet electricity counted as bought

    terms = (   # label, kWh, kg/kWh, €/kWh health, sign
        ("old heating no longer used", heat_replaced, th["co2_per_kwh_th"], h_th, +1),
        ("RES → Load (grid avoided)", kwh["RES→L"], f_el, h_el, +1),
        ("Battery → Load (grid avoided)", kwh["B→L"], f_el, h_el, +1),
        ("Grid → Heat Pump (new grid use)", g_hp, f_el, h_el, -1),
        ("Grid → Battery (new grid use)", kwh["G→B"], f_el, h_el, -1),
    )
    out = {"Grid CO₂ factor [kg/kWh]": round(f_el, 4)}
    if heating > 0:
        out["Old heating CO₂ factor [kg/kWh heat]"] = round(th["co2_per_kwh_th"], 4)
    co2_saved = health_saved = 0.0
    for label, q, f, h, sign in terms:
        if q <= 0:
            continue
        kg = sign * (gas_kg if label.startswith("old heating") else q * f)
        out[f"CO₂ {'avoided' if sign > 0 else 'added'}: {label} [kg]"] = round(kg, 2)
        co2_saved += kg
        health_saved += sign * q * h
    before = demand * f_el + old_kg
    after = imports * f_el + (old_kg - gas_kg)
    if old_kg - gas_kg > 0.005:
        out["CO₂ still emitted: old heating for heat not covered [kg]"] = round(old_kg - gas_kg, 2)
    out["CO₂ before (no investment) [kg]"] = round(before, 2)
    out["CO₂ after (grid imports + old heating still used) [kg]"] = round(after, 2)
    out["CO₂ saved [kg]"] = round(co2_saved, 2)
    out["CO₂ reduction [%]"] = round(100 * co2_saved / before, 2) if before > 0 else "n/a"
    out["CO₂ price [€/kg]"] = round(co2_price, 4)
    out["CO₂ saved [€]"] = round(co2_saved * co2_price, 2)
    out["Health benefit (particulate matter + toxicity) [€]"] = round(health_saved, 2)
    exports = kwh["RES→G"] + kwh["B→G"]
    if exports > 0 and f_el > 0:
        out["Info: export credit, not included [kg]"] = round(exports * f_el, 2)
    out["_co2_saved_kg"] = co2_saved
    out["_co2_saved_eur"] = co2_saved * co2_price
    out["_health_eur"] = health_saved
    # external costs before / after by category (report only): climate change = CO₂ × CO₂ price (counted once);
    # particulate matter and toxicity: grid electricity (demand before, imports after) + old heating (all heat
    # before, heat not covered after). before − after = the saved values above.
    heat_left = heating - heat_replaced if heating > 0 else 0.0
    external = {"Climate change": (before * co2_price, after * co2_price)}
    for part, (f_e, f_t) in health_factor_parts(selected_inputs).items():
        external[part] = (demand * f_e + heating * f_t, imports * f_e + heat_left * f_t)
    out["_external"] = external
    return out
