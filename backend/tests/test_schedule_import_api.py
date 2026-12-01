"""Schedule import API: proposal job, confirmed apply creates a model, refusals, audit, cascade."""

from __future__ import annotations

from app.storage.db import connect
from tests.engines.schedule_import.test_schedule_import import PEOPLE, days_rows_book
from tests.test_xray_api import P, _attach_path, _poll, _project, _sha

KIND = {"07-15:30": ("shift", "early"), "13:30-22": ("shift", "late"), "Semester": ("absence", None),
        "Ledig": ("off", None)}


def _body(rec, **over):
    c = rec["proposal"]["candidates"][0]
    body = {
        "sha256": rec["proposal"]["sha256"], "candidate_id": c["candidate_id"], "model_name": "Imported",
        "empty_means": "off", "empty_confirmed": True,
        "people": [{"index": p["index"], "include": True} for p in c["people"]],
        "values": [{"value": v["value"], "kind": KIND[v["value"]][0], "shift_id": KIND[v["value"]][1],
                    "confirmed": True} for v in c["values"]],
        "shifts": [{"id": "early", "name": "Early", "start": "07:00", "end": "15:30"},
                   {"id": "late", "name": "Late", "start": "13:30", "end": "22:00"}],
        "shift_times_confirmed": True,
    }
    body.update(over)
    return body


def test_propose_then_apply_creates_a_model_and_keeps_the_file(client, services, tmp_path):
    path = days_rows_book(tmp_path / "schema.xlsx")
    before = _sha(path)
    project = _project(client, "Import")
    pid = project["id"]
    f = _attach_path(client, pid, path)
    assert client.get(f"{P}/{pid}/files/{f['id']}/schedule-import").status_code == 404
    r = client.post(f"{P}/{pid}/files/{f['id']}/schedule-import")
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == "scheduling.import"
    assert _poll(client, r.json()["id"])["status"] == "succeeded"
    rec = client.get(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    assert rec["import_id"].startswith("sim_") and rec["proposal"]["sha256"] == before
    c = rec["proposal"]["candidates"][0]
    assert c["layout"] == "days_rows" and [p["label"] for p in c["people"]] == PEOPLE

    # an unconfirmed assumption is refused and nothing is created
    bad = client.post(f"{P}/{pid}/schedule-imports/{rec['import_id']}/apply",
                      json=_body(rec, empty_confirmed=False))
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "schedule_import_incomplete"
    assert client.get(f"{P}/{pid}/scheduling/models").json() == []

    ok = client.post(f"{P}/{pid}/schedule-imports/{rec['import_id']}/apply", json=_body(rec))
    assert ok.status_code == 201, ok.text
    res = ok.json()
    assert res["report"]["employees"] == 4 and res["report"]["original_unchanged"] is True
    model = client.get(f"{P}/{pid}/scheduling/models/{res['model_id']}").json()
    assert [e["name"] for e in model["problem"]["employees"]] == PEOPLE
    assert model["source"]["sheet"] == "Dagschema" and len(model["source"]["decisions"]) == 4
    # a client update can neither remove nor forge the provenance
    url = f"{P}/{pid}/scheduling/models/{res['model_id']}"
    forged = client.put(url, json={"name": "Renamed", "problem": model["problem"], "scenarios": [], "source": None})
    assert forged.status_code == 422
    upd = client.put(url, json={"name": "Renamed", "problem": model["problem"], "scenarios": []})
    assert upd.status_code == 200, upd.text
    assert upd.json()["source"]["sha256"] == before
    assert len(model["problem"]["baseline"]) == res["report"]["assignments"]
    rec2 = client.get(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    assert rec2["applied"][0]["model_id"] == res["model_id"]
    assert rec2["applied"][0]["provenance"]["sha256"] == before
    assert _sha(path) == before

    with connect(services.layout.project_db(pid)) as conn:
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_events").fetchall()]
    assert "schedule_import.proposed" in actions and "schedule_import.applied" in actions

    # detaching the file removes the import record but keeps the created model
    assert client.delete(f"{P}/{pid}/files/{f['id']}").status_code in (200, 204)
    with connect(services.layout.project_db(pid)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM schedule_imports").fetchone()[0] == 0
    kept = client.get(f"{P}/{pid}/scheduling/models/{res['model_id']}")
    assert kept.status_code == 200 and kept.json()["source"]["sha256"] == before  # provenance survives


def test_apply_refuses_a_stale_hash_and_unknown_candidate(client, tmp_path):
    path = days_rows_book(tmp_path / "schema.xlsx")
    project = _project(client, "Import stale")
    pid = project["id"]
    f = _attach_path(client, pid, path)
    job = client.post(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    assert _poll(client, job["id"])["status"] == "succeeded"
    rec = client.get(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    url = f"{P}/{pid}/schedule-imports/{rec['import_id']}/apply"
    r = client.post(url, json=_body(rec, sha256="0" * 64))
    assert r.status_code == 422 and r.json()["error"]["code"] == "file_changed"
    r = client.post(url, json=_body(rec, candidate_id="c99"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "candidate_missing"
