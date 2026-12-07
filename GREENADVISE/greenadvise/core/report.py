"""How the reported numbers of one run are shown: groups, labels, units and number format (UI Phase 2).

`kpi.py` computes every reported number; this module only decides how they are presented in the result panels,
the headline cards, the benefit chart and the time-series plots. No Qt, so it can be tested on its own. The Excel
export keeps every line of `kpi.py` unchanged.
"""
import re

import numpy as np

HOURS = 8760
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)          # non-leap year (8,760 h)
MONTH_START = tuple(int(x) for x in np.cumsum((0,) + MONTH_DAYS[:-1]) * 24)

# A benefit line is shown when the run has the technology it belongs to, or when its value is not zero.
# (Before, a PV-only run listed "Fuel saving: heat from the heat pump 0.00" and the heat-pump cost lines.)
LINE_TECH = {
    "Fuel saving: heat from the heat pump": ("Heat Pump",),
    "Fuel saving: heat from the solar collector": ("Solar Collector",),
    "Savings: RES → Load": ("PV", "Wind"),
    "Earnings: RES → Grid": ("PV", "Wind"),
    "Savings: Battery → Load": ("Battery",),
    "Earnings: Battery → Grid": ("Battery",),
    "Cost: Grid → Battery": ("Battery",),
    "Cost: Grid → Heat Pump (heating)": ("Heat Pump",),
    "Cost: Grid → Heat Pump (cooling)": ("Heat Pump",),
}

_UNIT = re.compile(r"^(.*?)\s*\[([^\]]+)\]\s*$")
_DECIMALS = {"€": 2, "€/year": 2, "%": 2, "kWh": 1, "kg": 1, "years": 1, "kg/kWh": 4, "kg/kWh heat": 4, "€/kg": 4}
_UNIT_TEXT = {"€/year": "€/yr"}


# ── labels and numbers ──────────────────────────────────────────────────────────
def split_unit(label):
    """'Annual benefit [€]' -> ('Annual benefit', '€'); a label without [unit] -> (label, '')."""
    m = _UNIT.match(str(label))
    return (m.group(1), m.group(2)) if m else (str(label), "")


def fmt(value, unit=""):
    """Number with thousand separators, a typographic minus and its unit; text is returned as it is."""
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating, np.integer)):
        return str(value)
    v = float(value)
    if not np.isfinite(v):
        return "∞" if v > 0 else "−∞"
    d = _DECIMALS.get(unit, 2)
    text = f"{abs(v):,.{d}f}"
    if v < 0 and float(text.replace(",", "")) != 0:
        text = "−" + text
    u = _UNIT_TEXT.get(unit, unit)
    return f"{text} {u}".strip()


def technologies(financial):
    return {t.strip() for t in str(financial.get("Technologies Used", "")).split(",") if t.strip()}


def benefit_line_visible(name, value, techs):
    need = LINE_TECH.get(name)
    if need is None:
        return True
    return any(t in techs for t in need) or abs(float(value or 0)) >= 0.005


# ── panel groups ────────────────────────────────────────────────────────────────
# A row is (label, value text, style); style: "" | "total" | "muted" | "warning". A group is (title, rows).

def _row(key, value, style=""):
    name, unit = split_unit(key)
    return (name, fmt(value, unit), style)


