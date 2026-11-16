"""Engine 03 - Workbook X-Ray.

Static (text-only) analysis of Excel formulas in .xlsx / .xlsm workbooks:
reference extraction, relative normalisation, formula groups, inconsistency
detection, sheet dependencies, broken references, named-range checks, a
dependency graph with cycle detection, and formula diffs between workbooks.
Formulas are never evaluated and macros are never executed.
"""

from .diff import diff_workbook_formulas
from .engine import ENGINE_VERSION, analyze_workbook, compare_formula_pattern
from .loader import SUPPORTED_EXTENSIONS

__all__ = ["ENGINE_VERSION", "SUPPORTED_EXTENSIONS", "analyze_workbook", "compare_formula_pattern",
           "diff_workbook_formulas"]
