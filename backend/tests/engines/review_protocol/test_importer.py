from __future__ import annotations

import copy
import json
import time

import pytest

from app.core.errors import ValidationFailed
from app.engines.review_protocol import schemas
from app.engines.review_protocol.importer import parse_review

from .test_zip_reader import make_zip

EXAMPLES = schemas.version_dir(schemas.LATEST_VERSION) / "examples"
PART9_BYTES = (EXAMPLES / "spec_part9_response.json").read_bytes()


def part9() -> dict:
    return json.loads(PART9_BYTES)


def enc(doc) -> bytes:
    return json.dumps(doc).encode()


def finding(fid: str, **kw) -> dict:
    return {"finding_id": fid, "claim": f"Claim {fid}", "severity": "low", **kw}


def _code(raw: bytes, name: str = "r.json") -> ValidationFailed:
    with pytest.raises(ValidationFailed) as exc:
        parse_review(raw, name)
    return exc.value


def test_spec_part9_imports_verbatim():
    r = parse_review(PART9_BYTES, "review.json")
    assert r.kind == "structured"
    assert len(r.findings) == 1 and r.rejected == [] and r.warnings == []
    idx, norm, raw = r.findings[0]
    assert idx == 0 and norm == raw == part9()["findings"][0]
    assert r.review_id == "REV-001" and r.project_id == "PROJECT-001" and r.round is None
    assert r.reviewer["provider"] == "Claude"
    import hashlib
    assert r.raw_sha256 == hashlib.sha256(PART9_BYTES).hexdigest()


def test_full_example_imports_without_warnings():
    r = parse_review((EXAMPLES / "review_response.full_example.json").read_bytes(), "x.json")
    assert len(r.findings) == 3 and r.rejected == [] and r.warnings == []
    assert r.markdown_report.startswith("# Review report")


def test_partially_valid_document():
    doc = part9()
    doc["findings"] = [finding("A1"), finding("A2"), finding("B1", severity="catastrophic"),
                       {"finding_id": "B2", "severity": "low"}]
    r = parse_review(enc(doc), "r.json")
    assert [f.index for f in r.findings] == [0, 1]
    assert [(x.index, x.finding_id) for x in r.rejected] == [(2, "B1"), (3, "B2")]
    assert any("severity" in e for e in r.rejected[0].errors)
    assert any("claim" in e for e in r.rejected[1].errors)


def test_non_object_and_odd_ids_are_rejected_not_crashing():
    doc = part9()
    doc["findings"] = ["text", 5, {"finding_id": ["x"], "claim": "c"}, {"finding_id": {"a": 1}, "claim": "c"}]
    r = parse_review(enc(doc), "r.json")
    assert r.findings == [] and [x.index for x in r.rejected] == [0, 1, 2, 3]
    assert all(x.finding_id is None for x in r.rejected)


def test_duplicate_ids_reject_all_sharing():
    doc = part9()
    doc["findings"] = [finding("D1"), finding("OK"), finding("D1", claim="other"), finding("D1", severity="bad")]
    r = parse_review(enc(doc), "r.json")
    assert [f.normalized["finding_id"] for f in r.findings] == ["OK"]
    assert [x.index for x in r.rejected] == [0, 2, 3]
    assert all("duplicate finding_id" in x.errors for x in r.rejected)
    assert len(r.rejected[2].errors) >= 2  # schema error and duplicate merged in one rejection
    assert any("Duplicate finding_id 'D1'" in w for w in r.warnings)


def test_case_normalisation_warns_and_preserves_raw():
    doc = part9()
    doc["findings"] = [finding("N1", severity="High", confidence="MEDIUM")]
    r = parse_review(enc(doc), "r.json")
    _, norm, raw = r.findings[0]
    assert norm["severity"] == "high" and norm["confidence"] == "medium"
    assert raw["severity"] == "High" and raw["confidence"] == "MEDIUM"
    assert len([w for w in r.warnings if "normalised" in w]) == 2


def test_unknown_properties_preserved_with_warning():
    doc = part9()
    doc["x_top"] = 1
    doc["findings"][0]["novel"] = {"k": "v"}
    r = parse_review(enc(doc), "r.json")
    assert r.document["x_top"] == 1 and r.findings[0].normalized["novel"] == {"k": "v"}
    assert any("x_top" in w for w in r.warnings) and any("novel" in w for w in r.warnings)


def test_unknown_property_names_capped():
    doc = part9()
    for i in range(30):
        doc[f"extra_{i:02d}"] = i
    r = parse_review(enc(doc), "r.json")
    w = next(w for w in r.warnings if "top-level" in w)
    assert "(+10 more)" in w


@pytest.mark.parametrize("mutate,code", [
    (lambda d: d.update(protocol="XYZ"), "unsupported_protocol"),
    (lambda d: d.pop("protocol"), "unsupported_protocol"),
    (lambda d: d.update(protocol_version="2.0"), "unsupported_version"),
    (lambda d: d.update(protocol_version=1.0), "unsupported_version"),
    (lambda d: d.update(document_type="review_package"), "wrong_document_type"),
    (lambda d: d.pop("findings"), "schema_invalid"),
    (lambda d: d.update(findings={"a": 1}), "schema_invalid"),
    (lambda d: d["reviewer"].pop("provider"), "schema_invalid"),
    (lambda d: d.update(review_id="../../x"), "schema_invalid"),
])
def test_envelope_errors(mutate, code):
    doc = part9()
    mutate(doc)
    exc = _code(enc(doc))
    assert exc.code == code
    if code == "unsupported_version":
        assert exc.details["supported"] == ["1.0"] and "found" in exc.details
    if code == "schema_invalid":
        assert isinstance(exc.details, list) and all({"path", "message"} <= set(e) for e in exc.details)