def financial_groups(financial):
    """The financial panel: every public line of kpi.financials exactly once (zero lines of absent technologies
    are left out)."""
    techs = technologies(financial)
    public = [(k, v) for k, v in financial.items() if not str(k).startswith("_")]
    used = set()
    groups = []

    warnings = [(k, v) for k, v in public if str(k).startswith("Warning")]
    used.update(k for k, _ in warnings)

    benefit = []
    for k, v in public:
        name, _ = split_unit(k)
        if name.startswith(("Fuel saving:", "Savings:", "Earnings:", "Cost:")):
            used.add(k)
            if benefit_line_visible(name, v, techs):
                benefit.append(_row(k, v))
    for k in ("Annual benefit [€]",):
        if k in financial:
            benefit.append(_row(k, financial[k], "total"))
            used.add(k)
    k = "Bill check: bill without − bill with investment [€]"
    if k in financial:
        benefit.append(("Check: bill without − bill with the investment", fmt(financial[k], "€"), "muted"))
        used.add(k)
    groups.append(("Annual benefit", [(str(v), "", "warning") for _, v in warnings] + benefit))

    invest = []
    first = [kv for kv in public if kv[0].startswith(("ROI", "Payback"))]          # headline lines first
    for k, v in first + [kv for kv in public if kv not in first]:
        if k in used:
            continue
        if (k.startswith(("OPEX ", "Total ", "Benefit - OPEX", "ROI", "Payback"))):
            name, unit = split_unit(k)
            if name == "Payback Time":
                name, unit = "Payback time", "years"
            invest.append((name, fmt(v, unit), "total" if name.startswith("ROI") else ""))
            used.add(k)
    groups.append(("Investment over 20 years", invest))

    energy = []
    for k, v in public:
        if k in used:
            continue
        if k.startswith(("Self-sufficiency", "RES self-consumption", "Unmet ", "Curtailed")):
            energy.append(_row(k, v))
            used.add(k)
    if energy:
        groups.append(("Energy", energy))

    info = []
    for k, v in public:
        if k in used:
            continue
        if k.startswith("Info: "):
            name, unit = split_unit(k[len("Info: "):])
            info.append((name[:1].upper() + name[1:], fmt(v, unit), "muted"))
            used.add(k)
    if info:
        groups.append(("Information", info))

    rest = [_row(k, v) for k, v in public if k not in used]
    if rest:
        groups.append(("Run", rest))
    return groups


def emission_groups(emissions):
    """The CO₂ panel: every public line of kpi.emissions exactly once."""
    public = [(k, v) for k, v in emissions.items() if not str(k).startswith("_")]
    used = set()
    groups = []

    terms = []
    for k, v in public:
        if k.startswith(("CO₂ avoided:", "CO₂ added:")):
            name, unit = split_unit(k)
            rest = name.split(":", 1)[1].strip()          # "RES → Load (grid avoided)", "old heating no longer used"
            terms.append((rest[:1].upper() + rest[1:], fmt(v, unit), ""))
            used.add(k)
    for k, style in (("CO₂ saved [kg]", "total"), ("CO₂ reduction [%]", "")):
        if k in emissions:
            terms.append(_row(k, emissions[k], style))
            used.add(k)
    groups.append(("CO₂ saved per year, by term", terms))

    ba = []
    for k in ("CO₂ before (no investment) [kg]", "CO₂ after (grid imports + old heating still used) [kg]",
              "CO₂ still emitted: old heating for heat not covered [kg]"):
        if k in emissions:
            ba.append(_row(k, emissions[k]))
            used.add(k)
    groups.append(("Before and after", ba))

    val = []
    for k in ("CO₂ price [€/kg]", "CO₂ saved [€]", "Health benefit (particulate matter + toxicity) [€]"):
        if k in emissions:
            if k == "CO₂ saved [€]":
                val.append(("Value of the CO₂ saved", fmt(emissions[k], "€"), "total"))
            else:
                val.append(_row(k, emissions[k]))
            used.add(k)
    groups.append(("Value", val))

    fac = []
    for k, v in public:
        if k not in used and "factor" in k:
            fac.append(_row(k, v, "muted"))
            used.add(k)
    for k, v in public:
        if k not in used and k.startswith("Info: "):
            name, unit = split_unit(k[len("Info: "):])
            fac.append((name[:1].upper() + name[1:], fmt(v, unit), "muted"))
            used.add(k)
    rest = [_row(k, v, "muted") for k, v in public if k not in used]
    if fac or rest:
        groups.append(("Factors and notes", fac + rest))
    return groups


