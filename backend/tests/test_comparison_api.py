"""Comparison Studio API: every kind as a job, results index storage with provenance, history, 404/422."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.models.results import AnalysisResultCreate, Direction, InputRef, Metric, MetricBasis, Provenance
from app.storage.results_store import fingerprint_inputs

from .engines.comparison.test_cells import LEFT, RIGHT, write_xlsx
from .test_review_import_api import do_import, response_doc, write_json
from .test_scheduling_api import _small_problem
from .test_xray_api import P, _attach_path, _poll, _project


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _record(services, pid: str, metrics: list[Metric], params: dict, seed: int | None = None,
            fp: str = "a" * 64, title: str = "R") -> str:
    inputs = [InputRef(kind="file", ref="pfl_x", fingerprint=fp)]
    prov = Provenance(inputs=inputs, parameters=params, seed=seed, engine="statistics", engine_version="1.0",
                      deterministic=True,
                      input_fingerprint=fingerprint_inputs([i.model_dump(mode="json") for i in inputs], params, seed))
    create = AnalysisResultCreate(module="statistics", kind="descriptive", title=title, status="completed",
                                  provenance=prov, metrics=metrics)
    return services.results.record(pid, create, {}).id


def _compare(client, pid: str, body: dict, timeout: float = 60) -> dict:
    r = client.post(f"{P}/{pid}/comparisons", json=body)
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"], timeout=timeout)
    assert job["kind"] == "comparison.run" and job["status"] == "succeeded", job
    got = client.get(f"{P}/{pid}/comparisons/{job['result']['result_id']}")
    assert got.status_code == 200, got.text
    return got.json()


def test_results_comparison_stored_with_provenance(client, services):
    pid = _project(client, "Cmp")["id"]
    lo = Direction.lower_is_better
    a = _record(services, pid, [Metric(key="h.mean", label="Mean", value=40.0, basis=MetricBasis.calculated, direction=lo),
                                Metric(key="h.base", label="Zero", value=0, basis=MetricBasis.measured),
                                Metric(key="h.sd", label="SD", value=None, basis=MetricBasis.calculated),
                                Metric(key="h.min", label="Min", value=60, unit="min", basis=MetricBasis.measured)],
                {"conf": 0.95}, title="A")
    b = _record(services, pid, [Metric(key="h.mean", label="Mean", value=50.0, basis=MetricBasis.calculated, direction=lo),
                                Metric(key="h.base", label="Zero", value=2, basis=MetricBasis.measured),
                                Metric(key="h.sd", label="SD", value=1.0, basis=MetricBasis.calculated),
                                Metric(key="h.min", label="Min", value=1, unit="h", basis=MetricBasis.measured)],
                {"conf": 0.99}, title="B")
    got = _compare(client, pid, {"kind": "results", "result_ids": [a, b]})
    res, payload = got["result"], got["payload"]
    assert res["module"] == "comparison" and res["kind"] == "result_comparison" and res["status"] == "completed"
    assert [i["ref"] for i in res["provenance"]["inputs"]] == [a, b]
    assert res["provenance"]["input_fingerprint"] == fingerprint_inputs(res["provenance"]["inputs"],
                                                                        res["provenance"]["parameters"], None)
    rows = {r["key"]: r for r in payload["metrics"]["rows"]}
    mean = rows["h.mean"]["deltas"][0]
    assert (mean["verdict"], mean["abs_diff"], mean["rel_diff"]) == ("worse", 10.0, 0.25)
    assert rows["h.base"]["deltas"][0]["rel_diff"] is None and rows["h.base"]["deltas"][0]["abs_diff"] == 2
    assert rows["h.sd"]["deltas"][0]["verdict"] == "not_computable" and rows["h.sd"]["values"] == [None, 1.0]
    assert rows["h.min"]["deltas"][0]["verdict"] == "not_comparable"
    assert payload["metrics"]["provenance"]["data_identical"] is True
    assert [d["path"] for d in payload["metrics"]["provenance"]["parameter_differences"]] == ["conf"]
    classes = {f["id"]: f["finding_class"] for f in res["findings"]}
    assert classes["CMP-parameters-differ"] == "fact" and classes["CMP-counts"] == "calculation"
    summary = {m["key"]: m["value"] for m in res["metrics"]}
    assert summary["comparison.worse"] == 1 and summary["comparison.not_comparable"] == 1
    history = client.get(f"{P}/{pid}/comparisons").json()
    assert [h["id"] for h in history] == [res["id"]]
    # A statistics result is not a comparison.
    assert client.get(f"{P}/{pid}/comparisons/{a}").status_code == 404


def test_results_validation(client, services):
    pid = _project(client, "Cmp")["id"]
    a = _record(services, pid, [], {})
    assert client.post(f"{P}/{pid}/comparisons", json={"kind": "results", "result_ids": [a]}).status_code == 422
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "results", "result_ids": [a, a]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "duplicate_input"
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "results", "result_ids": [a, "RES-20260101-000000000000"]})
    assert r.status_code == 404
    assert client.post(f"{P}/{pid}/comparisons", json={"kind": "nope"}).status_code == 422
    assert client.post(f"{P}/prj_00000000000000000000000000000000/comparisons",
                       json={"kind": "results", "result_ids": [a, a]}).status_code in (404, 422)
    assert client.get(f"{P}/{pid}/comparisons/RES-bad").status_code == 404


def test_datasets_comparison_delegates_and_stores(client, tmp_path):
    pid = _project(client, "Cmp")["id"]
    base, cur = tmp_path / "base.csv", tmp_path / "cur.csv"
    base.write_text("Id,Hours,Dept\n1,10,Ops\n2,20,Ops\n3,30,Sales\n4,40,Sales\n", encoding="utf-8")
    cur.write_text("Id,Hours,Team\n1,20,A\n2,30,A\n3,40,B\n4,50,B\n5,60,B\n", encoding="utf-8")
    before = (_sha(base), _sha(cur))
    fb, fc = _attach_path(client, pid, base), _attach_path(client, pid, cur)
    got = _compare(client, pid, {"kind": "datasets", "baseline": {"file_id": fb["id"], "table_id": "data"},
                                 "current": {"file_id": fc["id"], "table_id": "data"}})
    res, payload = got["result"], got["payload"]
    assert res["kind"] == "dataset_comparison"
    assert payload["dataset"]["columns_added"] == ["Team"] and payload["dataset"]["columns_removed"] == ["Dept"]
    rows = {r["key"]: r for r in payload["metrics"]["rows"]}
    assert rows["dataset.rows"]["values"] == [4, 5] and rows["dataset.rows"]["deltas"][0]["abs_diff"] == 1
    assert rows["Hours.mean"]["values"] == [25.0, 40.0] and rows["Hours.mean"]["deltas"][0]["rel_diff"] == 0.6
    assert {i["fingerprint"] for i in res["provenance"]["inputs"]} == set(before)
    assert payload["metrics"]["provenance"]["data_identical"] is False
    ids = {f["id"] for f in res["findings"]}
    assert "DS-DQ-schema-columns-removed" in ids and "DS-not-causal" in ids
    assert (_sha(base), _sha(cur)) == before
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "datasets", "baseline": {"file_id": "pfl_0000000000000000",
                                                                                     "table_id": "data"},
                                                    "current": {"file_id": fc["id"], "table_id": "data"}})
    assert r.status_code == 404


def test_workbooks_comparison_formula_diff_and_cells(client, tmp_path):
    pid = _project(client, "Cmp")["id"]
    left, right = write_xlsx(tmp_path / "a.xlsx", LEFT), write_xlsx(tmp_path / "b.xlsx", RIGHT)
    before = (_sha(left), _sha(right))
    fl, fr = _attach_path(client, pid, left), _attach_path(client, pid, right)
    got = _compare(client, pid, {"kind": "workbooks", "left_file_id": fl["id"], "right_file_id": fr["id"]})
    res, payload = got["result"], got["payload"]
    assert res["kind"] == "workbook_comparison"
    assert payload["workbook"]["formula_diff"]["formulas_changed"] == 1
    cells = {c["cell"]: c["change"] for c in payload["workbook"]["cells"]["changes"]}
    assert cells["A1"] == "value_changed" and cells["B2"] == "formula_and_value_changed"
    m = {x["key"]: x["value"] for x in res["metrics"]}
    assert m["workbook_compare.cells_changed"] == 6 and m["workbook_compare.formulas_changed"] == 1
    assert (_sha(left), _sha(right)) == before
    csv = tmp_path / "x.csv"
    csv.write_text("a\n1\n")
    fx = _attach_path(client, pid, csv)
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "workbooks", "left_file_id": fl["id"], "right_file_id": fx["id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_format"


def test_schedules_comparison_of_baseline_and_scenario(client):
    pid = _project(client, "Cmp")["id"]
    req = {"problem": _small_problem(), "solver": {"time_limit_seconds": 2},
           "scenarios": [{"id": "abs", "name": "E0 absent", "changes": [
               {"kind": "absence", "employee_id": "E0", "from_day": 0, "to_day": 6}]}]}
    job = _poll(client, client.post(f"{P}/{pid}/scheduling/runs", json=req).json()["id"], timeout=120)
    assert job["status"] == "succeeded", job
    run_id = job["result"]["run_id"]
    infeasible = _small_problem() | {"demand": [{"shift_id": "D", "min_staff": 9}]}
    job2 = _poll(client, client.post(f"{P}/{pid}/scheduling/runs", json={"problem": infeasible}).json()["id"], timeout=60)
    bad_id = job2["result"]["run_id"]
    got = _compare(client, pid, {"kind": "schedules", "sides": [{"run_id": run_id}, {"run_id": run_id, "scenario_id": "abs"},
                                                                {"run_id": bad_id}]})
    res, payload = got["result"], got["payload"]
    assert res["kind"] == "schedule_comparison" and len(payload["schedules"]) == 3
    rows = {r["key"]: r for r in payload["metrics"]["rows"]}
    assert rows["schedule.hard_violations"]["values"][:2] == [0, 0]
    assert rows["schedule.max_abs_deviation_h"]["values"][2] is None  # infeasible: not computable, never 0
    assert rows["schedule.max_abs_deviation_h"]["deltas"][1]["verdict"] == "not_computable"
    assert rows["schedule.status"]["values"][2] == "infeasible"
    ids = {f["id"] for f in res["findings"]}
    assert {"SC-no-cost", "SC-different-problems", "CMP-data-different"} <= ids
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "schedules", "sides": [{"run_id": run_id},
                                                                                  {"run_id": run_id, "scenario_id": "zz"}]})
    assert r.status_code == 404 and r.json()["error"]["code"] == "scenario_not_found"
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "schedules", "sides": [{"run_id": run_id}, {"run_id": "nope"}]})
    assert r.status_code == 404


def test_reviews_comparison_is_stored(client, tmp_path):
    pid = _project(client, "Cmp")["id"]
    fa = [{"finding_id": "F1", "claim": "Night shifts are unevenly spread", "category": "fairness", "severity": "high",
           "location": {"sheet": "Plan"}}]
    fb = [{"finding_id": "G1", "claim": "Uneven nights", "category": "fairness", "severity": "medium",
           "location": {"sheet": "Plan"}}]
    a = do_import(client, pid, write_json(tmp_path / "a.json", response_doc(pid, "REV-A", fa))).json()["import_id"]
    b = do_import(client, pid, write_json(tmp_path / "b.json", response_doc(pid, "REV-B", fb))).json()["import_id"]
    got = _compare(client, pid, {"kind": "reviews", "import_a": a, "import_b": b})
    res, payload = got["result"], got["payload"]
    assert res["kind"] == "review_comparison" and payload["metrics"] is None
    assert len(payload["reviews"]["pairs"]) == 1
    assert any(f["finding_class"] == "unverified" for f in res["findings"])
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "reviews", "import_a": a, "import_b": a})
    assert r.status_code == 422


def test_registry_lists_comparison_as_available_with_the_closed_gaps(client):
    # Was "partial" until findings diff, graphs/models kinds, date ranges and row alignment were added and tested
    # (docs/MODULE_COMPLETION.md section 3); schedule cost stays documented as unsupported.
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    c = engines["comparison"]
    assert c["status"] == "available"
    for cap in ("result_comparison", "findings_diff", "graphs_comparison", "models_comparison", "date_range_metrics",
                "row_alignment"):
        assert cap in c["capabilities"]


def test_results_comparison_lists_new_and_removed_findings(client, services):
    from app.models.results import EvidenceRef, Finding, FindingClass, Severity
    pid = _project(client, "CmpF")["id"]

    def rec(findings, title):
        inputs = [InputRef(kind="file", ref="pfl_x", fingerprint="a" * 64)]
        prov = Provenance(inputs=inputs, parameters={}, seed=None, engine="statistics", engine_version="1.0",
                          deterministic=True, input_fingerprint=fingerprint_inputs(
                              [i.model_dump(mode="json") for i in inputs], {}, None))
        return services.results.record(pid, AnalysisResultCreate(
            module="statistics", kind="descriptive", title=title, status="completed", provenance=prov,
            findings=findings), {}).id

    ev = [EvidenceRef(kind="cell", ref="S!A1")]
    a = rec([Finding(id="RSK-1", finding_class=FindingClass.fact, severity=Severity.high, statement="old risk", evidence=ev),
             Finding(id="RSK-2", finding_class=FindingClass.fact, statement="kept")], "A")
    b = rec([Finding(id="RSK-2", finding_class=FindingClass.fact, statement="kept"),
             Finding(id="RSK-3", finding_class=FindingClass.fact, severity=Severity.critical, statement="new risk")], "B")
    got = _compare(client, pid, {"kind": "results", "result_ids": [a, b]})
    fd = got["payload"]["findings_diff"][0]
    assert fd["counts"]["new"] == 1 and fd["counts"]["removed"] == 1 and fd["counts"]["new_high"] == 1
    assert fd["new"][0]["current"]["id"] == "RSK-3" and fd["removed"][0]["baseline"]["id"] == "RSK-1"
    assert any(f["id"].startswith("FD-") and "1 new (1 high or critical)" in f["statement"]
               for f in got["result"]["findings"])


def test_graphs_comparison_shows_relationship_changes(client, tmp_path):
    from .test_graph_api import _build
    pid = _project(client, "CmpG")["id"]
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("from,to\nA,B\nB,C\n", encoding="utf-8")
    b.write_text("from,to\nA,B\nB,D\n", encoding="utf-8")
    spec = {"source": "table", "table_id": "data", "source_column": "from", "target_column": "to"}
    ga = _build(client, pid, {**spec, "file_id": _attach_path(client, pid, a)["id"]})
    gb = _build(client, pid, {**spec, "file_id": _attach_path(client, pid, b)["id"]})
    got = _compare(client, pid, {"kind": "graphs", "baseline_result_id": ga, "current_result_id": gb})
    g = got["payload"]["graph"]
    assert got["result"]["kind"] == "graph_comparison" and g["comparable"]
    assert g["counts"] == {"nodes_added": 1, "nodes_removed": 1, "edges_added": 1, "edges_removed": 1,
                           "edges_changed": 0}
    rows = {r["key"]: r for r in got["payload"]["metrics"]["rows"]}
    assert "graph.node_count" in rows
    # An event-log graph means something else: refused with the reason.
    log = tmp_path / "log.csv"
    log.write_text("case,activity,time\nc,A,1\nc,B,2\n", encoding="utf-8")
    gl = _build(client, pid, {"source": "event_log", "file_id": _attach_path(client, pid, log)["id"],
                              "table_id": "data", "case_column": "case", "activity_column": "activity",
                              "timestamp_column": "time"})
    other = _compare(client, pid, {"kind": "graphs", "baseline_result_id": ga, "current_result_id": gl})
    assert not other["payload"]["graph"]["comparable"] and other["result"]["status"] == "partial"
    assert any(f["id"] == "GR-not-comparable" for f in other["result"]["findings"])
    r = client.post(f"{P}/{pid}/comparisons", json={"kind": "graphs", "baseline_result_id": ga,
                                                    "current_result_id": ga})
    assert r.status_code == 422


def test_models_comparison_of_saved_optimization_models(client):
    pid = _project(client, "CmpM")["id"]
    exs = client.get("/api/v1/optimization/examples").json()
    model = next(e for e in exs if e["id"] == "tradeoff")["model"]
    changed = {**model, "constraints": [{**model["constraints"][0], "rhs": 12}]}
    ids = []
    for m in (model, changed):
        r = client.post(f"{P}/{pid}/optimization/models", json={"name": f"M{len(ids)}", "model": m})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    got = _compare(client, pid, {"kind": "models", "baseline": {"family": "optimization", "model_id": ids[0]},
                                 "current": {"family": "optimization", "model_id": ids[1]}})
    md = got["payload"]["model"]
    assert md["comparable"] and [c["path"] for c in md["changes"]] == ["model.constraints[cap].rhs"]
    assert got["result"]["provenance"]["inputs"][0]["kind"] == "model"
    sched = client.post(f"{P}/{pid}/scheduling/models", json={"name": "S", "problem": _small_problem()})
    assert sched.status_code == 201, sched.text
    other = _compare(client, pid, {"kind": "models", "baseline": {"family": "optimization", "model_id": ids[0]},
                                   "current": {"family": "scheduling", "model_id": sched.json()["id"]}})
    assert not other["payload"]["model"]["comparable"] and other["result"]["status"] == "partial"
    missing = client.post(f"{P}/{pid}/comparisons", json={"kind": "models", "baseline": {
        "family": "optimization", "model_id": ids[0]}, "current": {"family": "optimization", "model_id": "opm_nope"}})
    assert missing.status_code == 404


def test_dataset_comparison_reports_date_range_changes(client, tmp_path):
    pid = _project(client, "CmpD")["id"]
    base, cur = tmp_path / "b.csv", tmp_path / "c.csv"
    base.write_text("Id,Start\n1,2026-01-01\n2,2026-01-31\n", encoding="utf-8")
    cur.write_text("Id,Start\n1,2026-01-01\n2,2026-03-02\n", encoding="utf-8")
    fb, fc = _attach_path(client, pid, base), _attach_path(client, pid, cur)
    got = _compare(client, pid, {"kind": "datasets", "baseline": {"file_id": fb["id"], "table_id": "data"},
                                 "current": {"file_id": fc["id"], "table_id": "data"}})
    rows = {r["key"]: r for r in got["payload"]["metrics"]["rows"]}
    assert rows["Start.span_days"]["values"] == [30.0, 60.0]
    assert rows["Start.latest"]["values"] == ["2026-01-31T00:00:00", "2026-03-02T00:00:00"]
