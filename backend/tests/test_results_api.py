"""The shared results index (app.models.results, migration v12)."""

from __future__ import annotations

import sqlite3

import pytest
from pydantic import ValidationError

from app.models.results import (AnalysisResultCreate, EvidenceRef, Finding, FindingClass, Metric, MetricBasis,
                                Provenance, ResultStatus)
from app.storage.results_store import fingerprint_inputs
from tests.test_xray_api import P, _project


def _create(module: str = "statistics", kind: str = "descriptive", **kw) -> AnalysisResultCreate:
    fp = fingerprint_inputs([{"kind": "table", "ref": "t1", "fingerprint": "a" * 64}], {"columns": ["x"]})
    return AnalysisResultCreate(
        module=module, kind=kind, title="Descriptive statistics of x", status=ResultStatus.completed,
        provenance=Provenance(engine=module, engine_version="1.0", deterministic=True, input_fingerprint=fp,
                              parameters={"columns": ["x"]}),
        metrics=[Metric(key="x.mean", label="Mean of x", value=2.5, unit="h", basis=MetricBasis.calculated),
                 Metric(key="x.skew", label="Skewness of x", value=None, basis=MetricBasis.calculated,
                        note="Fewer than 3 values")],
        findings=[Finding(id="F1", finding_class=FindingClass.fact, statement="x has 4 values",
                          evidence=[EvidenceRef(kind="column", ref="t1:x")])], **kw)


def test_fingerprint_is_canonical_and_sensitive():
    a = fingerprint_inputs({"b": 1, "a": [1, 2]}, {"p": 1}, seed=3)
    assert a == fingerprint_inputs({"a": [1, 2], "b": 1}, {"p": 1}, seed=3)
    assert a != fingerprint_inputs({"a": [1, 2], "b": 1}, {"p": 1}, seed=4)
    assert a != fingerprint_inputs({"a": [2, 1], "b": 1}, {"p": 1}, seed=3)


def test_record_list_filter_and_read(client, services):
    pid = _project(client, "Results")["id"]
    first = services.results.record(pid, _create(), {"rows": [1, 2, 3, 4]})
    services.results.record(pid, _create(module="graph", kind="centrality"))

    listed = client.get(f"{P}/{pid}/results").json()
    assert [r["module"] for r in listed] == ["graph", "statistics"]
    assert listed[1]["metric_count"] == 2 and listed[1]["finding_count"] == 1
    only = client.get(f"{P}/{pid}/results", params={"module": "statistics", "kind": "descriptive"}).json()
    assert [r["id"] for r in only] == [first.id]

    got = client.get(f"{P}/{pid}/results/{first.id}").json()
    assert got["payload"] == {"rows": [1, 2, 3, 4]}
    assert got["result"]["metrics"][1]["value"] is None  # not computable stays None, never 0
    assert got["result"]["provenance"]["input_fingerprint"] == first.provenance.input_fingerprint


def test_results_are_immutable(client, services):
    pid = _project(client, "Immutable")["id"]
    res = services.results.record(pid, _create())
    with services.project_dbs.connect(pid) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE analysis_results SET title = 'changed' WHERE id = ?", (res.id,))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM analysis_results WHERE id = ?", (res.id,))


def test_not_found_and_validation(client):
    pid = _project(client, "Missing")["id"]
    r = client.get(f"{P}/{pid}/results/RES-20260101-000000000000")
    assert r.status_code == 404 and r.json()["error"]["code"] == "result_not_found"
    assert client.get(f"{P}/{pid}/results/not-an-id").status_code == 404
    assert client.get(f"{P}/{pid}/results", params={"module": "Bad Module"}).status_code == 422
    with pytest.raises(ValidationError):
        Metric(key="bad key with spaces", label="x", value=1, basis=MetricBasis.calculated)
    with pytest.raises(ValidationError):
        Provenance(engine="stats", engine_version="1", deterministic=True, input_fingerprint="short")
