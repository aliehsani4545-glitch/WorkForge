"""WorkForge starts and stays usable when OR-Tools' native libraries cannot be loaded (e.g. Windows application
control); solves are refused with the reason instead of crashing the backend or switching solvers silently."""

from __future__ import annotations

import pytest

from app.engines import ortools_loader
from app.engines.optimization import backends
from app.engines.scheduling import solver

from .test_comparison_api import _poll, _small_problem
from .test_xray_api import P, _project

REASON = "OR-Tools could not be loaded: OSError: [WinError 4551] (simulated)"


@pytest.fixture()
def no_ortools(monkeypatch):
    monkeypatch.setattr(ortools_loader, "ORTOOLS_ERROR", REASON)
    monkeypatch.setattr(backends, "ORTOOLS_ERROR", REASON)


def test_solves_are_refused_with_the_reason(no_ortools):
    from app.models.scheduling import SchedulingProblem
    with pytest.raises(ortools_loader.SolverUnavailable) as exc:
        solver.solve(SchedulingProblem.model_validate(_small_problem()))
    assert exc.value.status_code == 503 and exc.value.details == {"reason": REASON}
    assert backends.available_linear_backends() == []
    with pytest.raises(ortools_loader.SolverUnavailable):
        backends.solve_linear(None, "glop", None)  # type: ignore[arg-type]


def test_backend_serves_other_modules_and_fails_solve_jobs_honestly(client, no_ortools):
    assert client.get("/api/v1/system/health").status_code == 200
    pid = _project(client, "NoSolver")["id"]
    job = _poll(client, client.post(f"{P}/{pid}/scheduling/runs",
                                    json={"problem": _small_problem()}).json()["id"], timeout=60)
    assert job["status"] == "failed"
    assert job["error"]["code"] == "solver_unavailable" and job["error"]["details"]["reason"] == REASON


def test_system_info_reports_solver_availability_and_reason(client, monkeypatch):
    info = client.get("/api/v1/system/info").json()
    ort = next(s for s in info["solvers"] if s["name"] == "OR-Tools")
    assert ort["available"] is (ortools_loader.ORTOOLS_ERROR is None)
    if ort["available"]:
        assert ort["version"] and "cp_sat" in ort["backends"] and ort["reason"] is None
    monkeypatch.setattr(ortools_loader, "ORTOOLS_ERROR", REASON)
    monkeypatch.setattr(backends, "ORTOOLS_ERROR", REASON)
    ort = client.get("/api/v1/system/info").json()["solvers"][0]
    assert ort == {**ort, "available": False, "backends": [], "reason": REASON}
