"""Phase 1 contracts: projects, file grants, settings, audit events, backups.

Authoritative. Implementations must match these shapes exactly.
Change only with the lead architect's approval.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel

# ---------------------------------------------------------------- projects
PROJECT_NAME = Field(min_length=1, max_length=120)


class ProjectCreate(ApiModel):
    name: str = PROJECT_NAME
    description: str = Field(default="", max_length=4000)


class ProjectUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    archived: bool | None = None


class Project(ApiModel):
    id: str = Field(description="Stable ID, format 'prj_<16 hex>'")
    name: str
    description: str
    archived: bool
    created_at: datetime
    updated_at: datetime
    file_count: int = 0


# ---------------------------------------------------------------- file grants
class FileGrantCreate(ApiModel):
    """Main-process only. The renderer cannot reach this route (IPC allowlist)."""

    path: str = Field(min_length=1, max_length=4096)


class FileGrant(ApiModel):
    grant_id: str = Field(description="Opaque ID, format 'grt_<32 hex>'")
    name: str
    extension: str = Field(description="Lower-case, without dot, e.g. 'xlsx'")
    size_bytes: int
    created_at: datetime


# ---------------------------------------------------------------- settings
class Theme(StrEnum):
    system = "system"
    dark = "dark"
    light = "light"


class AppSettings(ApiModel):
    theme: Theme = Theme.system
    default_preview_rows: int = Field(default=200, ge=10, le=10_000)
    max_import_mb: int = Field(default=500, ge=1, le=10_000)
    random_seed_default: int = Field(default=42, ge=0)


class AppSettingsUpdate(ApiModel):
    theme: Theme | None = None
    default_preview_rows: int | None = Field(default=None, ge=10, le=10_000)
    max_import_mb: int | None = Field(default=None, ge=1, le=10_000)
    random_seed_default: int | None = Field(default=None, ge=0)


# ---------------------------------------------------------------- audit
class AuditEvent(ApiModel):
    id: int
    project_id: str
    timestamp: datetime
    actor: Literal["user", "system", "external_reviewer"]
    action: str = Field(examples=["project.created", "file.attached", "review.imported"])
    target: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------- backups
class BackupInfo(ApiModel):
    backup_id: str = Field(description="File stem of the backup archive")
    project_id: str
    created_at: datetime
    size_bytes: int
    sha256: str
