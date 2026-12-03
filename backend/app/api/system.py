"""System endpoints: health, info, engine registry and shutdown."""

from __future__ import annotations

import os
import platform
import sys
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Request, status

from app.engines.registry import list_engines
from app.engines import ortools_loader
from app.engines.optimization import backends as opt_backends
from app.engines.optimization.backends import available_linear_backends
from app.models.common import EngineInfo, HealthResponse, SolverStatus, SystemInfo

router = APIRouter(tags=["system"])

_STARTED_MONO = time.monotonic()
_STARTED_AT = datetime.now(timezone.utc)


@router.get("/system/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    return HealthResponse(status="ok", version=request.app.state.settings.version,
                          pid=os.getpid(), uptime_seconds=round(time.monotonic() - _STARTED_MONO, 3))


@router.get("/system/info", response_model=SystemInfo)
def info(request: Request) -> SystemInfo:
    s = request.app.state.settings
    return SystemInfo(version=s.version, python_version=sys.version.split()[0],
                      platform=platform.platform(), data_dir=str(s.data_dir), started_at=_STARTED_AT,
                      solvers=[solver_status(), highs_status()])


def solver_status() -> SolverStatus:
    ok = ortools_loader.ORTOOLS_ERROR is None
    return SolverStatus(name="OR-Tools", available=ok, version=ortools_loader.ORTOOLS_VERSION,
                        backends=(["cp_sat", *available_linear_backends()] if ok else []),
                        used_by=["Scheduling Lab", "Optimization Lab", "schedule verification", "Model Studio steps"],
                        reason=ortools_loader.ORTOOLS_ERROR)


def highs_status() -> SolverStatus:
    ok = opt_backends.HIGHS_ERROR is None
    return SolverStatus(name="HiGHS (SciPy)", available=ok, version=opt_backends.HIGHS_VERSION,
                        backends=["highs"] if ok else [],
                        used_by=["Optimization Lab: LP and MIP models when OR-Tools is unavailable, or when chosen "
                                 "(not all-different constraints, not Scheduling)"],
                        reason=opt_backends.HIGHS_ERROR)


@router.get("/engines", response_model=list[EngineInfo])
def engines() -> list[EngineInfo]:
    return list_engines()


@router.post("/system/shutdown", status_code=status.HTTP_202_ACCEPTED)
def shutdown(request: Request) -> dict[str, str]:
    """Request a graceful shutdown. Main-process only (blocked by the IPC allowlist)."""
    request.app.state.request_shutdown()
    return {"status": "shutting_down"}
