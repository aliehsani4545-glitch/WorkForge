"""Jobs API and the diagnostic self-test job, end to end over HTTP."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.app_factory import create_app

J = "/api/v1/jobs"
TERMINAL = {"succeeded", "failed", "cancelled"}


def poll(client, job_id: str, until=lambda j: j["status"] in TERMINAL, timeout: float = 10.0) -> list[dict]:
    snapshots: list[dict] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"{J}/{job_id}")
        assert r.status_code == 200
        snapshots.append(r.json())
        if until(snapshots[-1]):
            return snapshots
        time.sleep(0.01)
    raise AssertionError(f"timeout; last={snapshots[-1] if snapshots else None}")


def test_selftest_runs_to_completion(client):
    r = client.post(f"{J}/selftest", json={"steps": 5, "step_seconds": 0.02})
    assert r.status_code == 202
    job = r.json()
    assert job["kind"] == "system.selftest" and job["project_id"] is None
    snaps = poll(client, job["id"])
    final = snaps[-1]
    assert final["status"] == "succeeded"
    assert final["result"] == {"steps_completed": 5}
    assert final["progress"] == 1.0 and final["error"] is None
    progress = [s["progress"] for s in snaps if s["progress"] is not None]
    assert progress == sorted(progress)
    assert job["id"] in [j["id"] for j in client.get(J).json()]


def test_selftest_cancel_via_api(client):
    job = client.post(f"{J}/selftest", json={"steps": 100, "step_seconds": 2}).json()
    poll(client, job["id"], until=lambda j: j["status"] == "running")
    r = client.post(f"{J}/{job['id']}/cancel")
    assert r.status_code == 200 and r.json()["cancel_requested"] is True
    final = poll(client, job["id"], timeout=5)[-1]
    assert final["status"] == "cancelled"
    assert final["result"] is None and final["progress"] < 1.0


@pytest.mark.parametrize("body", [
    {"steps": 0, "step_seconds": 0}, {"steps": 101, "step_seconds": 0},
    {"steps": 1, "step_seconds": -0.1}, {"steps": 1, "step_seconds": 2.5}, {"steps": 1},
    {"steps": 1, "step_seconds": 0, "extra": True},
])
def test_selftest_validation(client, body):
    r = client.post(f"{J}/selftest", json=body)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_failed"


def test_unknown_job_404(client):
    assert client.get(f"{J}/job_{'0' * 32}").status_code == 404
    assert client.post(f"{J}/job_{'0' * 32}/cancel").status_code == 404


def test_list_limit_and_filter(client):
    ids = [client.post(f"{J}/selftest", json={"steps": 1, "step_seconds": 0}).json()["id"]
           for _ in range(3)]
    listed = client.get(J, params={"limit": 2}).json()
    assert [j["id"] for j in listed] == [ids[2], ids[1]]
    assert client.get(J, params={"project_id": "prj_0123456789abcdef"}).json() == []
    assert client.get(J, params={"limit": 0}).status_code == 422


def test_lifespan_exit_cancels_running_jobs(settings, token):
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1",
                    headers={"Authorization": f"Bearer {token}"}) as c:
        job = c.post(f"{J}/selftest", json={"steps": 100, "step_seconds": 2}).json()
        poll(c, job["id"], until=lambda j: j["status"] == "running")
        t0 = time.monotonic()
    assert time.monotonic() - t0 < 4
    assert app.state.services.jobs.get(job["id"]).status == "cancelled"
