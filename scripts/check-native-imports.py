"""Verify that every native dependency imports on this machine.

Windows Smart App Control (or WDAC) can block unsigned or low-reputation
native DLLs. Run this after any dependency change:

    backend/.venv/Scripts/python.exe scripts/check-native-imports.py
"""

from __future__ import annotations

import importlib
import sys

MODULES = [
    "pydantic_core", "numpy", "numpy.random", "polars", "duckdb", "pyarrow", "pyarrow.parquet", "openpyxl",
    "fastexcel", "scipy.stats", "scipy.optimize", "sympy", "networkx", "statsmodels.api",
    "sklearn.linear_model", "ortools.sat.python.cp_model", "ortools.linear_solver.pywraplp",
    "jsonschema", "hypothesis",
]


def main() -> int:
    failed = 0
    for name in MODULES:
        try:
            importlib.import_module(name)
            print(f"OK    {name}")
        except Exception as exc:  # noqa: BLE001 - report every failure
            failed += 1
            print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
    print(f"\n{len(MODULES) - failed}/{len(MODULES)} modules imported")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
