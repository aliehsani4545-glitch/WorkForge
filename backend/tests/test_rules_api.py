"""Rule Engine API: templates, rule CRUD + validation, rule run jobs, detached files, audit, registry."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .test_xray_api import P, _activity, _attach_path, _poll, _project


# ---------------------------------------------------------------- helpers
def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _staff_csv(path: Path) -> Path:
    path.write_text("Employee ID,Name,Dept,Hours\n"
                    "E1,Ann,Sales,8\n"
                    "E2,Bob,Ops,26\n"
                    "E3,Cid,Sales,12\n"
                    "E4,Dee,HR,30\n"
                    "E5,Eve,Ops,9\n", encoding="utf-8")
    return path


def _depts_csv(path: Path) -> Path:
    path.write_text("Name,Floor\nSales,1\nOps,2\n", encoding="utf-8")
    return path


def _col(name: str) -> dict:
    return {"type": "column", "name": name}


def _lit(value) -> dict:
    return {"type": "literal", "value": value}


def _hours_rule(file_id: str, **extra) -> dict:
    return {"name": "Hours between 0 and 24", "binding": {"file_id": file_id, "table_id": "data"},
            "body": {"kind": "row", "condition": {"type": "compare", "op": "between", "left": _col("Hours"),
                                                  "right": _lit(0), "upper": _lit(24)}}, **extra}


def _soft_rule(file_id: str) -> dict:
    return {"name": "Prefer at most 10 hours", "binding": {"file_id": file_id, "table_id": "data"},
            "constraint": "soft", "weight": 0.5, "priority": 200,
            "body": {"kind": "row", "condition": {"type": "compare", "op": "le", "left": _col("Hours"),
                                                  "right": _lit(10)}}}


def _ref_rule(file_id: str, ref_file_id: str) -> dict:
    return {"name": "Department exists", "binding": {"file_id": file_id, "table_id": "data"},
            "priority": 50,
            "body": {"kind": "reference", "columns": ["Dept"],
                     "reference": {"file_id": ref_file_id, "table_id": "data"}, "reference_columns": ["Name"]}}


def _create(client, project_id: str, body: dict) -> dict:
    r = client.post(f"{P}/{project_id}/rules", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _run(client, project_id: str, body: dict | None = None) -> dict:
    r = client.post(f"{P}/{project_id}/rules/runs", json=body)
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == "rules.run"
    return _poll(client, r.json()["id"])


# ---------------------------------------------------------------- templates
def test_templates_endpoint(client):
    r = client.get("/api/v1/rules/templates")
    assert r.status_code == 200
    templates = r.json()
    ids = {t["template_id"] for t in templates}
    assert {"not_null", "numeric_range", "unique_key", "reference_integrity"} <= ids
    assert all(t["example"]["body"]["kind"] in ("row", "aggregate", "unique", "reference") for t in templates)


# ---------------------------------------------------------------- CRUD
def test_rule_crud_validation_and_versions(client, tmp_path):
    project = _project(client, "Rules")
    pid = project["id"]
    path = _staff_csv(tmp_path / "staff.csv")
    before = _sha(path)
    f = _attach_path(client, pid, path)

    rule = _create(client, pid, _hours_rule(f["id"]))
    assert rule["id"].startswith("rul_") and len(rule["id"]) == 20
    assert rule["version"] == 1 and rule["project_id"] == pid
    assert rule["explanation"] and "Hours" in rule["explanation"]
    assert rule["constraint"] == "hard" and rule["enabled"] is True

    # unknown column -> rule_invalid with messages
    bad = _hours_rule(f["id"])
    bad["body"]["condition"]["left"] = _col("Nope")
    r = client.post(f"{P}/{pid}/rules", json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "rule_invalid"
    assert r.json()["error"]["details"]["errors"]
    # structurally invalid JSON (Pydantic)
    r = client.post(f"{P}/{pid}/rules", json={**_hours_rule(f["id"]), "body": {"kind": "eval", "code": "1"}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed"
    # unknown table / file not in project
    r = client.post(f"{P}/{pid}/rules", json={**_hours_rule(f["id"]),
                                              "binding": {"file_id": f["id"], "table_id": "sheet:X"}})
    assert r.status_code == 404 and r.json()["error"]["code"] == "table_not_found"
    r = client.post(f"{P}/{pid}/rules", json=_hours_rule("pfl_0000000000000000"))
    assert r.status_code == 404

    second = _create(client, pid, {**_hours_rule(f["id"]), "name": "A first", "priority": 100})
    soft = _create(client, pid, _soft_rule(f["id"]))
    listed = client.get(f"{P}/{pid}/rules").json()
    assert [x["id"] for x in listed] == [second["id"], rule["id"], soft["id"]]  # priority, then name

    # PATCH: metadata
    r = client.patch(f"{P}/{pid}/rules/{rule['id']}", json={"name": "Hours sane", "severity": "high"})
    assert r.status_code == 200, r.text
    upd = r.json()
    assert upd["version"] == 2 and upd["name"] == "Hours sane" and upd["severity"] == "high"
    assert upd["created_at"] == rule["created_at"] and upd["body"] == rule["body"]
    # PATCH: body re-validated
    new_body = {"kind": "unique", "columns": ["Employee ID"]}
    upd = client.patch(f"{P}/{pid}/rules/{rule['id']}", json={"body": new_body}).json()
    assert upd["version"] == 3 and upd["body"]["kind"] == "unique" and upd["explanation"] != rule["explanation"]
    r = client.patch(f"{P}/{pid}/rules/{rule['id']}", json={"body": {"kind": "unique", "columns": ["Nope"]}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "rule_invalid"
    assert client.get(f"{P}/{pid}/rules/{rule['id']}").json()["version"] == 3
    # explicit nulls are ignored, not a 500
    r = client.patch(f"{P}/{pid}/rules/{rule['id']}", json={"name": None, "enabled": False})
    assert r.status_code == 200 and r.json()["version"] == 4 and r.json()["enabled"] is False

    # DELETE
    r = client.delete(f"{P}/{pid}/rules/{second['id']}")
    assert r.status_code == 200 and r.json() == {"status": "deleted"}
    r = client.get(f"{P}/{pid}/rules/{second['id']}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "rule_not_found"
    assert client.delete(f"{P}/{pid}/rules/{second['id']}").status_code == 404
    assert client.patch(f"{P}/{pid}/rules/rul_0000000000000000", json={"name": "x"}).status_code == 404

    actions = [e["action"] for e in _activity(client, pid)]
    assert actions.count("rule.created") == 3 and actions.count("rule.updated") == 3
    assert actions.count("rule.deleted") == 1
    assert _sha(path) == before


def test_reference_rule_requires_project_file(client, tmp_path):
    project = _project(client)
    other = _project(client, "Other")
    staff = _attach_path(client, project["id"], _staff_csv(tmp_path / "staff.csv"))
    foreign = _attach_path(client, other["id"], _depts_csv(tmp_path / "depts.csv"))
    r = client.post(f"{P}/{project['id']}/rules", json=_ref_rule(staff["id"], foreign["id"]))
    assert r.status_code == 404
    depts = _attach_path(client, project["id"], _depts_csv(tmp_path / "depts2.csv"))
    bad = _ref_rule(staff["id"], depts["id"])
    bad["body"]["reference_columns"] = ["Missing"]
    r = client.post(f"{P}/{project['id']}/rules", json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "rule_invalid"


# ---------------------------------------------------------------- runs
def test_rule_run_end_to_end(client, tmp_path):
    project = _project(client)
    pid = project["id"]
    staff_path, depts_path = _staff_csv(tmp_path / "staff.csv"), _depts_csv(tmp_path / "depts.csv")
    shas = {"staff": _sha(staff_path), "depts": _sha(depts_path)}
    staff = _attach_path(client, pid, staff_path)
    depts = _attach_path(client, pid, depts_path)
    hard = _create(client, pid, _hours_rule(staff["id"]))
    soft = _create(client, pid, _soft_rule(staff["id"]))
    ref = _create(client, pid, _ref_rule(staff["id"], depts["id"]))
    uniq = _create(client, pid, {"name": "Unique ID", "binding": {"file_id": staff["id"], "table_id": "data"},
                                 "body": {"kind": "unique", "columns": ["Employee ID"]}})
    disabled = _create(client, pid, {**_hours_rule(staff["id"]), "name": "Disabled", "enabled": False})

    job = _run(client, pid)  # empty body = all enabled rules
    assert job["status"] == "succeeded", job
    run_id = job["result"]["run_id"]
    assert job["result"] == {"run_id": run_id} and run_id.startswith("run_") and len(run_id) == 20

    run = client.get(f"{P}/{pid}/rules/runs/{run_id}").json()
    by_id = {r["rule_id"]: r for r in run["results"]}
    assert set(by_id) == {hard["id"], soft["id"], ref["id"], uniq["id"]}  # disabled excluded
    assert [r["rule_id"] for r in run["results"]][0] == ref["id"]  # priority 50 first
    assert by_id[hard["id"]]["status"] == "violated" and by_id[hard["id"]]["violation_count"] == 2
    assert sorted(v["row_index"] for v in by_id[hard["id"]]["violations"]) == [1, 3]
    assert by_id[soft["id"]]["violation_count"] == 3 and by_id[soft["id"]]["penalty"] == 1.5
    assert by_id[ref["id"]]["violation_count"] == 1
    assert by_id[uniq["id"]]["status"] == "passed"
    assert by_id[hard["id"]]["rule_version"] == 1
    assert run["hard_violations"] == 3 and run["soft_penalty"] == 1.5
    assert (run["rules_passed"], run["rules_violated"], run["rules_errored"]) == (1, 3, 0)
    assert run["data_fingerprints"] == {staff["id"]: shas["staff"], depts["id"]: shas["depts"]}

    # explicit selection including a disabled rule -> skipped, counted nowhere
    job2 = _run(client, pid, {"rule_ids": [disabled["id"], uniq["id"]]})
    run2 = client.get(f"{P}/{pid}/rules/runs/{job2['result']['run_id']}").json()
    assert {r["rule_id"]: r["status"] for r in run2["results"]} == {disabled["id"]: "skipped",
                                                                  uniq["id"]: "passed"}
    assert (run2["rules_passed"], run2["rules_violated"], run2["rules_errored"]) == (1, 0, 0)
    assert run2["data_fingerprints"] == {staff["id"]: shas["staff"]}

    summaries = client.get(f"{P}/{pid}/rules/runs").json()
    assert [s["run_id"] for s in summaries] == [job2["result"]["run_id"], run_id]
    assert summaries[1] == {"run_id": run_id, "created_at": summaries[1]["created_at"], "hard_violations": 3,
                            "soft_penalty": 1.5, "rules_passed": 1, "rules_violated": 3, "rules_errored": 0}

    events = [e for e in _activity(client, pid) if e["action"] == "rules.run"]
    assert len(events) == 2 and events[1]["target"] == run_id
    assert events[1]["details"]["hard_violations"] == 3 and events[1]["details"]["rules_violated"] == 3

    # past runs keep their results after the rule is deleted
    assert client.delete(f"{P}/{pid}/rules/{hard['id']}").status_code == 200
    assert len(client.get(f"{P}/{pid}/rules/runs/{run_id}").json()["results"]) == 4
    assert r_404(client, f"{P}/{pid}/rules/runs/run_0000000000000000") == "run_not_found"
    assert (_sha(staff_path), _sha(depts_path)) == (shas["staff"], shas["depts"])


def r_404(client, url: str) -> str:
    r = client.get(url)
    assert r.status_code == 404
    return r.json()["error"]["code"]


def test_unknown_rule_is_rejected(client, tmp_path):
    project = _project(client)
    f = _attach_path(client, project["id"], _staff_csv(tmp_path / "staff.csv"))
    rule = _create(client, project["id"], _hours_rule(f["id"]))
    jobs_before = client.get("/api/v1/jobs").json()
    r = client.post(f"{P}/{project['id']}/rules/runs", json={"rule_ids": [rule["id"], "rul_ffffffffffffffff"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_rule"
    assert r.json()["error"]["details"] == {"unknown": ["rul_ffffffffffffffff"]}
    assert client.get("/api/v1/jobs").json() == jobs_before


def test_detached_file_rule_errors_at_run_time(client, tmp_path):
    project = _project(client)
    pid = project["id"]
    keep_path = _staff_csv(tmp_path / "keep.csv")
    gone_path = _staff_csv(tmp_path / "gone.csv")
    keep = _attach_path(client, pid, keep_path)
    gone = _attach_path(client, pid, gone_path)
    ok_rule = _create(client, pid, {"name": "Unique", "binding": {"file_id": keep["id"], "table_id": "data"},
                                    "body": {"kind": "unique", "columns": ["Employee ID"]}})
    orphan = _create(client, pid, _hours_rule(gone["id"]))
    ref_orphan = _create(client, pid, {**_ref_rule(keep["id"], gone["id"]), "name": "Ref to gone"})

    assert client.delete(f"{P}/{pid}/files/{gone['id']}").status_code == 200
    assert {r["id"] for r in client.get(f"{P}/{pid}/rules").json()} == {ok_rule["id"], orphan["id"],
                                                                         ref_orphan["id"]}
    # metadata-only PATCH works on an orphaned rule; structural PATCH needs the file
    r = client.patch(f"{P}/{pid}/rules/{orphan['id']}", json={"priority": 5})
    assert r.status_code == 200 and r.json()["version"] == 2
    r = client.patch(f"{P}/{pid}/rules/{orphan['id']}", json={"body": {"kind": "unique", "columns": ["Name"]}})
    assert r.status_code == 404

    job = _run(client, pid)
    assert job["status"] == "succeeded", job
    run = client.get(f"{P}/{pid}/rules/runs/{job['result']['run_id']}").json()
    by_id = {r["rule_id"]: r for r in run["results"]}
    assert by_id[orphan["id"]]["status"] == "error"
    assert by_id[orphan["id"]]["error"]["code"] == "table_not_available"
    assert by_id[ref_orphan["id"]]["status"] == "error"
    assert by_id[ref_orphan["id"]]["error"]["code"] == "table_not_available"
    assert by_id[ok_rule["id"]]["status"] == "passed"
    assert run["rules_errored"] == 2 and run["data_fingerprints"] == {keep["id"]: _sha(keep_path)}
    event = next(e for e in _activity(client, pid) if e["action"] == "rules.run")
    assert {u["file_id"] for u in event["details"]["tables_unavailable"]} == {gone["id"]}
    assert gone_path.exists()


def test_rule_routes_404(client):
    assert client.get(f"{P}/prj_doesnotexist/rules").status_code == 404
    assert client.get(f"{P}/prj_doesnotexist/rules/runs").status_code == 404
    assert client.post(f"{P}/prj_doesnotexist/rules/runs").status_code == 404


# ---------------------------------------------------------------- registry
def test_registry_marks_rule_engine_available(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    re_ = engines["rule_engine"]
    assert re_["status"] == "available"
    assert {"row_rules", "reference_rules", "soft_constraints", "rule_runs", "data_fingerprints"} <= set(
        re_["capabilities"])
