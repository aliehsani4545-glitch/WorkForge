from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime

import pytest

from app.engines.review_protocol import schemas
from app.engines.review_protocol.reviewer_instructions import FOLLOWUP_INSTRUCTION
from app.engines.review_protocol.verification_response import (
    build_verification_response,
    build_verification_zip,
    render_verification_markdown,
)
from app.models.reviews import EvidenceItem, Finding, VerificationRecord, VerificationStatus

from .fixtures import METHODS

T = datetime(2026, 11, 16, 13, 0, tzinfo=UTC)
ODD_CLAIM = "  Légende | G24\t≠ G23\n\n  \U0001F600 ‮​ trailing  \r\n"


def make_finding(key: str, fid: str, claim: str) -> Finding:
    return Finding(id=key, import_id="imp_1", finding_id=fid, origin="external", reviewer_provider="Claude",
                   round=1, category="formula_anomaly", severity="high", finding_type=None, confidence=None,
                   claim=claim, raw={"finding_id": fid, "claim": claim},
                   current_status=VerificationStatus.PENDING)


def make_record(key: str, fid: str, status: VerificationStatus, method: str | None, **kw) -> VerificationRecord:
    return VerificationRecord(
        verification_id=f"ver_{fid.lower()}", finding_key=key, finding_id=fid, method_id=method,
        method_version=kw.pop("method_version", None), parameters=kw.pop("parameters", {}),
        tested_proposition=kw.pop("tested_proposition", None), status=status,
        status_reason=kw.pop("status_reason", "reason"), decided_by="system", created_at=T, **kw)


def items():
    f1 = make_finding("fnd_1", "F001", ODD_CLAIM)
    r1 = make_record("fnd_1", "F001", VerificationStatus.CONFIRMED, "formula_pattern_comparison",
                     parameters={"sheet": "Personschema", "cell": "G24"},
                     tested_proposition="Normalised formula at G24 differs from the column majority.",
                     criteria={"rule": "differs_from_column_majority == true"},
                     evidence=[EvidenceItem(description="G24 differs", location={"sheet": "Personschema",
                                                                                  "cell": "G24"},
                                            values={"g24": "=SUM(B24:E24)"}),
                               EvidenceItem(description="no location")],
                     data_references=[{"sheet": "Personschema", "range": "G4:G24"}])
    f2 = make_finding("fnd_2", "F002", "The schedule assumes 40-hour weeks.")
    r2 = make_record("fnd_2", "F002", VerificationStatus.NOT_VERIFIABLE, None,
                     additional_requirements=["Contract hours per employee"],
                     limitations=["No contract data supplied"])
    return [(f1, r1), (f2, r2)]


def build():
    return build_verification_response("REV-2026-0001", "prj_0123456789abcdef", 3, T, "0.6.0", items(), METHODS)


def test_validates_and_preserves_claim_verbatim():
    doc = build()
    schemas.validator("verification_response").validate(doc)
    r1, r2 = doc["results"]
    assert r1["original_claim"] == ODD_CLAIM
    assert json.loads(json.dumps(doc, ensure_ascii=False))["results"][0]["original_claim"] == ODD_CLAIM
    assert r1["method"] == {"method_id": "formula_pattern_comparison", "version": "1.0",
                            "title": "Formula pattern comparison"}
    assert r1["tested_proposition"].startswith("Normalised")
    assert r1["evidence"][1] == {"description": "no location"}
    assert r1["verified_at"] == "2026-11-16T13:00:00Z" and r1["reviewer_provider"] == "Claude"
    assert r2["method"] is None and r2["status"] == "NOT_VERIFIABLE"
    assert "criteria" not in r2 and "tested_proposition" not in r2
    assert FOLLOWUP_INSTRUCTION in doc["reviewer_instructions"]


def test_mismatched_record_raises():
    f, r = items()[0]
    with pytest.raises(ValueError):
        build_verification_response("R", "P", 1, T, "0.6.0", [(f, items()[1][1])], METHODS)


def test_unknown_method_version_raises():
    f, _ = items()[0]
    r = make_record("fnd_1", "F001", VerificationStatus.CONFIRMED, "not_in_catalogue")
    with pytest.raises(ValueError):
        build_verification_response("R", "P", 1, T, "0.6.0", [(f, r)], METHODS)


def test_markdown_quotes_claim_and_escapes_table():
    doc = build()
    md = render_verification_markdown(doc)
    assert "Légende \\| G24" in md  # overview table cell escaped
    assert "> The schedule assumes 40-hour weeks." in md
    assert "NOT_VERIFIABLE" in md and "Contract hours per employee" in md


def test_verification_zip():
    doc = build()
    raw = build_verification_zip(doc, render_verification_markdown(doc))
    zf = zipfile.ZipFile(io.BytesIO(raw))
    assert zf.namelist() == ["verification_response.json", "verification_response.md", "REVIEWER_INSTRUCTIONS.md",
                             "schemas/review_response.schema.json", "schemas/common.schema.json",
                             "schemas/review_response.example.json", "manifest.json"]
    manifest = json.loads(zf.read("manifest.json"))
    for m in manifest["members"]:
        assert hashlib.sha256(zf.read(m["path"])).hexdigest() == m["sha256"]
    example = json.loads(zf.read("schemas/review_response.example.json"))
    schemas.validator("review_response").validate(example)
    assert example["review_id"] == "REV-2026-0001" and example["round"] == 4
    assert json.loads(zf.read("verification_response.json")) == doc
