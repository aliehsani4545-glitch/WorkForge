"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import FastAPI

from app import API_PREFIX
from app.api import data_quality, files, jobs, project_files, projects, results, reviews, rules, scheduling, system, xray
from app.api import statistics
from app.api import optimization
from app.api import reports as reports_api
from app.api import comparison
from app.api import exports as exports_api
from app.api import settings as settings_api
from app.api import graph as graph_api
from app.api import cases as cases_api
from app.api import risk_register as risk_register_api
from app.api import simulation
from app.api import model_studio
from app.core.config import Settings
from app.core.errors import install_error_handlers
from app.core.security import LocalAuthMiddleware
from app.core.services import build_services
from app.models.common import ErrorEnvelope


def create_app(settings: Settings, *, request_shutdown: Callable[[], None] | None = None) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    # Built eagerly so storage is migrated before serving and app.state.services
    # exists even when the lifespan is not run. The lifespan only stops jobs.
    services = build_services(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            services.close()

    app = FastAPI(
        title="Ultimate WorkForge API",
        version=settings.version,
        docs_url=None,
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        responses={"default": {"model": ErrorEnvelope, "description": "Error envelope"}},
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.request_shutdown = request_shutdown or (lambda: None)
    app.state.services = services

    install_error_handlers(app)
    app.include_router(system.router, prefix=API_PREFIX)
    app.include_router(projects.router, prefix=API_PREFIX)
    app.include_router(files.router, prefix=API_PREFIX)
    app.include_router(project_files.router, prefix=API_PREFIX)
    app.include_router(xray.router, prefix=API_PREFIX)
    app.include_router(data_quality.router, prefix=API_PREFIX)
    app.include_router(rules.router, prefix=API_PREFIX)
    app.include_router(reviews.router, prefix=API_PREFIX)
    app.include_router(scheduling.router, prefix=API_PREFIX)
    app.include_router(results.router, prefix=API_PREFIX)
    app.include_router(graph_api.router, prefix=API_PREFIX)
    app.include_router(statistics.router, prefix=API_PREFIX)
    app.include_router(simulation.router, prefix=API_PREFIX)
    app.include_router(optimization.router, prefix=API_PREFIX)
    app.include_router(risk_register_api.router, prefix=API_PREFIX)
    app.include_router(cases_api.router, prefix=API_PREFIX)
    app.include_router(reports_api.router, prefix=API_PREFIX)
    app.include_router(comparison.router, prefix=API_PREFIX)
    app.include_router(model_studio.router, prefix=API_PREFIX)
    app.include_router(exports_api.router, prefix=API_PREFIX)
    app.include_router(settings_api.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)

    app.add_middleware(LocalAuthMiddleware, token=settings.token, allowed_hosts=settings.allowed_hosts)
    return app
