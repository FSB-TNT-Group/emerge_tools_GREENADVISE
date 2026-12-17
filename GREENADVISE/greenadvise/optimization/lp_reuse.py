"""Battery size sweep: the LP file is written once and re-solved with other battery numbers.

Pyomo's writer took 1.5 s of the ~3.5 s of every solve (T5_B, measured 2026-12-17). The model is written once with
sentinel values for the battery capacity and power; for every point the sentinels are replaced in the text and CBC is
run with the command line Pyomo uses (CBCplugin.create_command_line), and the solution is loaded into the model.
Measured: ~1.9 s per point instead of ~3.5 s, same objective and flows (tests/test_sweep.py).
"""
import os
import subprocess

import pyomo.environ as pye

from greenadvise.core import model_builder
from greenadvise.optimization.cbc_path import get_cbc_executable_path

SENTINEL_E = 987654.321          # kWh, appears only as the battery state bound (and 0.5 × it as the start state)
SENTINEL_P = 876543.21           # kW, appears only in the charge and discharge limits


class ReusedLP:
    def __init__(self, model, prep, workdir):
        """Writes the LP of `model` (built with a battery) with the sentinels; raises ValueError when they are not
        found exactly where expected (then the caller solves with Pyomo as usual)."""
        self.model, self.prep = model, prep
        self.lp, self.soln = os.path.join(workdir, "point.lp"), os.path.join(workdir, "point.soln")
        e, p = prep.battery_capacity, prep.battery_rated_power
        model_builder.set_battery(model, prep, SENTINEL_E, SENTINEL_P)
        try:
            template = os.path.join(workdir, "template.lp")
            _, smap_id = model.write(template, io_options={"symbolic_solver_labels": False})
            self.symbols = model.solutions.symbol_map[smap_id].bySymbol
            with open(template) as f:
                self.text = f.read()
        finally:
            model_builder.set_battery(model, prep, e, p)
        n = model_builder.HOURS * len(model.S)
        self.keys = (repr(0.5 * SENTINEL_E), repr(SENTINEL_E), repr(SENTINEL_P))   # half first: it is not in E
        counts = tuple(self.text.count(k) for k in self.keys)
        if counts != (len(model.S), n, 3 * n):
            raise ValueError(f"battery sentinels found {counts} times, expected {(len(model.S), n, 3 * n)}")

    def solve(self, capacity, power, should_stop=lambda: False):
        """Same contract as deterministic.solve for the model of this LP with another battery."""
        from greenadvise.optimization.deterministic import Cancelled, SolveError
        if should_stop():
            raise Cancelled("Optimization cancelled by user.")
        text = self.text
        for key, value in zip(self.keys, (0.5 * capacity, capacity, power)):
            text = text.replace(key, repr(float(value)))
        with open(self.lp, "w") as f:
            f.write(text)
        if os.path.exists(self.soln):
            os.remove(self.soln)
        subprocess.run([get_cbc_executable_path(), "-seconds", "300", "-ratio", "0.01", "-printingOptions", "all",
                        "-import", self.lp, "-stat=1", "-solve", "-solu", self.soln],
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if should_stop():
            raise Cancelled("Optimization cancelled by user.")
        if not os.path.exists(self.soln):
            raise SolveError("Optimization failed or was infeasible.")
        model_builder.set_battery(self.model, self.prep, capacity, power)
        with open(self.soln) as f:
            head = f.readline().split()
            if not head or head[0] != "Optimal":
                if head[:1] in (["Infeasible"], ["PrimalInfeasible"], ["Unbounded"]):
                    raise SolveError("Optimization failed or was infeasible.")
                raise SolveError("The solver stopped without an optimal solution "
                                 f"(termination: {' '.join(head[:4]) or 'no solution'}).")
            for line in f:
                tok = line.split()
                if tok and tok[0] == "**":            # CBC marks values outside their bounds
                    tok = tok[1:]
                obj = self.symbols.get(tok[1]) if len(tok) > 2 else None
                if obj is not None and obj.ctype is pye.Var:
                    obj.set_value(float(tok[2]), skip_validation=True)
        self.prep.objective = pye.value(self.model.obj)
        return self.prep.extract_results(self.model)
