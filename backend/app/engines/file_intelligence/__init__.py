"""Engine 01 - File Intelligence.

Read-only structural inspection of tabular files (.xlsx/.xlsm, .csv/.tsv,
.json/JSON Lines, .parquet) into :class:`app.models.files.FileInspection`.
Macros are never executed and Excel formulas are never recalculated.
"""

from .engine import ENGINE_VERSION, SUPPORTED_EXTENSIONS, inspect_file

__all__ = ["ENGINE_VERSION", "SUPPORTED_EXTENSIONS", "inspect_file"]
