"""Implementations of the catalogued verification methods.

Each implementation takes ``(parameters, ctx, file)`` where ``parameters`` are
validated against the method's schema with defaults applied, and returns a
:class:`~app.engines.cross_validation.outcome.MethodResult` or raises
:class:`~app.engines.cross_validation.outcome.NotVerifiable`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..outcome import MethodResult
from ..providers import FileRef, VerificationContext
from . import formula, intervals, optimization, results, rule_cell, schedule, table_checks, workload

MethodFn = Callable[[dict[str, Any], VerificationContext, FileRef | None], MethodResult]

IMPLEMENTATIONS: dict[str, MethodFn] = {
    "formula_pattern_comparison": formula.run,
    "workload_distribution": workload.run,
    "interval_overlap": intervals.run,
    "duplicate_records": table_checks.duplicate_records,
    "missing_values": table_checks.missing_values,
    "outlier_presence": table_checks.outlier_presence,
    "rule_check": rule_cell.rule_check,
    "cell_value_check": rule_cell.cell_value_check,
    "schedule_scenario": schedule.run,
    "result_metric_check": results.run,
    "optimization_scenario": optimization.run,
}