# ── headline cards and benefit chart ────────────────────────────────────────────
def headline(financial, emissions):
    """Cards at the top of the report: (title, value, note)."""
    b = financial.get("Annual benefit [€]", 0.0)
    roi = financial.get("ROI (20 years) [%]")
    payback = financial.get("Payback Time [years]")
    ss = financial.get("Self-sufficiency [%]")
    rsc = financial.get("RES self-consumption [%]")
    capex = financial.get("Total CAPEX [€]", 0.0)
    opex = financial.get("Total OPEX [€/year]", 0.0)
    pb = (f"✓ paid back after {fmt(payback, 'years')}" if isinstance(payback, (int, float)) and payback <= 20
          else "✗ not paid back within 20 years")
    cards = [
        ("Annual benefit", fmt(b, "€/year"), "savings + earnings − costs"),
        ("ROI (20 years)", fmt(roi, "%") if isinstance(roi, (int, float)) else str(roi), pb),
        ("Investment", fmt(capex, "€"), f"+ {fmt(opex, '€/year')} operation"),
        ("Self-sufficiency", fmt(ss, "%") if isinstance(ss, (int, float)) else str(ss),
         f"RES self-consumption {fmt(rsc, '%')}" if isinstance(rsc, (int, float)) else ""),
    ]
    co2 = emissions.get("CO₂ saved [kg]") if emissions else None
    if isinstance(co2, (int, float)):
        red = emissions.get("CO₂ reduction [%]")
        cards.append(("CO₂ saved", fmt(co2, "kg") + "/yr",
                      f"{fmt(red, '%')} less than without the investment" if isinstance(red, (int, float)) else ""))
    return cards


def benefit_terms(financial):
    """(label, €) of the B lines shown in the chart: non-zero lines in the order of the panel."""
    lines = financial.get("_lines") or {}
    return [(k, float(v)) for k, v in lines.items() if abs(float(v)) >= 0.005]


# ── analysis report: subtotals, energy performance, pies, external costs (V1.2.1) ──
def benefit_summary(financial):
    """Annual financial summary: [(label, € signed)] = fuel saving, electricity savings, earnings, costs; the
    sum is the annual benefit. Fuel saving only when the run has a fuel-saving line."""
    lines = financial.get("_lines") or {}
    fuel = sum(float(v) for k, v in lines.items() if k.startswith("Fuel saving"))
    el = sum(float(v) for k, v in lines.items() if k.startswith("Savings"))
    earn = sum(float(v) for k, v in lines.items() if k.startswith("Earnings"))
    cost = sum(float(v) for k, v in lines.items() if k.startswith("Cost"))
    rows = []
    if any(k.startswith("Fuel saving") for k in lines) and abs(fuel) >= 0.005:
        rows.append(("Fuel saving (old heating no longer used)", fuel))
    rows += [("Electricity savings (no longer bought from the grid)", el),
             ("Earnings (electricity sold to the grid)", earn),
             ("Costs (new grid purchases)", cost)]
    return rows


def energy_performance(financial):
    """[(label, value text, note)] of the energy performance section."""
    rows = []
    ss = financial.get("_self_sufficiency")
    if ss is not None:
        rows.append(("Demand covered by own supply (self-sufficiency)", fmt(100 * ss, "%"),
                     "load + heat pump, RES and battery"))
        rows.append(("Demand imported from the grid", fmt(100 * (1 - ss), "%"),
                     "all grid imports, incl. grid → battery"))
    rsc = financial.get("_res_self_consumption")
    if rsc is not None:
        rows.append(("RES generation used on site", fmt(100 * rsc, "%"), "the rest is sold or curtailed"))
    old = float(financial.get("_old_fuel_bill") or 0.0)
    if old > 0.005:
        still = old - float(financial.get("_fuel_save") or 0.0)
        lines = financial.get("_lines") or {}
        grid_hp = -float(lines.get("Cost: Grid → Heat Pump (heating)", 0.0))
        now = still + grid_hp
        note = (f"old heating still used {fmt(still, '€')} + grid electricity for heat-pump heating {fmt(grid_hp, '€')}"
                if still > 0.005 else f"grid electricity for heat-pump heating {fmt(grid_hp, '€')}")
        rows.append(("Annual heating cost", f"{fmt(old, '€')} → {fmt(now, '€')}", note))
    return rows