def test_findings_over_limit_is_envelope_error():
    doc = part9()
    doc["findings"] = [finding(f"F{i}") for i in range(5001)]
    assert _code(enc(doc)).code == "schema_invalid"


def test_not_an_object():
    assert _code(b"[1,2]").code == "schema_invalid"


def test_markdown_only():
    r = parse_review("# Report\n\n{\"protocol\": \"WRP\"}".encode(), "notes.MD")
    assert r.kind == "markdown_only" and r.findings == [] and r.document is None
    assert r.markdown_report.startswith("# Report")


def test_unsupported_extension():
    assert _code(b"{}", "r.exe").code == "unsupported_file_type"


def test_zip_with_response_and_markdown():
    raw = make_zip({"response.json": PART9_BYTES, "report.md": b"# Hello", "notes.txt": b"x"})
    r = parse_review(raw, "back.zip")
    assert r.kind == "structured" and len(r.findings) == 1
    assert r.markdown_report == "# Hello" and r.source_member == "response.json"
    assert any("notes.txt" in w for w in r.warnings)


def test_zip_prefers_json_markdown_report_field():
    doc = part9()
    doc["markdown_report"] = "inline"
    r = parse_review(make_zip({"r.json": enc(doc), "x.md": b"zip md"}), "b.zip")
    assert r.markdown_report == "inline" and r.markdown_members == {"x.md": "zip md"}


def test_zip_ignores_non_review_json():
    pkg = {"protocol": "WRP", "document_type": "review_package"}
    r = parse_review(make_zip({"pkg.json": enc(pkg), "manifest.json": b"{}", "r.json": PART9_BYTES}), "b.zip")
    assert r.source_member == "r.json"


def test_zip_two_review_documents_is_ambiguous():
    exc = _code(make_zip({"a.json": PART9_BYTES, "b/b.json": PART9_BYTES}), "b.zip")
    assert exc.code == "ambiguous_review_documents" and exc.details["members"] == ["a.json", "b/b.json"]


def test_zip_without_review_document():
    assert _code(make_zip({"x.json": b"{}", "r.md": b"# r"}), "b.zip").code == "no_review_document"


def test_zip_surfaces_member_parse_error():
    exc = _code(make_zip({"r.json": b'{"a": NaN}'}), "b.zip")
    assert exc.code == "non_finite_number" and exc.details["member"] == "r.json"


MALICIOUS = [
    "<script>alert(1)</script>",
    "{{7*7}}",
    "${7*7}",
    "__import__('os').system('rm -rf /')",
    "../../etc/passwd",
    "'; DROP TABLE findings; --",
    "1 OR 1=1",
    "=cmd|' /C calc'!A0",
    "‮evil\u0000null",
]


@pytest.mark.parametrize("payload", MALICIOUS)
def test_malicious_content_is_preserved_verbatim(payload):
    doc = part9()
    f = doc["findings"][0]
    f.update(claim=payload, reasoning=payload, evidence=[payload, {"description": payload, "value": payload}],
             suggested_verification={"method": payload, "parameters": {"expr": payload}})
    f["location"]["sheet"] = payload
    doc["summary"] = payload
    doc["markdown_report"] = payload
    r = parse_review(enc(doc), "r.json")
    _, norm, raw = r.findings[0]
    assert norm["claim"] == raw["claim"] == payload
    assert norm["suggested_verification"]["parameters"]["expr"] == payload
    assert norm["location"]["sheet"] == payload
    assert r.summary == payload and r.markdown_report == payload
    assert "49" not in json.dumps(norm)  # nothing was evaluated


def test_strings_at_and_over_limits():
    doc = part9()
    at = finding("L1", claim="c" * 5000, reasoning="r" * 20000)
    over = finding("L2", claim="c" * 5001)
    doc["findings"] = [at, over]
    r = parse_review(enc(doc), "r.json")
    assert len(r.findings[0].normalized["claim"]) == 5000
    assert r.rejected[0].finding_id == "L2"
    assert all(len(e) <= 200 for e in r.rejected[0].errors)


def test_original_document_not_mutated():
    doc = part9()
    doc["findings"][0]["severity"] = "HIGH"
    snapshot = copy.deepcopy(doc)
    r = parse_review(enc(doc), "r.json")
    assert r.document == snapshot


def test_verification_feedback_loose():
    doc = part9()
    doc["verification_feedback"] = [
        {"finding_id": "F001", "agreement": "Agree", "comment": "ok"},
        {"finding_id": "F002", "agreement": "maybe"},
        {"comment": "no id"},
        "junk",
    ]
    r = parse_review(enc(doc), "r.json")
    assert [x["finding_id"] for x in r.verification_feedback] == ["F001", "F002"]
    assert r.verification_feedback[0]["agreement"] == "agree"
    assert sum("verification_feedback" in w for w in r.warnings) == 4


def test_large_document_parses_quickly():
    doc = part9()
    doc["findings"] = [finding(f"F{i:05d}", category="formula_anomaly", reasoning="x" * 200,
                               evidence=["e1", {"description": "d"}], location={"sheet": "S", "cell": f"A{i}"})
                       for i in range(5000)]
    raw = enc(doc)
    start = time.perf_counter()
    r = parse_review(raw, "big.json")
    assert time.perf_counter() - start < 5
    assert len(r.findings) == 5000 and r.rejected == []
