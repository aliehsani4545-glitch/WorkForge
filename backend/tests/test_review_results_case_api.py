"""Review Protocol: stored results, a pinned case version and optimization models in review packages; the
result_metric_check and optimization_scenario verification methods through the API; saving a proposal as a new
model (explicit action); and no leak of anonymised values through result text."""

from __future__ import annotations

import io
import json
import zipfile

from app.models.results import (AnalysisResultCreate, EvidenceRef, Finding, FindingClass, InputRef, Metric,
                                MetricBasis, Provenance, ResultStatus, Severity)

from .test_review_exports_api import SECRET_A, SECRET_B, _content, _export, _package, _req, _setup
from .test_review_import_api import do_import, write_json
from .test_xray_api import P, _poll

MODEL = {
    "name": "Mix", "variables": [{"name": "x", "kind": "integer", "lower": 0, "upper": 10},
                                 {"name": "y", "kind": "integer", "lower": 0, "upper": 10}],
    "constraints": [{"name": "cap", "terms": [{"var": "x", "coef": 1}, {"var": "y", "coef": 1}], "sense": "le",
                     "rhs": 4},
                    {"name": "min_y", "terms": [{"var": "y", "coef": 1}], "sense": "ge", "rhs": 1}],
    "objectives": [{"name": "profit", "sense": "maximize", "terms": [{"var": "x", "coef": 3}, {"var": "y", "coef": 2}]}],
}


def _result(services, env: dict, *, secret: str = SECRET_A) -> str:
    """A stored result whose title, metric key/label and finding text contain a value of the Name column."""
    from app.storage.db import connect
    with connect(services.layout.project_db(env["pid"])) as conn:
        fp = conn.execute("SELECT sha256 FROM project_files WHERE id = ?", (env["csv"],)).fetchone()[0]
    prov = Provenance(inputs=[InputRef(kind="file", ref=env["csv"], fingerprint=fp)], parameters={}, seed=None,
                      engine="statistics", engine_version="1.0", deterministic=True, input_fingerprint="c" * 64)
    rec = services.results.record(env["pid"], AnalysisResultCreate(
        module="statistics", kind="descriptive", title=f"Hours of {secret}", status=ResultStatus.completed,
        provenance=prov,
        metrics=[Metric(key="hours.mean", label="Mean hours", value=13.5, unit="h", basis=MetricBasis.calculated),
                 Metric(key="hours.top", label=f"Most hours: {secret}", value=secret, basis=MetricBasis.measured)],
        findings=[Finding(id="F-1", finding_class=FindingClass.fact, severity=Severity.medium,
                          statement=f"{secret} worked 30 hours on one day.",
                          evidence=[EvidenceRef(kind="row", ref="data:1", detail=f"Name={secret}")])]))
    return rec.id


def _all_text(client, env: dict, record: dict) -> str:
    data = _content(client, env["pid"], record["review_id"])
    if record["format"] != "zip":
        return data.decode("utf-8")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return "\n".join(zf.read(n).decode("utf-8", "replace") for n in zf.namelist())


def test_results_are_listed_with_provenance_and_withheld_outside_row_modes(client, services, tmp_path):
    env = _setup(client, tmp_path)
    rid = _result(services, env)
    full = _package(client, env, _export(client, env, _req(env, "full_file", result_ids=[rid])))
    [res] = full["results"]
    assert res["result_id"] == rid and res["engine"] == "statistics" and res["stale"] is False
    assert res["inputs"][0]["current"] == "present"
    assert {m["key"] for m in res["metrics"]} == {"hours.mean", "hours.top"} and res["metrics_withheld"] == 0
    [f] = [x for x in full["findings"] if x["finding_id"] in res["finding_ids"]]
    assert f["finding_id"].startswith("WF-RESULT-") and "30 hours" in f["claim"] and f["finding_class"] == "confirmed"

    meta = _package(client, env, _export(client, env, _req(env, "metadata_only", result_ids=[rid])))
    [res] = meta["results"]
    assert [m["key"] for m in res["metrics"]] == ["hours.mean"] and res["metrics_withheld"] == 1
    [f] = [x for x in meta["findings"] if x["finding_id"] in res["finding_ids"]]
    assert "withheld in metadata_only mode" in f["claim"] and "30 hours" not in f["claim"]

    r = client.post(f"{P}/{env['pid']}/reviews/exports", json=_req(env, "full_file", result_ids=["RES-20260101-"
                                                                                                  "000000000000"]))
    assert r.status_code == 404 and r.json()["error"]["code"] == "result_not_found"


