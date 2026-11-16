"""Export WorkForge's verification results as a WRP ``verification_response``.

Each result reproduces the reviewer's original claim verbatim and states the
proposition WorkForge actually tested separately. The document is validated
against ``verification_result.schema.json``; a failure is a WorkForge bug.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.engines.review_protocol import schemas
from app.engines.review_protocol.package_builder import PackageBuildError, iso
from app.engines.review_protocol.renderers import (
    cell,
    dump_json,
    manifest,
    quote,
    schema_members,
    table,
    write_zip,
)
from app.engines.review_protocol.reviewer_instructions import build_followup_instructions
from app.models.reviews import Finding, MethodDescriptor, VerificationRecord, VerificationStatus

RESPONSE_SCHEMA_FILE = "schemas/review_response.schema.json"
RESPONSE_EXAMPLE_FILE = "schemas/review_response.example.json"


def _method(record: VerificationRecord, catalogue: dict[str, MethodDescriptor]) -> dict[str, Any] | None:
    if record.method_id is None:
        return None
    desc = catalogue.get(record.method_id)
    version = record.method_version or (desc.version if desc else None)
    if version is None:
        raise ValueError(f"No version known for method {record.method_id!r}")
    out: dict[str, Any] = {"method_id": record.method_id, "version": version}
    if desc is not None:
        out["title"] = desc.title
    return out


def _result(finding: Finding, record: VerificationRecord,
            catalogue: dict[str, MethodDescriptor]) -> dict[str, Any]:
    if record.finding_key != finding.id:
        raise ValueError(f"Verification {record.verification_id} belongs to {record.finding_key}, not {finding.id}")
    out: dict[str, Any] = {
        "verification_id": record.verification_id,
        "finding_id": finding.finding_id,
    }
    if finding.reviewer_provider is not None:
        out["reviewer_provider"] = finding.reviewer_provider
    out["original_claim"] = finding.claim
    if record.tested_proposition is not None:
        out["tested_proposition"] = record.tested_proposition
    out.update({
        "status": VerificationStatus(record.status).value,
        "status_reason": record.status_reason,
        "method": _method(record, catalogue),
        "parameters": record.parameters,
    })
    if record.criteria is not None:
        out["criteria"] = record.criteria
    out["evidence"] = [
        {k: v for k, v in (("description", e.description), ("location", e.location), ("values", e.values))
         if v is not None}
        for e in record.evidence
    ]
    out.update({
        "calculation_details": record.calculation_details,
        "data_references": record.data_references,
        "limitations": record.limitations,
        "additional_requirements": record.additional_requirements,
        "verified_at": iso(record.created_at),
        "decided_by": record.decided_by,
    })
    return out


def build_verification_response(review_id: str, project_id: str, round: int, created_at: datetime | str,
                                workforge_version: str, items: list[tuple[Finding, VerificationRecord]],
                                methods: list[MethodDescriptor]) -> dict[str, Any]:
    catalogue = {m.method_id: m for m in methods}
    doc: dict[str, Any] = {
        "protocol": "WRP",
        "protocol_version": schemas.LATEST_VERSION,
        "document_type": "verification_response",
        "review_id": review_id,
        "project_id": project_id,
        "round": round,
        "created_at": iso(created_at),
        "workforge_version": workforge_version,
        "reviewer_instructions": build_followup_instructions(
            min(round + 1, 1000), methods, RESPONSE_SCHEMA_FILE, RESPONSE_EXAMPLE_FILE,
            review_id=review_id, project_id=project_id, version=schemas.LATEST_VERSION),
        "results": [_result(f, r, catalogue) for f, r in items],
    }
    errors = sorted(schemas.validator("verification_response").iter_errors(doc),
                    key=lambda e: list(map(str, e.absolute_path)))
    if errors:
        raise PackageBuildError("Generated verification response does not match its schema (WorkForge bug)",
                                details=[{"path": "/" + "/".join(map(str, e.absolute_path)),
                                          "message": e.message[:200]} for e in errors[:20]])
    return doc


def render_verification_markdown(doc: dict[str, Any]) -> str:
    results = doc["results"]
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    lines = [f"# WorkForge verification response for review {doc['review_id']}", "",
             table(["Field", "Value"], [["Project", doc["project_id"]], ["Round", doc["round"]],
                                        ["Created", doc["created_at"]],
                                        ["WorkForge version", doc["workforge_version"]],
                                        ["Results", len(results)]]), "",
             "## Summary", ""]
    lines += [table(["Status", "Count"], sorted(counts.items())) if counts else "No results.", ""]
    lines += ["## Overview", "", table(["Verification", "Finding", "Status", "Method", "Original claim"], [
        [r["verification_id"], r["finding_id"], r["status"],
         f"{r['method']['method_id']} v{r['method']['version']}" if r["method"] else "none", r["original_claim"]]
        for r in results]), ""]
    lines += ["## Results", ""]
    for r in results:
        lines += [f"### {cell(r['finding_id'])}: {r['status']}", "",
                  f"Verification ID: `{r['verification_id']}`. Decided by: {r['decided_by']}. "
                  f"Verified at: {cell(r['verified_at'])}.", "",
                  "Original claim (verbatim):", "", quote(r["original_claim"]), ""]
        if r.get("tested_proposition"):
            lines += ["Tested proposition:", "", quote(r["tested_proposition"]), ""]
        lines += ["Status reason:", "", quote(r["status_reason"]), ""]
        if r["method"]:
            lines += [f"Method: `{cell(r['method']['method_id'])}` version {cell(r['method']['version'])}", ""]
        else:
            lines += ["Method: none (no catalogued method applies)", ""]
        if r.get("parameters"):
            lines += [f"Parameters: {cell(r['parameters'], 2000)}", ""]
        if r.get("criteria"):
            lines += [f"Criteria: {cell(r['criteria'], 2000)}", ""]
        if r["evidence"]:
            lines += ["Evidence:", ""] + [f"- {cell(e['description'], 2000)}" for e in r["evidence"]] + [""]
        if r["limitations"]:
            lines += ["Limitations:", ""] + [f"- {cell(x, 2000)}" for x in r["limitations"]] + [""]
        if r["additional_requirements"]:
            lines += ["Would be needed to verify:", ""] + \
                     [f"- {cell(x, 2000)}" for x in r["additional_requirements"]] + [""]
    lines += ["## Reviewer instructions", "", doc["reviewer_instructions"], ""]
    return "\n".join(lines)


def build_verification_zip(doc: dict[str, Any], markdown: str) -> bytes:
    """Members: verification_response.json, verification_response.md, REVIEWER_INSTRUCTIONS.md,
    the review_response schema, common schema, an example response, and manifest.json."""
    next_round = min(doc["round"] + 1, 1000)
    members = [
        ("verification_response.json", dump_json(doc)),
        ("verification_response.md", markdown.encode("utf-8")),
        ("REVIEWER_INSTRUCTIONS.md", (doc["reviewer_instructions"] + "\n").encode("utf-8")),
        *schema_members(doc["review_id"], doc["project_id"], next_round),
    ]
    members.append(("manifest.json", dump_json(manifest("verification_response", members))))
    return write_zip(members)
