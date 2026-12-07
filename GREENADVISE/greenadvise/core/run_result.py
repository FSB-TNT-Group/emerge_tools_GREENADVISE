"""One finished optimisation run, with its reported numbers computed once (UI Phase 2).

The result panels (output list, financial, CO₂, report), the Excel export and the end-of-run notes all read the same
RunResult, so they cannot drift apart. Before, every panel kept its own parallel list and recomputed nothing but
had to be kept in step by index. No Qt.
"""
from dataclasses import dataclass, field

from greenadvise.core import kpi


@dataclass
class RunResult:
    name: str
    results: dict                    # hourly series and scalars from the optimisation
    metadata: dict                   # dialog inputs (CAPEX, OPEX, …) of the run
    selected_inputs: dict            # the inputs the run was built from
    financial: dict = field(default_factory=dict)     # kpi.financials
    emissions: dict = field(default_factory=dict)     # kpi.emissions

    @classmethod
    def compute(cls, name, results, metadata, selected_inputs):
        """Build the run and its reported numbers; raises (and nothing is shown) when an input is invalid."""
        return cls(name, results, metadata or {}, selected_inputs or {},
                   kpi.financials(results, metadata or {}, selected_inputs or {}),
                   kpi.emissions(results, metadata or {}, selected_inputs or {}))

    @property
    def series(self):
        """Result items listed in the output panel: everything with values (hourly series and per-run numbers)."""
        return {k: v for k, v in self.results.items()
                if v is not None and hasattr(v, "__len__") and len(v) > 0}

    @property
    def warnings(self):
        return list(self.financial.get("_warnings", []))
