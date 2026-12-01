"""End-to-end Claude exchange, entirely offline (milestone P5).

Case -> import source data -> analyse -> export a review package -> import a reviewer response -> validate
its evidence references -> verify its recommendations -> run a proposed scenario -> verification response.

The reviewer response below is HAND-WRITTEN and representative of what an external reviewer (Claude, used
manually through its own interface) returns for this package: it was not produced by an AI model, and no
AI service is contacted. Its ids are taken from the exported package, as a reviewer would copy them.

Set ``WF_EXCHANGE_REPORT=<path>`` to write the measured results as JSON (used for docs/CLAUDE_EXCHANGE_E2E.md).
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import socket
import zipfile
from pathlib import Path

import pytest

from app.engines.review_protocol import schemas
from tests.test_review_import_api import do_import, write_json
from tests.test_xray_api import P, _attach_path, _poll, _project, _sha

REPO = Path(__file__).resolve().parents[2]
SOLVER = {"time_limit_seconds": 3, "random_seed": 0, "workers": 1}
SHIFTS = [{"id": "D", "name": "Dag", "start": "07:00", "end": "15:30"},
          {"id": "K", "name": "Kväll", "start": "13:30", "end": "22:00", "tags": ["evening"]},
          {"id": "N", "name": "Natt", "start": "21:30", "end": "07:30", "workload_weight": 1.4, "tags": ["night"]}]


def _ward():
    spec = importlib.util.spec_from_file_location("ward_roster", REPO / "sample_data" / "ward_roster.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


WARD = _ward()
KIND = {WARD.DAY: ("shift", "D"), WARD.EVENING: ("shift", "K"), WARD.NIGHT: ("shift", "N"),
        WARD.LEAVE: ("absence", None), WARD.OFF: ("off", None)}


@pytest.fixture
def no_network(monkeypatch):
    """Any outbound connection attempt fails the test (the whole exchange must work offline)."""
    attempts: list[object] = []

    def refuse(self, address, *a, **k):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            attempts.append(address)
            raise OSError("outbound network disabled in this test")
        return real(self, address, *a, **k)

    real = socket.socket.connect
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return attempts


def _job(client, r, timeout: float = 300.0) -> dict:
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"], timeout=timeout)
    assert job["status"] == "succeeded", job
    return job


def _import_model(client, pid, path, exclude: frozenset[int] = frozenset()) -> tuple[dict, dict]:
    f = _attach_path(client, pid, path)
    _job(client, client.post(f"{P}/{pid}/files/{f['id']}/schedule-import"))
    rec = client.get(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    c = rec["proposal"]["candidates"][0]
    assert c["sheet"] == "Schema" and c["layout"] == "people_rows" and len(c["people"]) == 14
    body = {"sha256": rec["proposal"]["sha256"], "candidate_id": c["candidate_id"], "model_name": "Avdelning 7",
            "empty_means": "off", "empty_confirmed": True, "derive_demand": True,
            "people": [{"index": p["index"], "include": k not in exclude} for k, p in enumerate(c["people"])],
            "values": [{"value": v["value"], "kind": KIND[v["value"]][0], "shift_id": KIND[v["value"]][1],
                        "confirmed": True} for v in c["values"]],
            "shifts": SHIFTS, "shift_times_confirmed": True}
    res = client.post(f"{P}/{pid}/schedule-imports/{rec['import_id']}/apply", json=body)
    assert res.status_code == 201, res.text
    return f, client.get(f"{P}/{pid}/scheduling/models/{res.json()['model_id']}").json()


def _response(pkg: dict, file_id: str) -> dict:
    """The representative reviewer response (hand-written; ids copied from the package)."""
    m = pkg["scheduling"]["models"][0]
    mid, fp = m["model_id"], m["problem_fingerprint"]
    emp = [e["id"] for e in m["employees"]]
    wf = [f["finding_id"] for f in pkg["findings"] if f["finding_id"].startswith("WF-IMPACT-")]

    def rec(fid, claim, changes, claim_kind="feasible", **kw):
        return {"finding_id": fid, "category": "scheduling_recommendation", "finding_type": "recommendation",
                "severity": "medium", "confidence": "medium", "claim": claim, "independently_verifiable": True,
                "location": {"description": f"Scheduling model {mid}"},
                "suggested_verification": {"method": "schedule_scenario", "parameters": {
                    "model_id": kw.pop("model_id", mid), "problem_fingerprint": fp, "changes": changes,
                    "claim": claim_kind, "time_limit_seconds": SOLVER["time_limit_seconds"]}}, **kw}

    return {
        "protocol": "WRP", "protocol_version": "1.0", "document_type": "review_response",
        "review_id": pkg["review_id"], "project_id": pkg["project_id"], "round": pkg["round"] + 1,
        "reviewer": {"provider": "Claude", "review_type": "independent_review"},
        "summary": "Representative response (hand-written for the end-to-end test).",
        "findings": [
            {"finding_id": "C001", "category": "structural_weakness", "finding_type": "confirmed_observation",
             "severity": "high", "confidence": "high", "requires_human_review": True,
             "claim": "The Summering totals and headcount stop at the last person row, so a new hire is not counted.",
             "location": {"source_id": file_id, "sheet": "Summering"}, "related_finding_ids": wf[:1],
             "evidence": ["WorkForge impact analysis lists ranges ending at the last person line"]},
            rec("C002", f"Reducing {emp[0]} to 80 % still allows a schedule that meets every minimum.",
                [{"kind": "set_fte", "employee_id": emp[0], "fte": 0.8}]),
            rec("C003", "Adding one float nurse who can work every shift makes the workload fairer.",
                [{"kind": "add_employee", "employee": {"id": "float01", "name": "Float nurse", "team": "Avd 1",
                                                       "fte": 1.0}}], "fairer"),
            rec("C004", "Granting the same leave week to seven people is still workable.",
                [{"kind": "absence", "employee_id": e, "from_day": 14, "to_day": 20} for e in emp[:7]]),
            rec("C005", "Moving e099 to part time is harmless.",
                [{"kind": "set_fte", "employee_id": "e099", "fte": 0.5}]),
            rec("C006", "The night demand can be raised by one.", [{"kind": "demand_delta", "shift_id": "N", "delta": 1}],
                model_id="scm_does_not_exist"),
            {"finding_id": "C007", "category": "risk", "finding_type": "hypothesis", "severity": "low",
             "claim": "Leave weeks are planned without cover.", "related_finding_ids": ["WF-SCHED-NOT-IN-PACKAGE"],
             "location": {"description": f"Scheduling model {mid}"}},
        ],
        "markdown_report": "# Review\n\nRepresentative response for the WorkForge end-to-end test.",
    }


def test_claude_exchange_end_to_end(client, services, tmp_path, no_network):
    report: dict = {}
    src = WARD.build(tmp_path / "ward_roster.xlsx")
    original_sha = _sha(src)
    pid = _project(client, "Avdelning 7")["id"]

    # 1-2. case and source data: attach, inspect, import the roster as a scheduling model
    f, model = _import_model(client, pid, src)
    _job(client, client.post(f"{P}/{pid}/files/{f['id']}/inspect", json={}))
    problem = model["problem"]
    report["model"] = {"employees": len(problem["employees"]), "days": problem["days"],
                       "shifts": [s["id"] for s in problem["shifts"]], "demand_rows": len(problem["demand"])}

    # 3. analyse: solve, impact of a new hire (workbook formulas included)
    run_job = _job(client, client.post(f"{P}/{pid}/scheduling/runs", json={"problem": problem, "solver": SOLVER}))
    run = client.get(f"{P}/{pid}/scheduling/runs/{run_job['result']['run_id']}").json()
    base = run["baseline"]
    assert base["status"] in ("feasible", "optimal") and not base["hard_violations"] and not base["coverage_shortfalls"]
    report["baseline"] = {"status": base["status"], "quality": base["optimisation"]["quality"],
                          "max_abs_deviation": base["fairness"]["max_abs_deviation"],
                          "wall_time_seconds": base["wall_time_seconds"]}
    hire = {"kind": "add_employee", "employee": {"id": "new01", "name": "Ny sjuksköterska", "team": "Avd 1"}}
    imp_job = _job(client, client.post(f"{P}/{pid}/scheduling/models/{model['id']}/impact",
                                       json={"changes": [hire], "run_id": run["id"]}))
    impact = client.get(f"{P}/{pid}/scheduling/impacts/{imp_job['result']['impact_id']}").json()["report"]
    assert impact["workbook"]["status"] == "analysed"
    sheets = {(d["kind"], d["sheet"]) for d in impact["workbook"]["dependents"]}
    assert ("range_ends_at_last_person", "Summering") in sheets and ("per_person_family", "Summering") in sheets
    report["impact"] = {"risks": sorted(r["id"] for r in impact["risks"]),
                        "dependents": sorted(f"{k} {s}" for k, s in sheets)}

    # 4. export the review package (zip) with the model; employee names are withheld
    body = {"mode": "metadata_only", "format": "zip", "project_file_ids": [f["id"]],
            "schedule_model_ids": [model["id"]], "user_confirmed_contents": True}
    exp = _job(client, client.post(f"{P}/{pid}/reviews/exports", json=body))["result"]
    data = client.get(f"{P}/{pid}/reviews/exports/{exp['review_id']}/content").content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = z.namelist()
        pkg = json.loads(z.read(next(n for n in members if n.endswith("review_package.json"))))
        text = "\n".join(z.read(n).decode("utf-8", "replace") for n in members)
    if os.environ.get("WF_DUMP_PACKAGE"):
        Path(os.environ["WF_DUMP_PACKAGE"]).write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
    assert not [n for n in WARD.NAMES if n in text], "employee names must not leave WorkForge"
    assert "schedule_scenario" in {m["method_id"] for m in pkg["verification_methods"]}
    assert "## Scheduling models" in pkg["reviewer_instructions"]
    report["package"] = {"review_id": pkg["review_id"], "members": sorted(members), "findings": len(pkg["findings"]),
                         "size_bytes": exp["size_bytes"]}

    # 5. import the reviewer's response; references are checked against the package
    resp = write_json(tmp_path / "claude_response.json", _response(pkg, f["id"]))
    r = do_import(client, pid, resp)
    assert r.status_code == 201, r.text
    imp = r.json()
    warnings = imp["warnings"]
    assert imp["linked_export"] and imp["review_id"] == pkg["review_id"]
    assert imp["finding_count"] == 7 and imp["rejected_findings"] == []
    assert any("e099" in w and "C005" in w for w in warnings)
    assert any("scm_does_not_exist" in w and "C006" in w for w in warnings)
    assert any("WF-SCHED-NOT-IN-PACKAGE" in w and "C007" in w for w in warnings)
    assert not [w for w in warnings if "C001" in w or "C002" in w or "C003" in w or "C004" in w]
    report["import_warnings"] = warnings

    # 6. verify every recommendation with WorkForge's own methods
    job = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verify-all", json={}), 900)
    findings = {x["finding_id"]: x for x in client.get(f"{P}/{pid}/reviews/findings",
                                                       params={"import_id": imp["import_id"]}).json()}
    status = {k: v["current_status"] for k, v in findings.items()}
    assert status["C001"] == "REQUIRES_HUMAN_REVIEW"
    assert status["C002"] == "CONFIRMED"
    assert status["C004"] == "CONTRADICTED"
    assert status["C005"] == status["C006"] == status["C007"] == "NOT_VERIFIABLE"
    details = {k: client.get(f"{P}/{pid}/reviews/findings/{findings[k]['id']}").json()["verifications"][-1]
               for k in ("C002", "C003", "C004")}
    c3 = details["C003"]["calculation_details"]
    b3, s3 = c3["baseline"]["max_abs_deviation"], c3["scenario"]["max_abs_deviation"]
    assert status["C003"] == ("CONFIRMED" if s3 < b3 else "PARTIALLY_CONFIRMED") or (
        status["C003"] == "CONTRADICTED" and c3["baseline"]["optimisation_quality"] == "proven_optimal")
    assert details["C004"]["calculation_details"]["scenario"]["status"] == "infeasible"
    report["verification"] = {"by_status": job["result"]["by_status"], "status": status,
                              "C003_max_abs_deviation": [b3, s3],
                              "reasons": {k: v["status_reason"] for k, v in details.items()}}

    # 7. run a proposed scenario in the Scheduling Lab (explicit user action) and compare with the verification
    added = client.post(f"{P}/{pid}/reviews/findings/{findings['C002']['id']}/schedule-scenario", json={})
    assert added.status_code == 200, added.text
    model2 = added.json()
    assert model2["version"] == model["version"] + 1 and model2["problem"] == model["problem"]
    sc = model2["scenarios"][-1]
    assert sc["id"] == "rev_C002" and sc["changes"][0]["employee_id"] == problem["employees"][0]["id"]
    again = client.post(f"{P}/{pid}/reviews/findings/{findings['C002']['id']}/schedule-scenario", json={})
    assert again.status_code == 409 and again.json()["error"]["code"] == "scenario_exists"
    bad = client.post(f"{P}/{pid}/reviews/findings/{findings['C005']['id']}/schedule-scenario", json={})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_proposal"
    lab_job = _job(client, client.post(f"{P}/{pid}/scheduling/runs", json={
        "problem": model2["problem"], "scenarios": model2["scenarios"], "solver": SOLVER}))
    lab = client.get(f"{P}/{pid}/scheduling/runs/{lab_job['result']['run_id']}").json()
    lab_sc = lab["scenarios"][0]["result"]
    ver = details["C002"]["calculation_details"]["scenario"]
    assert lab_sc["status"] in ("feasible", "optimal") and not lab_sc["hard_violations"]
    reproducible = bool(ver["deterministic"] and lab_sc["optimisation"]["deterministic"])
    if reproducible:
        assert lab_sc["fairness"]["max_abs_deviation"] == ver["max_abs_deviation"]
        assert len(lab_sc["assignments"]) == ver["assignments"]
    report["lab_run"] = {"run_id": lab["id"], "scenario_status": lab_sc["status"],
                         "max_abs_deviation": lab_sc["fairness"]["max_abs_deviation"],
                         "verification_max_abs_deviation": ver["max_abs_deviation"],
                         "both_deterministic": reproducible}

    # 8. verification response for the reviewer: schema-valid, names withheld
    vrs = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verification-response",
                                   json={"format": "zip"}))["result"]
    vdata = client.get(f"{P}/{pid}/reviews/exports/{vrs['review_id']}/content").content
    with zipfile.ZipFile(io.BytesIO(vdata)) as z:
        vtext = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
        vdoc = json.loads(z.read("verification_response.json"))
    assert list(schemas.validator("verification_response").iter_errors(vdoc)) == []
    assert not [n for n in WARD.NAMES if n in vtext]
    assert {x["finding_id"] for x in vdoc["results"]} == set(status)
    report["verification_response"] = {"review_id": vrs["review_id"], "results": len(vdoc["results"]),
                                       "size_bytes": vrs["size_bytes"]}

    # nothing left the machine, and the source workbook is unchanged
    assert no_network == []
    assert _sha(src) == original_sha
    report["network_attempts"] = len(no_network)
    if os.environ.get("WF_EXCHANGE_REPORT"):
        Path(os.environ["WF_EXCHANGE_REPORT"]).write_text(json.dumps(report, indent=1, ensure_ascii=False),
                                                         encoding="utf-8")


def test_package_withholds_names_of_employees_and_excluded_grid_lines(client, tmp_path):
    """File metadata (table column names) carried roster names; lines the user excluded from the import too."""
    src = WARD.build(tmp_path / "ward_roster.xlsx")
    pid = _project(client, "Names")["id"]
    f, model = _import_model(client, pid, src, exclude=frozenset({0}))
    assert len(model["problem"]["employees"]) == 13
    _job(client, client.post(f"{P}/{pid}/files/{f['id']}/inspect", json={}))
    for mode in ("metadata_only", "findings_only"):
        body = {"mode": mode, "format": "zip", "project_file_ids": [f["id"]], "schedule_model_ids": [model["id"]],
                "user_confirmed_contents": True}
        exp = _job(client, client.post(f"{P}/{pid}/reviews/exports", json=body))["result"]
        data = client.get(f"{P}/{pid}/reviews/exports/{exp['review_id']}/content").content
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            text = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
        assert not [n for n in WARD.NAMES if n in text], mode
        assert f"{model['id']}-excluded-line-1" in text or mode == "findings_only"
