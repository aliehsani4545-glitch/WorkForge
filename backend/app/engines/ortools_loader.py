"""OR-Tools, loaded once and optionally.

OR-Tools ships native DLLs. If they cannot be loaded (for example Windows Smart App Control or another
application-control policy refuses them, WinError 4551), WorkForge must still start: every module that does not
solve keeps working, and Scheduling/Optimization refuse their solves with :class:`SolverUnavailable`, which states
the reason. Nothing falls back silently to a different solver.
"""

from __future__ import annotations

from typing import Any

from app.core.errors import WorkForgeError

cp_model: Any
pywraplp: Any
ORTOOLS_VERSION: str | None = None
try:
    from ortools.linear_solver import pywraplp
    from ortools.sat.python import cp_model
    import ortools as _ortools
    ORTOOLS_VERSION = str(getattr(_ortools, "__version__", "unknown"))
    ORTOOLS_ERROR: str | None = None
except (ImportError, OSError) as exc:  # pragma: no cover - depends on the machine
    cp_model = None
    pywraplp = None
    ORTOOLS_ERROR = f"OR-Tools could not be loaded: {type(exc).__name__}: {exc}"


class SolverUnavailable(WorkForgeError):
    status_code = 503
    code = "solver_unavailable"


def require_ortools() -> None:
    if ORTOOLS_ERROR is not None:
        raise SolverUnavailable(
            "The OR-Tools solver is not available on this machine, so this solve cannot run. "
            "Other modules are unaffected.", details={"reason": ORTOOLS_ERROR})
