"""Battery size sweep: the deterministic run repeated for a range of battery capacities (no Qt, model unchanged).

Each size is solved with the existing LP; the reported numbers come from kpi.financials (never from the objective),
so a row of the sweep matches the Financial panel of the same size opened as a run.
"""
import copy
import math
from dataclasses import dataclass, field

from greenadvise.core import kpi
from greenadvise.core.numparse import parse_number

MAX_POINTS = 50
BATTERY = "Battery Inputs"


@dataclass
class SweepSettings:
    e_min: int                      # kWh
    e_max: int                      # kWh
    step: int = 1                   # kWh
    capex_per_kwh: float = 400.0
    c_rate: float = 0.5             # rated power per kWh of capacity [kW/kWh]


@dataclass
class SweepPoint:
    capacity_kwh: float
    power_kw: float
    annual_benefit: float = math.nan      # kpi _benefit, whole system
    marginal_benefit: float = math.nan    # benefit(E) − benefit(0), filled in at the end
    battery_capex: float = 0.0            # capex_per_kwh · E (one battery)
    total_capex: float = math.nan         # kpi _capex (all technologies, battery × BATTERY_REPLACEMENTS)
    net_20y: float = math.nan
    roi_pct: float | None = None
    payback_years: float | None = None
    self_sufficiency_pct: float | None = None
    grid_to_battery_kwh: float = 0.0
    battery_discharge_kwh: float = 0.0
    cycles_per_year: float = 0.0
    objective: float = math.nan           # LP objective (checks only, not money)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return not math.isnan(self.net_20y)


def sizes(settings):
    return list(range(int(settings.e_min), int(settings.e_max) + 1, int(settings.step)))


def entered_battery(selected_inputs):
    """(capacity kWh, rated power kW) of the entered battery; 0 when not entered (battery saved for a sweep only)."""
    b = selected_inputs.get(BATTERY) or {}
    return tuple(parse_number(b.get(k) or 0) for k in ("capacity", "rated_power"))


def sweep_only(battery_inputs):
    """True for a battery saved with 'Sweep optimization' (no size entered: only a sweep can use it)."""
    return bool((battery_inputs or {}).get("sweep"))


def default_settings(battery_inputs):
    """Defaults of the sweep form: 0 to 2 × the entered size (20 kWh if none), C-rate of the entered battery."""
    try:
        cap, power = entered_battery({BATTERY: battery_inputs})
    except ValueError:
        cap = power = 0.0
    if sweep_only(battery_inputs) or cap <= 0:
        return SweepSettings(0, 20)
    return SweepSettings(0, max(1, round(2 * cap)), c_rate=power / cap if power > 0 else 0.5)


def validate(selected_inputs, settings):
    """Raises ValueError with a message for the user when the sweep cannot run."""
    if BATTERY not in selected_inputs:
        raise ValueError("Select a battery to run a size sweep.")
    errors = []
    if settings.c_rate <= 0:
        errors.append("C-rate must be above 0 kW/kWh.")
    if settings.step <= 0:
        errors.append("Step must be above 0 kWh.")
    if not 0 <= settings.e_min < settings.e_max:
        errors.append(f"'From' must be 0 or more and below 'To' (got {settings.e_min} to {settings.e_max} kWh).")
    elif settings.step > 0 and len(sizes(settings)) > MAX_POINTS:
        errors.append(f"At most {MAX_POINTS} sizes per sweep (got {len(sizes(settings))}).")
    if settings.capex_per_kwh < 0:
        errors.append("Battery CapEX must be 0 €/kWh or more.")
    if errors:
        raise ValueError("Please check the sweep settings:\n• " + "\n• ".join(errors))


def _num(x):
    return f"{x:.10g}"


def make_inputs(selected_inputs, metadata, E, settings):
    """Deep copies for size E: capacity E, power E · c_rate, CapEX capex_per_kwh · E.
    E == 0 removes the battery from both (else kpi would still count its CapEX)."""
    sel, meta = copy.deepcopy(selected_inputs), copy.deepcopy(metadata)
    if E == 0:
        sel.pop(BATTERY, None)
        meta.pop(BATTERY, None)
        return sel, meta
    for d in (sel, meta):
        if BATTERY in d:
            d[BATTERY] = dict(d[BATTERY], capacity=_num(E), rated_power=_num(E * settings.c_rate),
                              capex=_num(settings.capex_per_kwh * E))
            d[BATTERY].pop("sweep", None)                         # a fixed size now: an ordinary battery
    return sel, meta


