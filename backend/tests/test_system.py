from __future__ import annotations

import os

from app.engines.registry import list_engines


def test_health(client):
    r = client.get("/api/v1/system/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["pid"] == os.getpid()


def test_info_reports_data_dir(client, settings):
    r = client.get("/api/v1/system/info")
    assert r.status_code == 200
    assert r.json()["data_dir"] == str(settings.data_dir)


def test_engine_registry_complete_and_unique(client):
    r = client.get("/api/v1/engines")
    assert r.status_code == 200
    ids = [e["id"] for e in r.json()]
    assert len(ids) == 14 and len(set(ids)) == 14
    numbers = sorted(e["number"] for e in r.json())
    assert numbers == list(range(1, 15))


def test_planned_engines_claim_no_capabilities():
    for e in list_engines():
        if e.status == "planned":
            assert e.capabilities == [], f"{e.id} is planned but lists capabilities"


def test_unknown_route_uses_error_envelope(client):
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_shutdown_invokes_callback(settings, token):
    from fastapi.testclient import TestClient

    from app.app_factory import create_app

    called = []
    app = create_app(settings, request_shutdown=lambda: called.append(True))
    with TestClient(app, base_url="http://127.0.0.1",
                    headers={"Authorization": f"Bearer {token}"}) as c:
        r = c.post("/api/v1/system/shutdown")
    assert r.status_code == 202
    assert called == [True]
