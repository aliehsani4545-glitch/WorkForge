from __future__ import annotations

import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.app_factory import create_app
from app.core.config import Settings

TEST_HOST = "http://127.0.0.1"


@pytest.fixture()
def token() -> str:
    return secrets.token_urlsafe(32)


@pytest.fixture()
def settings(tmp_path: Path, token: str) -> Settings:
    return Settings(data_dir=tmp_path / "data", token=token)


@pytest.fixture()
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture()
def raw_client(app) -> Iterator[TestClient]:
    """Client without credentials (for security tests)."""
    with TestClient(app, base_url=TEST_HOST) as c:
        yield c


@pytest.fixture()
def client(app, token: str) -> Iterator[TestClient]:
    """Authenticated client."""
    with TestClient(app, base_url=TEST_HOST, headers={"Authorization": f"Bearer {token}"}) as c:
        yield c


@pytest.fixture()
def services(app):
    """The app's service container (storage, grants, settings, audit, jobs)."""
    return app.state.services
