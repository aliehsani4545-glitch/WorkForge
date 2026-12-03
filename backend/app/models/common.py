"""Shared API models. These are the authoritative data contracts.

The OpenAPI document generated from these models is exported to
``shared/contracts/openapi.json``. TypeScript types are generated from it.
Change these only with the lead architect's approval.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- errors
class ErrorBody(ApiModel):
    code: str = Field(description="Stable machine-readable error code")
    message: str
    details: Any | None = None


class ErrorEnvelope(ApiModel):
    error: ErrorBody


# ---------------------------------------------------------------- system
class HealthResponse(ApiModel):
    status: str = Field(examples=["ok"])
    version: str
    pid: int
    uptime_seconds: float


class SolverStatus(ApiModel):
    name: str = Field(description="e.g. 'OR-Tools'")
    available: bool
    version: str | None = None
    backends: list[str] = Field(default_factory=list, description="Usable backends, e.g. cp_sat, glop, scip")
    used_by: list[str] = Field(default_factory=list)
    reason: str | None = Field(None, description="Why the solver cannot be used (load error), when unavailable")


class SystemInfo(ApiModel):
    version: str
    python_version: str
    platform: str
    data_dir: str
    started_at: datetime
    solvers: list[SolverStatus] = Field(default_factory=list)


# ---------------------------------------------------------------- engines
class EngineStatus(StrEnum):
    available = "available"   # implemented and tested
    partial = "partial"       # some documented capabilities implemented
    planned = "planned"       # not implemented yet


class EngineInfo(ApiModel):
    id: str = Field(examples=["file_intelligence"])
    number: int = Field(ge=1, le=14)
    name: str
    description: str
    status: EngineStatus
    phase: int = Field(description="Roadmap phase in which the engine is delivered")
    capabilities: list[str] = Field(default_factory=list,
                                    description="Capabilities that are actually implemented")


# ---------------------------------------------------------------- jobs
class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


TERMINAL_JOB_STATUSES = frozenset({JobStatus.succeeded, JobStatus.failed, JobStatus.cancelled})


class Job(ApiModel):
    id: str
    kind: str = Field(description="Job type, e.g. 'file.inspect'")
    project_id: str | None = None
    status: JobStatus
    progress: float | None = Field(default=None, ge=0.0, le=1.0,
                                   description="Fraction complete; null when indeterminate")
    message: str | None = Field(default=None, description="Latest human-readable progress message")
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancel_requested: bool = False
    result: Any | None = None
    error: ErrorBody | None = None
