"""Graph Studio API: builds and analyses as jobs, results index storage, views, node details, errors."""

from __future__ import annotations

import hashlib
from pathlib import Path

import openpyxl

from app.engines.scheduling.examples import example_problem

from .test_xray_api import P, _attach_path, _poll, _project, _xray


def _csv(path: Path) -> Path:
    path.write_text("from,to,strength,type\nA,B,1,uses\nB,C,1,uses\nA,C,5,uses\nC,D,1,feeds\nE,F,1,uses\n"
                    ",X,1,uses\n", encoding="utf-8")
    return path


def _book(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inputs"
    ws["A1"], ws["A2"] = 1, 2
    calc = wb.create_sheet("Calc Sheet")
    calc["B1"] = "='Inputs'!A1*2"
    calc["B2"] = "=B1+Inputs!A2"
    loop = wb.create_sheet("Loop")
    loop["A1"] = "=B1"
    loop["B1"] = "=A1+'Calc Sheet'!B2"
    wb.save(path)
    return path


def _job(client, url: str, body: dict, kind: str) -> dict:
    r = client.post(url, json=body)
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == kind
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    return job


def _build(client, pid: str, spec: dict) -> str:
    return _job(client, f"{P}/{pid}/graph/builds", {"spec": spec}, "graph.build")["result"]["result_id"]


def _analyse(client, pid: str, rid: str, params: dict) -> dict:
    job = _job(client, f"{P}/{pid}/graph/analyses", {"graph_result_id": rid, "params": params}, "graph.analysis")
    return client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()


def _spec(fid: str, **kw) -> dict:
    return {"source": "table", "file_id": fid, "table_id": "data", "source_column": "from", "target_column": "to",
            "weight_column": "strength", "type_column": "type", "weight_meaning": "distance", **kw}


def test_table_build_and_analyses_are_stored(client, tmp_path):
    pid = _project(client, "Graph")["id"]
    path = _csv(tmp_path / "edges.csv")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    f = _attach_path(client, pid, path)
    cols = client.get(f"{P}/{pid}/graph/files/{f['id']}/columns", params={"table_id": "data"}).json()
    assert [c["name"] for c in cols] == ["from", "to", "strength", "type"]

    rid = _build(client, pid, _spec(f["id"]))
    stored = client.get(f"{P}/{pid}/results/{rid}").json()
    res = stored["result"]
    assert res["module"] == "graph_intelligence" and res["kind"] == "graph_build"
    assert res["status"] == "partial"  # one row has an empty source
    metrics = {m["key"]: m["value"] for m in res["metrics"]}
    assert metrics["graph.node_count"] == 6 and metrics["graph.edge_count"] == 5
    assert metrics["graph.weak_component_count"] == 2 and metrics["graph.table.rows_skipped"] == 1
    assert res["provenance"]["inputs"][0]["fingerprint"] == before
    assert res["provenance"]["parameters"]["source_column"] == "from"
    assert len(stored["payload"]["graph"]["nodes"]) == 6

    paths = _analyse(client, pid, rid, {"analysis": "paths", "source": "A", "target": "D", "mode": "weighted"})
    assert paths["result"]["kind"] == "graph_paths"
    assert [n["id"] for n in paths["payload"]["result"]["paths"][0]["nodes"]] == ["A", "B", "C", "D"]
    assert {m["key"]: m["value"] for m in paths["result"]["metrics"]}["graph.path_distance"] == 3
    assert paths["result"]["provenance"]["inputs"][0] == {
        "kind": "result", "ref": rid, "fingerprint": res["provenance"]["input_fingerprint"], "label": res["title"]}

    dep = _analyse(client, pid, rid, {"analysis": "dependency", "node": "A"})
    assert {m["key"]: m["value"] for m in dep["result"]["metrics"]}["graph.impact_size"] == 3
    for params in ({"analysis": "components"}, {"analysis": "centrality"}, {"analysis": "cycles"},
                   {"analysis": "communities"}, {"analysis": "longest_chain"}):
        out = _analyse(client, pid, rid, params)
        assert out["result"]["status"] == "completed", out["result"]

    listed = client.get(f"{P}/{pid}/results", params={"module": "graph_intelligence"}).json()
    assert len(listed) == 8
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_view_node_and_search(client, tmp_path):
    pid = _project(client)["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "e.csv"))
    rid = _build(client, pid, _spec(f["id"]))
    info = client.get(f"{P}/{pid}/graph/builds/{rid}").json()
    assert info["node_count"] == 6 and info["edge_count"] == 5 and info["directed"] is True
    assert info["result"]["id"] == rid and info["weight_meaning"] == "distance" and "nodes" not in info
    v = client.post(f"{P}/{pid}/graph/builds/{rid}/view", json={"max_nodes": 3}).json()
    assert v["total_nodes"] == 6 and v["shown_nodes"] == 3 and v["omitted_nodes"] == 3
    focus = client.post(f"{P}/{pid}/graph/builds/{rid}/view", json={"focus": "D", "hops": 1}).json()
    assert {n["id"] for n in focus["nodes"]} == {"C", "D"}
    d = client.post(f"{P}/{pid}/graph/builds/{rid}/node", json={"node": "C"}).json()
    assert {p["node"]["id"] for p in d["predecessors"]} == {"A", "B"}
    assert d["predecessors"][0]["edge"]["evidence"][0]["kind"] == "row"
    hits = client.post(f"{P}/{pid}/graph/builds/{rid}/search", json={"q": "e"}).json()
    assert [h["id"] for h in hits] == ["E"]
    assert client.post(f"{P}/{pid}/graph/builds/{rid}/node", json={"node": "nope"}).status_code == 404


def test_workbook_build_needs_xray_then_finds_cycle(client, tmp_path):
    pid = _project(client)["id"]
    f = _attach_path(client, pid, _book(tmp_path / "deps.xlsx"))
    spec = {"source": "workbook", "file_id": f["id"], "granularity": "cell"}
    r = client.post(f"{P}/{pid}/graph/builds", json={"spec": spec})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"
    _xray(client, pid, f["id"])
    rid = _build(client, pid, spec)
    res = client.get(f"{P}/{pid}/results/{rid}").json()["result"]
    metrics = {m["key"]: m["value"] for m in res["metrics"]}
    assert metrics["graph.cyclic_component_count"] == 1 and metrics["graph.workbook.formula_count"] == 4
    assert res["provenance"]["inputs"][1]["kind"] == "xray"
    cyc = [x for x in res["findings"] if "Circular reference" in x["statement"]]
    assert len(cyc) == 1 and {e["ref"] for e in cyc[0]["evidence"]} == {"Loop!A1", "Loop!B1"}
    impact = _analyse(client, pid, rid, {"analysis": "dependency", "node": "Inputs!A1"})
    nodes = {n["id"] for lv in impact["payload"]["result"]["downstream"] for n in lv["nodes"]}
    assert nodes == {"Calc Sheet!B1", "Calc Sheet!B2", "Loop!A1", "Loop!B1"}
    sheets = _build(client, pid, {"source": "workbook", "file_id": f["id"]})
    payload = client.get(f"{P}/{pid}/results/{sheets}").json()["payload"]["graph"]
    assert {(e["source"], e["target"]) for e in payload["edges"]} == {
        ("sheet:Inputs", "sheet:Calc Sheet"), ("sheet:Calc Sheet", "sheet:Loop")}


def test_schedule_build_reports_single_points_of_failure(client):
    pid = _project(client)["id"]
    m = client.post(f"{P}/{pid}/scheduling/models",
                    json={"name": "Rota", "problem": example_problem().model_dump(mode="json")})
    assert m.status_code == 201, m.text
    rid = _build(client, pid, {"source": "schedule", "model_id": m.json()["id"]})
    res = client.get(f"{P}/{pid}/results/{rid}").json()["result"]
    metrics = {x["key"]: x["value"] for x in res["metrics"]}
    # Example: 'lead' is held by E01, E06, E11, E16 and 'night' by every even-numbered employee.
    assert metrics["graph.single_point_of_failure_count"] == 0
    assert metrics["graph.nodes.employee"] == 20 and metrics["graph.nodes.shift"] == 3
    assert res["provenance"]["inputs"][0]["kind"] == "model"


def test_errors(client, tmp_path):
    pid = _project(client)["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "e.csv"))
    url = f"{P}/{pid}/graph/builds"
    bad = client.post(url, json={"spec": {**_spec(f["id"]), "target_column": "from"}})
    assert bad.status_code == 422
    assert client.post(url, json={"spec": {"source": "nope"}}).status_code == 422
    assert client.post(url, json={"spec": _spec("pfl_0000000000000000")}).status_code == 404
    assert client.post(url, json={"spec": {"source": "schedule", "model_id": "scm_missing"}}).status_code == 404
    wb = client.post(url, json={"spec": {"source": "workbook", "file_id": f["id"]}})
    assert wb.status_code == 422 and wb.json()["error"]["code"] == "unsupported_format"
    # Unknown column: the job fails with a clear error.
    r = client.post(url, json={"spec": _spec(f["id"], weight_column="nope")})
    job = _poll(client, r.json()["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "unknown_column"

    rid = _build(client, pid, _spec(f["id"]))
    a = f"{P}/{pid}/graph/analyses"
    assert client.post(a, json={"graph_result_id": "RES-20260101-000000000000",
                                "params": {"analysis": "components"}}).status_code == 404
    assert client.post(a, json={"graph_result_id": "nope", "params": {"analysis": "components"}}).status_code == 422
    assert client.post(a, json={"graph_result_id": rid, "params": {"analysis": "paths", "source": "A",
                                                                   "target": "Z"}}).status_code == 404
    assert client.post(a, json={"graph_result_id": rid,
                                "params": {"analysis": "paths", "source": "A", "target": "D",
                                           "max_hops": 99}}).status_code == 422
    comp = _job(client, a, {"graph_result_id": rid, "params": {"analysis": "components"}}, "graph.analysis")
    analysis_id = comp["result"]["result_id"]
    not_graph = client.post(a, json={"graph_result_id": analysis_id, "params": {"analysis": "components"}})
    assert not_graph.status_code == 422 and not_graph.json()["error"]["code"] == "not_a_graph"
    assert client.post(f"{P}/{pid}/graph/builds/{analysis_id}/view", json={}).status_code == 422
    assert client.post(f"{P}/{pid}/graph/builds/{rid}/view", json={"max_nodes": 0}).status_code == 422
    assert client.post(f"{P}/prj_doesnotexist/graph/builds/{rid}/view", json={}).status_code == 404


def test_view_on_a_large_edge_list_is_capped(client, tmp_path):
    import time

    path = tmp_path / "big.csv"
    rows = ["from,to"] + [f"n{i},n{(i * 7 + 1) % 10000}" for i in range(20000)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    pid = _project(client)["id"]
    f = _attach_path(client, pid, path)
    rid = _build(client, pid, {"source": "table", "file_id": f["id"], "table_id": "data",
                               "source_column": "from", "target_column": "to"})
    client.post(f"{P}/{pid}/graph/builds/{rid}/view", json={"max_nodes": 150})  # warms the cache
    t0 = time.perf_counter()
    v = client.post(f"{P}/{pid}/graph/builds/{rid}/view", json={"max_nodes": 150}).json()
    elapsed = time.perf_counter() - t0
    assert v["total_nodes"] == 20000 and v["shown_nodes"] == 150 and v["omitted_nodes"] == 19850
    assert elapsed < 10, elapsed


def test_registry_lists_graph_as_available_with_the_closed_gaps(client):
    # Was "partial" until dynamic/structured references, staleness, process/entity graphs and the graphs comparison
    # were added and tested (docs/MODULE_COMPLETION.md section 2).
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    g = engines["graph_intelligence"]
    assert g["status"] == "available"
    for cap in ("pagerank", "dynamic_reference_edges", "structured_reference_resolution", "source_staleness_check",
                "event_log_process_graph", "entity_column_graph", "graph_comparison"):
        assert cap in g["capabilities"]


def test_graph_is_flagged_stale_when_its_source_file_changes(client, tmp_path):
    pid = _project(client)["id"]
    path = _book(tmp_path / "deps.xlsx")
    f = _attach_path(client, pid, path)
    _xray(client, pid, f["id"])
    rid = _build(client, pid, {"source": "workbook", "file_id": f["id"]})
    info = client.get(f"{P}/{pid}/graph/builds/{rid}").json()
    assert info["stale"] is False and info["stale_reason"] is None

    wb = openpyxl.load_workbook(path)
    wb["Inputs"]["A3"] = 99
    wb.save(path)
    r = client.post(f"{P}/{pid}/files/{f['id']}/inspect")
    assert r.status_code == 202 and _poll(client, r.json()["id"])["status"] == "succeeded"
    info = client.get(f"{P}/{pid}/graph/builds/{rid}").json()
    assert info["stale"] is True and "has changed since the graph was built" in info["stale_reason"]

    # A new build from the old X-Ray says it shows the earlier version.
    rid2 = _build(client, pid, {"source": "workbook", "file_id": f["id"]})
    info2 = client.get(f"{P}/{pid}/graph/builds/{rid2}").json()
    assert not info2["complete"] and any("earlier version" in lim for lim in info2["limitations"])

    # Table graphs are checked the same way (the CSV is unchanged here).
    table = _build(client, pid, _spec(_attach_path(client, pid, _csv(tmp_path / "e.csv"))["id"]))
    assert client.get(f"{P}/{pid}/graph/builds/{table}").json()["stale"] is False


def test_event_log_and_entity_builds_are_stored(client, tmp_path):
    pid = _project(client)["id"]
    log = tmp_path / "log.csv"
    log.write_text("case,activity,time,clerk\nc1,Register,2026-03-01T09:00,Ann\nc1,Check,2026-03-01T11:00,Bo\n"
                   "c2,Register,2026-03-01T08:00,Ann\nc2,Check,2026-03-01T09:00,Ann\n", encoding="utf-8")
    f = _attach_path(client, pid, log)
    rid = _build(client, pid, {"source": "event_log", "file_id": f["id"], "table_id": "data",
                               "case_column": "case", "activity_column": "activity", "timestamp_column": "time"})
    full = client.get(f"{P}/{pid}/results/{rid}").json()
    metrics = {m["key"]: m["value"] for m in full["result"]["metrics"]}
    assert metrics["graph.process.case_count"] == 2 and metrics["graph.process.variant_count"] == 1
    edges = {(e["source"], e["target"]): e for e in full["payload"]["graph"]["edges"]}
    assert edges[("act:Register", "act:Check")]["weight"] == 2
    assert edges[("act:Register", "act:Check")]["attrs"]["duration_mean"] == 1.5
    ent = _build(client, pid, {"source": "entities", "file_id": f["id"], "table_id": "data",
                               "columns": ["activity", "clerk"]})
    g = client.get(f"{P}/{pid}/results/{ent}").json()["payload"]["graph"]
    assert not g["directed"] and {n["id"] for n in g["nodes"]} == {"activity:Register", "activity:Check",
                                                                   "clerk:Ann", "clerk:Bo"}
    bad = client.post(f"{P}/{pid}/graph/builds", json={"spec": {
        "source": "event_log", "file_id": f["id"], "table_id": "data", "case_column": "case",
        "activity_column": "case", "timestamp_column": "time"}})
    assert bad.status_code == 422
