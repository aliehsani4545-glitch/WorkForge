"""Comparison Intelligence (Engine 10): metric-by-metric result comparison, cell-level workbook comparison
and side builders for datasets, workbooks and scheduling runs. Pure functions; no storage, no HTTP."""

from .cells import compare_workbook_cells
from .metrics import Side, bases_compatible, compare_sides, compare_values, parameter_differences
from .sides import dataset_sides, result_side, schedule_side, workbook_sides

ENGINE_VERSION = "1.0"

__all__ = ["ENGINE_VERSION", "Side", "bases_compatible", "compare_sides", "compare_values", "compare_workbook_cells",
           "dataset_sides", "parameter_differences", "result_side", "schedule_side", "workbook_sides"]
