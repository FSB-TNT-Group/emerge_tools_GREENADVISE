"""Battery size sweep: the deterministic run repeated over a grid of battery capacities and powers (no Qt).

The LP is unchanged. It is built and written once with a battery; between the points only its capacity and power
change (mutable parameters, model_builder.set_battery; numbers in the LP file, optimization/lp_reuse.py). The point
without a battery (0 kWh) is its own run. The
reported numbers come from kpi.financials (never from the objective), so a row of the sweep matches the Financial
panel of the same battery opened as a run.
"""
import copy
import math
import tempfile
from dataclasses import dataclass, field

from greenadvise.core import kpi
from greenadvise.core.numparse import parse_number

MAX_POINTS = 1000
BATTERY = "Battery Inputs"
SECONDS_PER_RUN = (2, 8)           # measured with the LP written once: ~1.9 s (PV + battery) to ~6 s (all technologies)


@dataclass
class SweepSettings:
    e_min: int                      # kWh
    e_max: int                      # kWh
    step: int = 1                   # kWh
    capex_per_kwh: float = 400.0
    p_min: float = 0.5              # kW
    p_max: float = 20.0             # kW
    p_step: float = 2.0             # kW
    capex_per_kw: float = 0.0       # € per kW of power (inverter); 0: the largest power is never worse


@dataclass
class SweepPoint:
    capacity_kwh: float
    power_kw: float
    annual_benefit: float = math.nan      # kpi _benefit, whole system
    marginal_benefit: float = math.nan    # benefit(E, P) − benefit(0), filled in at the end
    battery_capex: float = 0.0            # €/kWh · E + €/kW · P (one battery)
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


def powers(settings):
    """p_min, p_min + p_step, … and always p_max."""
    out, p = [], float(settings.p_min)
    while p < settings.p_max - 1e-9:
        out.append(round(p, 6))
        p += settings.p_step
    return out + [float(settings.p_max)]


def grid(settings):
    """(capacity, power) of every run: 0 kWh once (no battery), then every capacity × every power."""
    return [(0, 0.0) if E == 0 else (E, P) for E in sizes(settings) for P in ([0.0] if E == 0 else powers(settings))]


def minutes(n):
    """(low, high) expected minutes for n runs."""
    return max(1, round(n * SECONDS_PER_RUN[0] / 60)), max(1, round(n * SECONDS_PER_RUN[1] / 60))


def entered_battery(selected_inputs):
    """(capacity kWh, rated power kW) of the entered battery; 0 when not entered (battery saved for a sweep only)."""
    b = selected_inputs.get(BATTERY) or {}
    return tuple(parse_number(b.get(k) or 0) for k in ("capacity", "rated_power"))


def sweep_only(battery_inputs):
    """True for a battery saved with 'Sweep optimization' (no size entered: only a sweep can use it)."""
    return bool((battery_inputs or {}).get("sweep"))


def default_settings(battery_inputs):
    """Defaults of the sweep form: capacity 0 to 2 × the entered size (20 kWh if none), power 0.5 to 20 kW."""
    try:
        cap = entered_battery({BATTERY: battery_inputs})[0]
    except ValueError:
        cap = 0.0
    if sweep_only(battery_inputs) or cap <= 0:
        return SweepSettings(0, 20)
    return SweepSettings(0, max(1, round(2 * cap)))


def validate(selected_inputs, settings):
    """Raises ValueError with a message for the user when the sweep cannot run."""
    if BATTERY not in selected_inputs:
        raise ValueError("Select a battery to run a size sweep.")
    errors = []
    if settings.step <= 0:
        errors.append("Capacity step must be above 0 kWh.")
    if not 0 <= settings.e_min < settings.e_max:
        errors.append(f"Capacity 'From' must be 0 or more and below 'To' (got {settings.e_min} to {settings.e_max} kWh).")
    if settings.p_step <= 0:
        errors.append("Power step must be above 0 kW.")
    if not 0 < settings.p_min <= settings.p_max:
        errors.append(f"Power 'From' must be above 0 and at most 'To' (got {settings.p_min:g} to {settings.p_max:g} kW).")
    if not errors and len(grid(settings)) > MAX_POINTS:
        errors.append(f"At most {MAX_POINTS} runs per sweep (got {len(grid(settings))}): use larger steps.")
    if settings.capex_per_kwh < 0 or settings.capex_per_kw < 0:
        errors.append("Battery CapEX must be 0 or more.")
    if errors:
        raise ValueError("Please check the sweep settings:\n• " + "\n• ".join(errors))


def _num(x):
    return f"{x:.10g}"


