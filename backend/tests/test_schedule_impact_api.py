"""Change-impact API: job, stored record, workbook part availability, run matching, cascade with the model."""

from __future__ import annotations

import openpyxl

from tests.engines.schedule_impact.test_schedule_impact import dependent_book
from tests.test_schedule_export_api import _imported_model, _insert_run
from tests.test_xray_api import P, _poll, _project, _sha

ADD = {"kind": "add_employee", "employee": {"id": "new1", "name": "New person", "qualifications": []}}


def _impact(client, pid, model_id, body):
    r = client.post(f"{P}/{pid}/scheduling/models/{model_id}/impact", json=body)
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    return client.get(f"{P}/{pid}/scheduling/impacts/{job['result']['impact_id']}").json()


def test_impact_of_an_imported_model(client, services, tmp_path):
    path = dependent_book(tmp_path / "plan.xlsx")
    before = _sha(path)
    pid = _project(client, "Impact")["id"]
    model = _imported_model(client, pid, path)
    run_id = _insert_run(services, pid, model)
    rec = _impact(client, pid, model["id"], {"changes": [ADD], "run_id": run_id})
    rep = rec["report"]
    assert rec["model_id"] == model["id"] and rec["impact_id"].startswith("SCI-")
    assert rep["workbook"]["status"] == "analysed"
    kinds = {(d["kind"], d["sheet"]) for d in rep["workbook"]["dependents"]}
    assert ("per_person_family", "Copy") in kinds and ("range_ends_at_last_person", "Totals") in kinds
    assert "solved_run" in rep["fairness"]["basis"] and rep["fairness"]["run_note"] is None
    assert {"RSK-IMP-WB-RANGE", "RSK-IMP-WB-FAMILY"} <= {r["id"] for r in rep["risks"]}
    assert _sha(path) == before
    listed = client.get(f"{P}/{pid}/scheduling/impacts", params={"model_id": model["id"]}).json()
    assert [x["impact_id"] for x in listed] == [rec["impact_id"]]
    with services.project_dbs.connect(pid) as conn:
        actions = [r["action"] for r in conn.execute("SELECT action FROM audit_events").fetchall()]
    assert "schedule.impact_analysed" in actions

    # an edited model no longer matches the run: its loads are not used, and that is said
    body = {k: model[k] for k in ("name", "problem")}
    body["problem"]["demand"] = body["problem"]["demand"][:-1] or body["problem"]["demand"]
    body["problem"]["name"] = "Edited"
    assert client.put(f"{P}/{pid}/scheduling/models/{model['id']}", json=body).status_code == 200
    rep2 = _impact(client, pid, model["id"], {"changes": [ADD], "run_id": run_id, "include_workbook": False})["report"]
    assert rep2["fairness"]["run_note"] and "solved_run" not in rep2["fairness"]["basis"]
    assert rep2["workbook"]["status"] == "skipped"

    # the workbook changed since the import: the formula part is not available (never guessed)
    wb = openpyxl.load_workbook(path)
    wb["Totals"]["B1"] = "edited"
    wb.save(path)
    rep3 = _impact(client, pid, model["id"], {"changes": [ADD]})["report"]
    assert rep3["workbook"]["status"] == "not_available" and "changed since" in rep3["workbook"]["reason"]

    # records go with their model
    assert client.delete(f"{P}/{pid}/scheduling/models/{model['id']}").status_code == 200
    assert client.get(f"{P}/{pid}/scheduling/impacts", params={"model_id": model["id"]}).json() == []


def test_impact_of_a_model_without_a_workbook(client):
    pid = _project(client, "Impact2")["id"]
    problem = client.get("/api/v1/scheduling/example").json()
    model = client.post(f"{P}/{pid}/scheduling/models", json={"name": "Example", "problem": problem}).json()
    rec = _impact(client, pid, model["id"], {"changes": [ADD]})
    assert rec["report"]["workbook"]["status"] == "not_available"
    assert "not imported" in rec["report"]["workbook"]["reason"]
    assert rec["report"]["capacity"]["capacity_after"] >= rec["report"]["capacity"]["capacity_before"]


def test_impact_refusals(client):
    pid = _project(client, "Impact3")["id"]
    assert client.post(f"{P}/{pid}/scheduling/models/sch_missing/impact", json={"changes": [ADD]}).status_code == 404
    problem = client.get("/api/v1/scheduling/example").json()
    model = client.post(f"{P}/{pid}/scheduling/models", json={"name": "Example", "problem": problem}).json()
    assert client.post(f"{P}/{pid}/scheduling/models/{model['id']}/impact", json={"changes": []}).status_code == 422
    assert client.get(f"{P}/{pid}/scheduling/impacts/SCI-bad").status_code == 404