def _number_or_none(v):
    return float(v) if isinstance(v, (int, float)) else None


def run_point(selected_inputs, metadata, E, settings, should_stop=lambda: False):
    """make_inputs → OptimizationInputPreparator → solve → kpi.financials → SweepPoint (hourly series not kept).
    A failed solve is written into the point's warnings; Cancelled is raised."""
    from greenadvise.optimization import deterministic as det     # Qt module: imported only when solving
    sel, meta = make_inputs(selected_inputs, metadata, E, settings)
    point = SweepPoint(capacity_kwh=float(E), power_kw=E * settings.c_rate,
                       battery_capex=settings.capex_per_kwh * E)
    try:
        prep = det.OptimizationInputPreparator(sel)
        results = det.solve(prep, should_stop)
    except det.Cancelled:
        raise
    except Exception as e:
        point.warnings.append(f"{E} kWh: {e}")
        return point
    fin = kpi.financials(results, meta, sel)
    discharge = float(kpi.series(results, "Battery discharge").sum())
    ss = fin["_self_sufficiency"]
    point.annual_benefit = fin["_benefit"]
    point.total_capex = fin["_capex"]
    point.net_20y = kpi.YEARS * (fin["_benefit"] - fin["_opex"]) - fin["_capex"]     # numerator of kpi's ROI
    point.roi_pct = _number_or_none(fin[f"ROI ({kpi.YEARS} years) [%]"])
    point.payback_years = _number_or_none(fin["Payback Time [years]"])
    point.self_sufficiency_pct = 100 * ss if ss is not None else None
    point.grid_to_battery_kwh = fin["_kwh"]["G→B"]
    point.battery_discharge_kwh = discharge
    point.cycles_per_year = discharge / E if E else 0.0
    point.objective = prep.objective
    point.warnings.extend(fin["_warnings"])
    return point


def run_sweep(selected_inputs, metadata, settings, on_progress=None, should_stop=lambda: False):
    """Solves every size in order; on_progress(k, n, point) after each. Stops after the current size when
    should_stop() is True and returns the points so far. Fills marginal_benefit at the end."""
    validate(selected_inputs, settings)
    from greenadvise.optimization.deterministic import Cancelled
    todo, points, base = sizes(settings), [], None
    try:
        for k, E in enumerate(todo, 1):
            if should_stop():
                break
            points.append(run_point(selected_inputs, metadata, E, settings, should_stop))
            if on_progress:
                on_progress(k, len(todo), points[-1])
        base = next((p for p in points if p.capacity_kwh == 0), None)
        if base is None and points and not should_stop():
            base = run_point(selected_inputs, metadata, 0, settings, should_stop)   # 'From' > 0: one extra run
    except Cancelled:
        base = base or next((p for p in points if p.capacity_kwh == 0), None)
    if base is not None and base.ok:
        for p in points:
            p.marginal_benefit = p.annual_benefit - base.annual_benefit
    return points


# (column title, SweepPoint attribute): the results table and the Excel sheet
COLUMNS = (("Capacity [kWh]", "capacity_kwh"), ("Power [kW]", "power_kw"),
           ("Annual benefit [€]", "annual_benefit"), ("Battery benefit (marginal) [€]", "marginal_benefit"),
           ("Battery CapEX [€]", "battery_capex"), (f"Net {kpi.YEARS} y [€]", "net_20y"),
           ("ROI [%]", "roi_pct"), ("Payback [years]", "payback_years"),
           ("Self-sufficiency [%]", "self_sufficiency_pct"), ("Cycles/year", "cycles_per_year"))


def battery_cost_per_year(point):
    """Yearly cost of the battery as kpi counts it: CapEX × replacements spread over YEARS."""
    return point.battery_capex * kpi.BATTERY_REPLACEMENTS / kpi.YEARS


def best(points):
    """The size with the largest net value over YEARS (None if no size solved)."""
    good = [p for p in points if p.ok]
    return max(good, key=lambda p: p.net_20y) if good else None


def flat_range(points, tol=0.05):
    """(smallest, largest) size whose net_20y is within tol · |best| of the best."""
    b = best(points)
    if b is None:
        return None
    near = [p.capacity_kwh for p in points if p.ok and p.net_20y >= b.net_20y - tol * abs(b.net_20y)]
    return min(near), max(near)