def battery_capex(E, P, settings):
    return settings.capex_per_kwh * E + settings.capex_per_kw * P if E else 0.0


def make_inputs(selected_inputs, metadata, E, P, settings):
    """Deep copies for capacity E and power P with CapEX €/kWh · E + €/kW · P.
    E == 0 removes the battery from both (else kpi would still count its CapEX)."""
    sel, meta = copy.deepcopy(selected_inputs), copy.deepcopy(metadata)
    if E == 0:
        sel.pop(BATTERY, None)
        meta.pop(BATTERY, None)
        return sel, meta
    for d in (sel, meta):
        if BATTERY in d:
            d[BATTERY] = dict(d[BATTERY], capacity=_num(E), rated_power=_num(P),
                              capex=_num(battery_capex(E, P, settings)))
            d[BATTERY].pop("sweep", None)                         # a fixed size now: an ordinary battery
    return sel, meta


def _number_or_none(v):
    return float(v) if isinstance(v, (int, float)) else None


def run_point(selected_inputs, metadata, E, P, settings, should_stop=lambda: False, cache=None):
    """make_inputs → solve → kpi.financials → SweepPoint (hourly series not kept).
    With a `cache` dict (with "dir", a scratch folder), the model with a battery is built and its LP file written
    once; afterwards only the battery capacity and power change (lp_reuse). A failed solve is written into the
    point's warnings; Cancelled is raised."""
    from greenadvise.optimization import deterministic as det     # Qt module: imported only when solving
    from greenadvise.core import model_builder
    sel, meta = make_inputs(selected_inputs, metadata, E, P, settings)
    point = SweepPoint(capacity_kwh=float(E), power_kw=float(P), battery_capex=battery_capex(E, P, settings))
    try:
        if E and cache is not None and "model" in cache:
            prep, model = cache["prep"], cache["model"]
            if cache.get("lp"):
                results = cache["lp"].solve(float(E), float(P), should_stop)
            else:
                model_builder.set_battery(model, prep, float(E), float(P))
                results = det.solve(prep, should_stop, model=model)
        else:
            prep = det.OptimizationInputPreparator(sel)
            model = det.build(prep)
            results = det.solve(prep, should_stop, model=model)
            if E and cache is not None:
                cache.update(prep=prep, model=model, lp=_reused_lp(model, prep, cache.get("dir")))
    except det.Cancelled:
        raise
    except Exception as e:
        point.warnings.append(f"{E} kWh / {P:g} kW: {e}")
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


def _reused_lp(model, prep, workdir):
    """The LP written once for the later points, or None (then each point is solved through Pyomo)."""
    from greenadvise.optimization.lp_reuse import ReusedLP
    if not workdir:
        return None
    try:
        return ReusedLP(model, prep, workdir)
    except Exception:                         # sentinels not found: slower, but the same results
        return None


def run_sweep(selected_inputs, metadata, settings, on_progress=None, should_stop=lambda: False):
    """Solves every (capacity, power) in order; on_progress(k, n, point) after each. Stops after the current run when
    should_stop() is True and returns the points so far. Fills marginal_benefit at the end."""
    validate(selected_inputs, settings)
    with tempfile.TemporaryDirectory(prefix="greenadvise_sweep_") as workdir:
        return _run(selected_inputs, metadata, settings, on_progress, should_stop, {"dir": workdir})


def _run(selected_inputs, metadata, settings, on_progress, should_stop, cache):
    from greenadvise.optimization.deterministic import Cancelled
    todo, points, base = grid(settings), [], None
    try:
        for k, (E, P) in enumerate(todo, 1):
            if should_stop():
                break
            points.append(run_point(selected_inputs, metadata, E, P, settings, should_stop, cache))
            if on_progress:
                on_progress(k, len(todo), points[-1])
        base = next((p for p in points if p.capacity_kwh == 0), None)
        if base is None and points and not should_stop():
            base = run_point(selected_inputs, metadata, 0, 0.0, settings, should_stop)   # 'From' > 0: one extra run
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


def best(points):
    """The battery with the largest net value over YEARS (None if nothing solved)."""
    good = [p for p in points if p.ok]
    return max(good, key=lambda p: p.net_20y) if good else None


def flat_range(points, tol=0.05):
    """(smallest, largest) capacity whose net_20y (at any power) is within tol · |best| of the best."""
    b = best(points)
    if b is None:
        return None
    near = [p.capacity_kwh for p in points if p.ok and p.net_20y >= b.net_20y - tol * abs(b.net_20y)]
    return min(near), max(near)
