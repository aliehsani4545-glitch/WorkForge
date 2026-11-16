"""Application service container.

``create_app`` builds the container eagerly and stores it on
``app.state.services``, so storage is initialised (and migrated) before the
first request. The FastAPI lifespan is used only to shut the job manager down
on exit. Routers obtain the container through :func:`get_services`.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.core.config import Settings
from app.jobs.manager import JobManager
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.backups import BackupService
from app.storage.catalog import Catalog
from app.storage.grants import GrantService
from app.storage.layout import DataLayout
from app.storage.projects import ProjectService
from app.storage.settings_store import SettingsService

JOB_SHUTDOWN_TIMEOUT_SECONDS = 3.0


@dataclass
class Services:
    layout: DataLayout
    catalog: Catalog
    project_dbs: ProjectDatabases
    audit: AuditService
    settings: SettingsService
    projects: ProjectService
    grants: GrantService
    backups: BackupService
    jobs: JobManager

    def close(self) -> None:
        self.jobs.shutdown(timeout=JOB_SHUTDOWN_TIMEOUT_SECONDS)


def build_services(settings: Settings) -> Services:
    layout = DataLayout(settings.data_dir)
    catalog = Catalog(layout)
    project_dbs = ProjectDatabases(layout)
    audit = AuditService(project_dbs)
    app_settings = SettingsService(catalog)
    projects = ProjectService(catalog, project_dbs, audit)
    return Services(
        layout=layout, catalog=catalog, project_dbs=project_dbs, audit=audit,
        settings=app_settings, projects=projects,
        grants=GrantService(catalog, app_settings),
        backups=BackupService(layout, projects, audit, app_version=settings.version),
        jobs=JobManager(),
    )


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services