def test_anonymized_values_never_leak_through_result_text(client, services, tmp_path):
    env = _setup(client, tmp_path)
    rid_a, rid_b = _result(services, env), _result(services, env, secret=SECRET_B)
    for fmt in ("json", "markdown", "zip"):
        rec = _export(client, env, _req(env, "anonymized", format=fmt, result_ids=[rid_a, rid_b]))
        text = _all_text(client, env, rec)
        assert SECRET_A not in text and SECRET_B not in text, fmt
        if fmt == "json":
            pkg = json.loads(text)
            titles = [r["title"] for r in pkg["results"]]
            assert all(t.startswith("Hours of ANON-") for t in titles)
            # the same value gets the same pseudonym in the result text and in the data extract
            names = {row[0] for e in pkg["data_extracts"] if e["table_id"] == "data" for row in e["rows"]}
            assert titles[0].removeprefix("Hours of ") in names


def test_case_version_is_pinned_and_changed_files_are_refused(client, services, tmp_path):
    env = _setup(client, tmp_path)
    rid = _result(services, env)
    case = client.post(f"{P}/{env['pid']}/cases", json={
        "name": "Staffing", "refs": [{"kind": "file", "ref": env["csv"], "role": "data"},
                                     {"kind": "result", "ref": rid}]}).json()
    cid = case["case"]["id"]
    pkg = _package(client, env, _export(client, env, _req(env, "metadata_only", case_id=cid)))
    assert pkg["case"]["case_id"] == cid and pkg["case"]["version"] == 1
    assert {(r["kind"], r["status"], r["included"]) for r in pkg["case"]["refs"]} == {
        ("file", "present", True), ("result", "present", True)}
    assert [r["result_id"] for r in pkg["results"]] == [rid]  # the case's result is included automatically

    env["csv_path"].write_text(env["csv_path"].read_text(encoding="utf-8") + "Extra,1,1,2026-01-10\n",
                               encoding="utf-8")
    job = client.post(f"{P}/{env['pid']}/files/{env['csv']}/inspect", json={}).json()
    assert _poll(client, job["id"])["status"] == "succeeded"
    r = client.post(f"{P}/{env['pid']}/reviews/exports", json=_req(env, "metadata_only", case_id=cid))
    assert r.status_code == 409 and r.json()["error"]["code"] == "case_reference_changed"
    # without the changed file the package can still be built; the case section shows what changed
    body = _req(env, "metadata_only", case_id=cid, project_file_ids=[env["book"]])
    pkg = _package(client, env, _export(client, env, body))
    assert {(r["kind"], r["status"], r["included"]) for r in pkg["case"]["refs"]} == {
        ("file", "changed", False), ("result", "present", True)}
    assert pkg["results"][0]["stale"] is True
    assert any("changed or are missing since they were pinned" in x for x in pkg["limitations"])


