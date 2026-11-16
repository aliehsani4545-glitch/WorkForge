"""System endpoints: health, info, engine registry and shutdown."""

from __future__ import annotations

import os
import platform
import sys
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Request, status

from app.engines.registry import list_engines
from app.models.common import EngineInfo, HealthResponse, SystemInfo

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
                      platform=platform.platform(), data_dir=str(s.data_dir), started_at=_STARTED_AT)


@router.get("/engines", response_model=list[EngineInfo])
def engines() -> list[EngineInfo]:
    return list_engines()


@router.post("/system/shutdown", status_code=status.HTTP_202_ACCEPTED)
def shutdown(request: Request) -> dict[str, str]:
    """Request a graceful shutdown. Main-process only (blocked by the IPC allowlist)."""
    request.app.state.request_shutdown()
    return {"status": "shutting_down"}
