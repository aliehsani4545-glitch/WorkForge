"""Comparing two imported reviews (alternative analyses): rule-based pairing, verdicts only from verification."""

from __future__ import annotations

from app.engines.review_protocol.compare import compare_reviews
from app.models.reviews import Finding, VerificationStatus

from .test_review_import_api import do_import, response_doc, write_json
from .test_xray_api import P, _project


def _f(key: str, claim: str, *, status=VerificationStatus.PENDING, category="risk", severity="high",
       location=None, method=None, params=None) -> Finding:
    return Finding(id=key, import_id="imp", finding_id=key, origin="external", reviewer_provider="Claude", round=1,
                   category=category, severity=severity, finding_type=None, confidence=None, claim=claim,
                   location=location or {}, suggested_method=method, suggested_parameters=params or {}, raw={},
                   current_status=status)


def test_pairing_order_and_verdicts():
    C, X = VerificationStatus.CONFIRMED, VerificationStatus.CONTRADICTED
    a = [
        _f("a1", "Night shifts are unevenly spread", location={"sheet": "Plan", "column": "Night"}, status=C),
        _f("a2", "Weekend coverage drops below demand", method="coverage_check", params={"day": 6}, status=C),
        _f("a3", "Overtime concentrated on few employees in December", severity="low"),
        _f("a4", "Formula in B2 references an empty cell"),
    ]
    b = [
        _f("b1", "Different wording entirely", location={"Sheet": "x", "sheet": " plan ", "column": "NIGHT"}, status=X),
        _f("b2", "Saturday is understaffed", method="coverage_check", params={"day": 6}, status=C),
        _f("b3", "December overtime concentrated on few employees", severity="critical"),
        _f("b4", "Holiday requests were ignored", category="fairness"),
    ]
    cmp = compare_reviews("impA", "impB", a, b)
    by = {(p.a.key, p.b.key): p for p in cmp.pairs}
    assert by[("a1", "b1")].basis == "same_location" and by[("a1", "b1")].status == "conflict"
    assert by[("a2", "b2")].basis == "same_method" and by[("a2", "b2")].status == "agreement"
    p3 = by[("a3", "b3")]
    assert p3.basis == "similar_wording" and p3.similarity >= 0.5 and p3.status == "severity_differs"
    assert [f.key for f in cmp.only_in_a] == ["a4"] and [f.key for f in cmp.only_in_b] == ["b4"]
    assert cmp.counts == {"pairs": 3, "only_in_a": 1, "only_in_b": 1, "agreement": 1, "conflict": 1,
                          "severity_differs": 1, "unresolved": 0}


def test_wording_needs_the_same_category():
    cmp = compare_reviews("a", "b", [_f("a1", "staff shortage on weekends", category="coverage")],
                          [_f("b1", "staff shortage on weekends", category="fairness")])
    assert cmp.pairs == [] and len(cmp.only_in_a) == 1


def test_compare_api(client, tmp_path):
    pid = _project(client, "Compare")["id"]
    fa = [{"finding_id": "F1", "claim": "Night shifts are unevenly spread across staff", "category": "fairness",
           "severity": "high", "location": {"sheet": "Plan"}},
          {"finding_id": "F2", "claim": "Only reviewer A says this", "category": "risk", "severity": "low"}]
    fb = [{"finding_id": "G1", "claim": "Uneven nights", "category": "fairness", "severity": "medium",
           "location": {"sheet": "Plan"}}]
    ra = do_import(client, pid, write_json(tmp_path / "a.json", response_doc(pid, "REV-A", fa)))
    rb = do_import(client, pid, write_json(tmp_path / "b.json", response_doc(pid, "REV-B", fb)))
    assert ra.status_code == 201 and rb.status_code == 201, (ra.text, rb.text)
    a, b = ra.json()["import_id"], rb.json()["import_id"]
    r = client.get(f"{P}/{pid}/reviews/compare", params={"a": a, "b": b})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(p["a"]["finding_id"], p["b"]["finding_id"], p["basis"], p["status"]) for p in body["pairs"]] == [
        ("F1", "G1", "same_location", "unresolved")]
    assert [f["finding_id"] for f in body["only_in_a"]] == ["F2"] and body["only_in_b"] == []
    assert body["provider_a"] == "Claude" and body["limitations"]
    assert client.get(f"{P}/{pid}/reviews/compare", params={"a": a, "b": a}).json()["error"]["code"] == "same_import"
    assert client.get(f"{P}/{pid}/reviews/compare", params={"a": a, "b": "imp_0000000000000000"}).status_code == 404
