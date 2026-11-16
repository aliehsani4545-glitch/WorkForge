"""FastAPI application factory."""

from __future__ import annotations

from typing import Callable

from fastapi import FastAPI

from app import API_PREFIX
from app.api import system
from app.core.config import Settings
from app.core.errors import install_error_handlers
from app.core.security import LocalAuthMiddleware
from app.models.common import ErrorEnvelope


def create_app(settings: Settings, *, request_shutdown: Callable[[], None] | None = None) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    app = FastAPI(
        title="Ultimate WorkForge API",
        version=settings.version,
        docs_url=None,
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        responses={"default": {"model": ErrorEnvelope, "description": "Error envelope"}},
    )
    app.state.settings = settings
    app.state.request_shutdown = request_shutdown or (lambda: None)

    install_error_handlers(app)
    app.include_router(system.router, prefix=API_PREFIX)

    app.add_middleware(LocalAuthMiddleware, token=settings.token, allowed_hosts=settings.allowed_hosts)
    return app