def test_scheduling_reaches_the_review_center(client, services, tmp_path):
    import json

    from tests.engines.schedule_impact.test_schedule_impact import PEOPLE
    path = dependent_book(tmp_path / "plan.xlsx")
    pid = _project(client, "Review")["id"]
    model = _imported_model(client, pid, path)
    run_id = _insert_run(services, pid, model)  # drops one assignment: a coverage shortfall in run findings
    third = next(e["id"] for e in model["problem"]["employees"] if e["id"] == "e003")
    rec = _impact(client, pid, model["id"], {"changes": [ADD, {"kind": "remove_employee", "employee_id": third}]})

    internal = client.get(f"{P}/{pid}/reviews/internal-findings").json()
    sched = [f for f in internal if f["engine"] == "scheduling"]
    assert any(f["finding_id"].startswith("WF-IMPACT-") for f in sched)
    assert any(rec["impact_id"] in f["location"]["description"] for f in sched)

    body = {"mode": "metadata_only", "format": "json", "schedule_model_ids": [model["id"]],
            "user_confirmed_contents": True}
    prev = client.post(f"{P}/{pid}/reviews/exports/preview", json=body).json()
    assert any("Scheduling model" in line and run_id in line for line in prev["included"])
    assert any(x.startswith("Employee names of scheduling models") for x in prev["excluded"])
    r = client.post(f"{P}/{pid}/reviews/exports", json=body)
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    data = client.get(f"{P}/{pid}/reviews/exports/{job['result']['review_id']}/content").content
    pkg = json.loads(data)
    assert pkg["scheduling"]["models"][0]["run"]["run_id"] == run_id
    assert pkg["scheduling"]["models"][0]["impact"]["impact_id"] == rec["impact_id"]
    text = data.decode("utf-8")
    assert not [name for name in PEOPLE if name in text]

    assert client.post(f"{P}/{pid}/reviews/exports/preview",
                       json={**body, "schedule_model_ids": ["sch_missing"]}).status_code == 404


def test_file_links_show_models_and_changes(client, tmp_path):
    path = dependent_book(tmp_path / "plan.xlsx")
    pid = _project(client, "Links")["id"]
    model = _imported_model(client, pid, path)
    fid = model["source"]["file_id"]

    def links():
        r = client.get(f"{P}/{pid}/files/{fid}/scheduling-links")
        assert r.status_code == 200, r.text
        return r.json()

    def inspect():
        job = client.post(f"{P}/{pid}/files/{fid}/inspect", json={}).json()
        assert _poll(client, job["id"])["status"] == "succeeded"

    first = links()
    assert [x["model_id"] for x in first] == [model["id"]] and first[0]["sheet"] == "Plan"
    inspect()
    assert links()[0]["status"] == "unchanged"
    wb = openpyxl.load_workbook(path)
    wb["Totals"]["B1"] = "edited"
    wb.save(path)
    inspect()
    assert links()[0]["status"] == "changed"
    assert client.get(f"{P}/{pid}/files/pfl_0000000000000000/scheduling-links").status_code == 404


def test_exported_schedule_feeds_file_data_and_rule_engines(client, services, tmp_path):
    """Save the standalone export as a user would, attach it, and analyse its Assignments table."""
    from tests.engines.schedule_import.test_schedule_import import days_rows_book
    from tests.test_schedule_export_api import _export
    from tests.test_xray_api import _attach_path
    pid = _project(client, "Feed")["id"]
    model = _imported_model(client, pid, days_rows_book(tmp_path / "schema.xlsx"))
    run_id = _insert_run(services, pid, model)
    rec = _export(client, pid, {"run_id": run_id, "mode": "new_workbook"})
    saved = tmp_path / "saved-export.xlsx"
    saved.write_bytes(client.get(f"{P}/{pid}/scheduling/exports/{rec['export_id']}/content").content)
    f = _attach_path(client, pid, saved)
    job = client.post(f"{P}/{pid}/files/{f['id']}/inspect", json={}).json()
    assert _poll(client, job["id"])["status"] == "succeeded"
    ins = client.get(f"{P}/{pid}/files/{f['id']}/inspection").json()["inspection"]
    table = next(t for t in ins["tables"] if t["sheet"] == "Assignments")
    shifts = len(model["problem"]["baseline"]) - 1  # the inserted run drops one baseline assignment
    assert table["row_count"] == shifts

    q = client.post(f"{P}/{pid}/files/{f['id']}/quality", json={"table_id": table["table_id"]}).json()
    assert _poll(client, q["id"])["status"] == "succeeded"
    quality = client.get(f"{P}/{pid}/files/{f['id']}/quality", params={"table_id": table["table_id"]}).json()
    assert quality["report"]["row_count"] == shifts

    rule = {"name": "Shift at most 8 hours", "binding": {"file_id": f["id"], "table_id": table["table_id"]},
            "body": {"kind": "row", "condition": {"type": "compare", "op": "le",
                                                  "left": {"type": "column", "name": "Hours"},
                                                  "right": {"type": "literal", "value": 8}}}}
    assert client.post(f"{P}/{pid}/rules", json=rule).status_code == 201
    run = client.post(f"{P}/{pid}/rules/runs", json={}).json()
    done = _poll(client, run["id"])
    assert done["status"] == "succeeded", done
    result = client.get(f"{P}/{pid}/rules/runs/{done['result']['run_id']}").json()["results"][0]
    assert result["status"] == "violated" and result["violation_count"] == shifts  # every shift is 8.5 h