# highlighted numbers in the report text: (background, text) per meaning; text contrast ≥ 5.9:1 (WCAG AA)
HIGHLIGHT = {"blue": ("#e3eefb", "#1d4f91"),      # investment: CAPEX, OPEX, total cost
             "green": ("#e2f3e8", "#14653a"),     # savings, earnings, benefit, saved CO₂ / external cost
             "orange": ("#fdecdf", "#9a3f0c"),    # costs, grid imports, external costs
             "red": ("#fce6e5", "#a3190f"),       # not paid back, negative benefit, unmet demand
             "grey": ("#eef0f2", "#3d444c"),      # neutral values
             "band": ("#ebf2fa", "#1a3f6b")}      # section title band (blue, user 2026-12-07)
SECTION_BAR = "#2b6cb0"                                # accent bar at the start of each section band

PIE_COLORS = {"own": "#1baf7a", "grid": "#565c66", "fuel": "#eda100", "savings": "#1baf7a",
              "earnings": "#2a78d6", "costs": "#eb6834", "saved": "#1baf7a", "emitted": "#565c66"}


def pies(financial, emissions):
    """The three pies of the analysis report: [(title, [(label, value ≥ 0, colour key)], centre note)].
    A pie whose shares cannot be drawn (no data, negative part) is left out."""
    out = []
    ss = financial.get("_self_sufficiency")
    if ss is not None and 0 <= ss <= 1:
        out.append(("Self-sufficiency", [("Own supply (RES + battery)", 100 * ss, "own"),
                                         ("Grid imports", 100 * (1 - ss), "grid")], "share of demand"))
    parts = []
    for label, v in benefit_summary(financial):
        key = ("fuel" if label.startswith("Fuel") else "savings" if label.startswith("Electricity")
               else "earnings" if label.startswith("Earnings") else "costs")
        value = -v if key == "costs" else v
        if value >= 0.005:
            parts.append((label.split(" (")[0], value, key))
    if len(parts) >= 2:
        out.append(("Annual benefit", parts, "share of savings, earnings, costs"))
    if emissions:
        saved = emissions.get("_co2_saved_kg")
        after = emissions.get("CO₂ after (grid imports + old heating still used) [kg]")
        if isinstance(saved, (int, float)) and isinstance(after, (int, float)) and saved > 0 and after >= 0:
            out.append(("CO₂ balance", [("CO₂ saved", saved, "saved"), ("CO₂ still emitted", after, "emitted")],
                        "share of CO₂ before"))
    return out


def external_costs(emissions):
    """[(category, before €, after €, saved €)] + total row; [] when no external cost data."""
    ext = (emissions or {}).get("_external") or {}
    rows = [(k, b, a, b - a) for k, (b, a) in ext.items() if abs(b) >= 0.005 or abs(a) >= 0.005]
    if not rows:
        return []
    tb, ta = sum(r[1] for r in rows), sum(r[2] for r in rows)
    return rows + [("Total", tb, ta, tb - ta)]


# ── categories (coloured dot per B line / CO₂ term, same colours in the B chart) ─
CATEGORIES = ("savings", "earnings", "costs")
CATEGORY_LABEL = {"savings": "savings", "earnings": "earnings", "costs": "costs"}
B_GROUP, CO2_TERM_GROUP = "Annual benefit", "CO₂ saved per year, by term"


def benefit_category(label):
    """savings (fuel saving, electricity no longer bought) / earnings (exports) / costs (new grid purchases)."""
    if label.startswith(("Fuel saving", "Savings")):
        return "savings"
    if label.startswith("Earnings"):
        return "earnings"
    if label.startswith("Cost"):
        return "costs"
    return None