def _response(pkg: dict, rid: str, mid: str, fp: str) -> dict:
    def rec(fid, method, params, claim):
        return {"finding_id": fid, "category": "improvement", "finding_type": "recommendation", "severity": "medium",
                "confidence": "medium", "claim": claim, "independently_verifiable": True,
                "suggested_verification": {"method": method, "parameters": params}}
    return {
        "protocol": "WRP", "protocol_version": "1.0", "document_type": "review_response",
        "review_id": pkg["review_id"], "project_id": pkg["project_id"], "round": pkg["round"] + 1,
        "reviewer": {"provider": "Claude", "review_type": "independent_review"},
        "summary": "Hand-written test response.",
        "findings": [
            rec("R001", "result_metric_check", {"result_id": rid, "metric_key": "hours.mean", "expected": 13.5,
                                                "unit": "h"}, "Mean hours is 13.5."),
            rec("R002", "result_metric_check", {"result_id": rid, "metric_key": "hours.mean", "expected": 20},
                "Mean hours is 20."),
            rec("R003", "optimization_scenario", {"model_id": mid, "model_fingerprint": fp, "claim": "better",
                                                  "time_limit_seconds": 5,
                                                  "changes": [{"kind": "set_rhs", "constraint": "cap", "value": 6}]},
                "Raising capacity to 6 raises profit."),
            rec("R004", "optimization_scenario", {"model_id": "opm_ffffffffffffffff", "changes": [
                {"kind": "remove_constraint", "constraint": "cap"}]}, "Unknown model."),
        ],
        "markdown_report": "# Review\n\nTest.",
    }


def test_reviewer_proposals_are_verified_and_saved_only_by_explicit_action(client, services, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    rid = _result(services, env)
    m = client.post(f"{P}/{pid}/optimization/models", json={"name": "Mix", "model": MODEL})
    assert m.status_code == 201, m.text
    mid = m.json()["id"]
    r = client.post(f"{P}/{pid}/reviews/exports", json=_req(env, "anonymized", optimization_model_ids=[mid]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "optimization_models_not_allowed"
    pkg = _package(client, env, _export(client, env, _req(env, "metadata_only", result_ids=[rid],
                                                          optimization_model_ids=[mid])))
    [om] = pkg["optimization"]["models"]
    assert om["model_id"] == mid and om["model"]["constraints"][0]["name"] == "cap"
    assert {k["kind"] for k in pkg["optimization"]["scenario_change_kinds"]} >= {"set_rhs", "set_objective_coef"}
    assert {"result_metric_check", "optimization_scenario"} <= {x["method_id"] for x in pkg["verification_methods"]}

    imp = do_import(client, pid, write_json(tmp_path / "resp.json", _response(pkg, rid, mid, om["model_fingerprint"])))
    assert imp.status_code == 201, imp.text
    imp = imp.json()
    assert imp["rejected_findings"] == []
    assert any("opm_ffffffffffffffff" in w and "R004" in w for w in imp["warnings"])
    job = client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verify-all", json={}).json()
    assert _poll(client, job["id"], timeout=300)["status"] == "succeeded"
    found = {x["finding_id"]: x for x in client.get(f"{P}/{pid}/reviews/findings",
                                                    params={"import_id": imp["import_id"]}).json()}
    assert {k: v["current_status"] for k, v in found.items()} == {
        "R001": "CONFIRMED", "R002": "CONTRADICTED", "R003": "CONFIRMED", "R004": "NOT_VERIFIABLE"}

    # nothing was saved by verification; the user saves the proposal as a new model
    assert [x["id"] for x in client.get(f"{P}/{pid}/optimization/models").json()] == [mid]
    added = client.post(f"{P}/{pid}/reviews/findings/{found['R003']['id']}/optimization-scenario")
    assert added.status_code == 201, added.text
    new = added.json()
    assert new["id"] != mid and new["source"].startswith(f"review finding {found['R003']['id']}:")
    assert next(c for c in new["model"]["constraints"] if c["name"] == "cap")["rhs"] == 6
    assert client.get(f"{P}/{pid}/optimization/models/{mid}").json()["model"]["constraints"][0]["rhs"] == 4
    again = client.post(f"{P}/{pid}/reviews/findings/{found['R003']['id']}/optimization-scenario")
    assert again.status_code == 409 and again.json()["error"]["code"] == "scenario_exists"
    wrong = client.post(f"{P}/{pid}/reviews/findings/{found['R001']['id']}/optimization-scenario")
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "not_an_optimization_proposal"
    acts = [a["action"] for a in client.get(f"{P}/{pid}/activity").json()]
    assert "optimization_model.created_from_review" in acts