def row_category(group, label, value_text, style=""):
    """Category of a panel row, or None (no dot): B lines by their kind, CO₂ terms avoided (savings) / added (costs)."""
    if style in ("total", "muted", "warning"):
        return None
    if group == B_GROUP:
        return benefit_category(label)
    if group == CO2_TERM_GROUP and not label.startswith("CO₂ reduction"):
        return "costs" if str(value_text).startswith("−") else "savings"
    return None


# ── result series list (grouped like the configured inputs) ─────────────────────
SERIES_GROUPS = (("generation", "Generation"), ("battery", "Battery"), ("grid", "Grid"),
                 ("heat", "Heat pump, buffer tank, collector"), ("demand", "Demand"), ("prices", "Prices"),
                 ("money", "Hourly money flows (model)"), ("other", "Other"))


def series_group(name):
    n = name.lower()
    if "demand" in n:
        return "demand"
    if n.startswith(("pv", "wind")):
        return "generation"
    if n.startswith("battery"):
        return "battery"
    if n.startswith("grid"):
        return "grid"
    if n.startswith(("heat pump", "buffer", "solar collector", "unmet solar")):
        return "heat"
    if "price" in n:
        return "prices"
    if n in ("revenue", "cost", "savings", "net profit"):
        return "money"
    return "other"


def series_summary(name, values):
    """Second line of a result series: year total and peak for energy, mean and range for prices and contents."""
    a = np.asarray(values)
    if a.shape != (HOURS,) or not np.issubdtype(a.dtype, np.number):
        return f"{np.size(a)} values" if np.ndim(a) else str(values)
    a = a.astype(float)
    u = series_unit(name)
    if u == "kWh":
        return f"{fmt(a.sum(), 'kWh')}/yr · peak {fmt(a.max(), 'kWh')}/h"
    if u == "€":
        return f"{fmt(a.sum(), '€')}/yr"
    if u == "€/kWh":
        return f"mean {a.mean():.3f} €/kWh · {a.min():.3f} to {a.max():.3f}".replace("-", "−")
    return f"mean {fmt(a.mean(), 'kWh')} stored · max {fmt(a.max(), 'kWh')}"


# ── time series ─────────────────────────────────────────────────────────────────
def series_family(name):
    """Energy-colour family of a result series (theme.ENERGY keys)."""
    n = name.lower()
    if "price" in n or n in ("revenue", "cost", "savings", "net profit"):
        return "price"
    if "co₂" in n or "co2" in n:
        return "co2"
    if n.startswith("pv"):
        return "pv"
    if n.startswith("wind"):
        return "wind"
    if n.startswith("battery"):
        return "storage"
    if n.startswith(("heat", "buffer", "solar collector", "unmet solar")) or "heating" in n or "cooling" in n:
        return "heat"
    if n.startswith("grid"):
        return "grid"
    return "electricity"


def series_unit(name):
    """Unit of one hourly value of a result series."""
    n = name.lower()
    if "price" in n:
        return "€/kWh"
    if n in ("revenue", "cost", "savings", "net profit"):
        return "€"
    if "soe" in n:
        return "kWh stored"
    return "kWh"


def is_state(name):
    """Prices and storage contents are averaged over a month; energy and money are summed."""
    u = series_unit(name)
    return u in ("€/kWh", "kWh stored")


def monthly(values, name):
    """12 calendar-month values of an 8,760-h series: sum for energy and €, mean for prices and storage content.
    (Before, the year was cut into 730-h blocks and prices were summed.)"""
    a = np.asarray(values, dtype=float)
    out = []
    for m in range(12):
        part = a[MONTH_START[m]:MONTH_START[m] + MONTH_DAYS[m] * 24]
        out.append(float(part.mean() if is_state(name) else part.sum()))
    return out


def monthly_unit(name):
    u = series_unit(name)
    return {"kWh": "kWh per month", "€": "€ per month", "€/kWh": "€/kWh (monthly mean)",
            "kWh stored": "kWh stored (monthly mean)"}[u]
