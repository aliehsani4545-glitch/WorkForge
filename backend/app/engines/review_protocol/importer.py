"""Import an external reviewer's response (WRP ``review_response``).

All content is untrusted data. Nothing is executed, evaluated, rendered or
auto-applied: strings are kept exactly as received. Validation is layered:

1. transport: size, encoding, JSON well-formedness (``safe_json``) or ZIP safety
   (``zip_reader``);
2. envelope: protocol, version, document type, then the envelope schema with
   ``findings`` (and ``verification_feedback``) blanked out;
3. per finding: case normalisation of the closed vocabularies, schema
   validation, duplicate IDs. Invalid findings are rejected individually, so
   valid ones survive.

Markdown files are accepted as unstructured supporting material only. They are
never interpreted as structured findings.
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal, NamedTuple

from jsonschema import Draft202012Validator

from app.core.errors import ValidationFailed
from app.engines.review_protocol import schemas
from app.engines.review_protocol.safe_json import (
    DEFAULT_MAX_BYTES,
    decode_utf8,
    parse_untrusted_json,
    truncate,
)
from app.engines.review_protocol.zip_reader import read_review_zip
from app.models.reviews import RejectedFinding

MAX_SCHEMA_ERRORS = 50
MAX_UNKNOWN_NAMES = 20
MAX_WARNINGS = 1000
MAX_FINDINGS = 5000
_NORMALISED_FIELDS = {
    "severity": ("critical", "high", "medium", "low", "info"),
    "confidence": ("high", "medium", "low"),
}
_AGREEMENTS = ("agree", "disagree", "partially_agree", "no_opinion")
EXAMPLE_MARKER = "x_workforge_example"
# Members of WorkForge's own exports. They are never review-document candidates, so re-importing an
# export (or a reviewer's zip that still contains its members) cannot smuggle in the bundled example.
EXPORT_MEMBER_NAMES = frozenset({"review_package.json", "manifest.json", "verification_response.json"})


class ValidFinding(NamedTuple):
    index: int
    normalized: dict[str, Any]
    raw: dict[str, Any]


@dataclass
class ParsedReview:
    kind: Literal["structured", "markdown_only"]
    raw_sha256: str
    file_name: str
    protocol_version: str | None = None
    review_id: str | None = None
    project_id: str | None = None
    round: int | None = None
    reviewer: dict[str, Any] = field(default_factory=dict)
    summary: str | None = None
    findings: list[ValidFinding] = field(default_factory=list)
    rejected: list[RejectedFinding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    markdown_report: str | None = None
    markdown_members: dict[str, str] = field(default_factory=dict)
    verification_feedback: list[dict[str, Any]] = field(default_factory=list)
    document: dict[str, Any] | None = None
    source_member: str | None = None
    ignored_members: list[dict[str, str]] = field(default_factory=list)


class _Warnings:
    def __init__(self) -> None:
        self.items: list[str] = []
        self.dropped = 0

    def add(self, text: str) -> None:
        if len(self.items) < MAX_WARNINGS:
            self.items.append(text)
        else:
            self.dropped += 1

    def finish(self) -> list[str]:
        if self.dropped:
            return [*self.items, f"{self.dropped} further warnings omitted"]
        return self.items


@lru_cache(maxsize=4)
def _finding_validator(version: str) -> Draft202012Validator:
    return schemas.finding_validator(version)


@lru_cache(maxsize=4)
def _envelope_validator(version: str) -> Draft202012Validator:
    return schemas.validator("review_response", version)


@lru_cache(maxsize=4)
def _declared(version: str) -> tuple[frozenset[str], frozenset[str]]:
    schema = schemas.load_schema("review_response", version)
    return frozenset(schema["properties"]), frozenset(schema["$defs"]["finding"]["properties"])


def _path(parts: Any) -> str:
    return "/" + "/".join(str(p) for p in parts) if parts else "/"


def _error_list(validator: Draft202012Validator, instance: Any) -> list[dict[str, str]]:
    errors = sorted(validator.iter_errors(instance), key=lambda e: (_path(e.absolute_path), e.message))
    return [{"path": truncate(_path(e.absolute_path)), "message": truncate(e.message)}
            for e in errors[:MAX_SCHEMA_ERRORS]]


def _is_example(doc: Any) -> bool:
    return isinstance(doc, dict) and doc.get(EXAMPLE_MARKER) is True


def _export_member_reason(name: str) -> str | None:
    parts = name.split("/")
    if any(p.lower() == "schemas" for p in parts[:-1]):
        return "schema/example member of a WorkForge export (schemas/)"
    if parts[-1].lower() in EXPORT_MEMBER_NAMES:
        return "member of a WorkForge export package"
    return None


def _looks_like_review(doc: Any) -> bool:
    return (isinstance(doc, dict) and doc.get("protocol") == "WRP"
            and doc.get("document_type", "review_response") == "review_response")


def _unknown(names: set[str]) -> str:
    ordered = sorted(names)
    shown = ", ".join(truncate(n, 64) for n in ordered[:MAX_UNKNOWN_NAMES])
    more = f" (+{len(ordered) - MAX_UNKNOWN_NAMES} more)" if len(ordered) > MAX_UNKNOWN_NAMES else ""
    return shown + more


# ---------------------------------------------------------------- entry point
def parse_review(raw: bytes, filename: str) -> ParsedReview:
    raw = bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    lower = (filename or "").lower()

    if lower.endswith(".md"):
        if len(raw) > DEFAULT_MAX_BYTES:
            raise ValidationFailed("File is too large", code="payload_too_large",
                                   details={"size_bytes": len(raw), "max_bytes": DEFAULT_MAX_BYTES})
        text = decode_utf8(raw)
        return ParsedReview(kind="markdown_only", raw_sha256=sha, file_name=filename, markdown_report=text,
                            warnings=["Markdown-only file: kept as unstructured supporting material; "
                                      "no structured findings were imported"])

    if lower.endswith(".zip"):
        contents = read_review_zip(raw)
        candidates: list[tuple[str, dict[str, Any]]] = []
        parse_errors: list[tuple[str, ValidationFailed]] = []
        ignored: list[dict[str, str]] = [{"member": n, "reason": "not an allowlisted .json/.md member at depth <= 2"}
                                         for n in contents.ignored]
        examples: list[str] = []
        for name in sorted(contents.json_documents):
            reason = _export_member_reason(name)
            if reason:
                ignored.append({"member": name, "reason": reason})
                continue
            try:
                doc = parse_untrusted_json(contents.json_documents[name])
            except ValidationFailed as exc:
                parse_errors.append((name, exc))
                ignored.append({"member": name, "reason": f"unparseable: {exc.code}"})
                continue
            if _is_example(doc):
                examples.append(name)
                ignored.append({"member": name, "reason": "WorkForge example document, not a review"})
                continue
            if _looks_like_review(doc):
                candidates.append((name, doc))
        if not candidates:
            if examples:
                raise ValidationFailed("Archive contains only the WorkForge example response, not a review",
                                       code="example_document_not_a_review",
                                       details={"members": [truncate(n) for n in examples]})
            if parse_errors:
                name, exc = parse_errors[0]
                raise ValidationFailed(f"{exc.message} (archive member {truncate(name, 100)})", code=exc.code,
                                       details={"member": truncate(name), "error": exc.details})
            raise ValidationFailed("Archive contains no WRP review_response document", code="no_review_document",
                                   details={"json_members": [truncate(n) for n in sorted(contents.json_documents)],
                                            "ignored": [{"member": truncate(i["member"]), "reason": i["reason"]}
                                                        for i in ignored[:50]]})
        if len(candidates) > 1:
            raise ValidationFailed("Archive contains several review_response documents", code="ambiguous_review_documents",
                                   details={"members": [truncate(n) for n, _ in candidates]})
        member, doc = candidates[0]
        parsed = _parse_document(doc, sha, filename)
        parsed.source_member = member
        parsed.ignored_members = ignored
        parsed.markdown_members = dict(sorted(contents.markdown.items()))
        if parsed.markdown_report is None and parsed.markdown_members:
            parsed.markdown_report = "\n\n---\n\n".join(parsed.markdown_members.values())
        if ignored:
            parsed.warnings.append(
                f"Archive members not used as the review document: {_unknown({i['member'] for i in ignored})}")
        return parsed

    if lower.endswith(".json"):
        doc = parse_untrusted_json(raw)
        return _parse_document(doc, sha, filename)

    raise ValidationFailed("Unsupported file type; expected .json, .zip or .md", code="unsupported_file_type",
                           details={"file_name": truncate(filename)})


# ---------------------------------------------------------------- document
def _parse_document(doc: Any, sha: str, filename: str) -> ParsedReview:
    if not isinstance(doc, dict):
        raise ValidationFailed("Review document must be a JSON object", code="schema_invalid",
                               details=[{"path": "/", "message": "expected a JSON object"}])
    if _is_example(doc):
        raise ValidationFailed("This is the WorkForge example response bundled with an export, not a review",
                               code="example_document_not_a_review", details={"marker": EXAMPLE_MARKER})
    protocol = doc.get("protocol")
    if protocol != "WRP":
        raise ValidationFailed("Not a WorkForge Review Protocol document", code="unsupported_protocol",
                               details={"found": truncate(repr(protocol))})
    version = doc.get("protocol_version")
    if not schemas.is_supported_version(version):
        raise ValidationFailed("Unsupported WRP protocol version", code="unsupported_version",
                               details={"found": truncate(repr(version) if not isinstance(version, str) else version),
                                        "supported": list(schemas.KNOWN_VERSIONS)})
    assert isinstance(version, str)
    if "document_type" in doc and doc["document_type"] != "review_response":
        raise ValidationFailed("Document is not a review_response", code="wrong_document_type",
                               details={"found": truncate(repr(doc["document_type"])),
                                        "expected": "review_response"})

    warnings = _Warnings()
    top_props, finding_props = _declared(version)

    # Envelope validation without the per-item arrays.
    envelope = dict(doc)  # shallow copy: the original document is never modified
    extra_errors: list[dict[str, str]] = []
    findings = doc.get("findings")
    if isinstance(findings, list):
        if len(findings) > MAX_FINDINGS:
            extra_errors.append({"path": "/findings", "message": f"more than {MAX_FINDINGS} findings"})
        envelope["findings"] = []
    feedback = doc.get("verification_feedback")
    if isinstance(feedback, list):
        if len(feedback) > MAX_FINDINGS:
            extra_errors.append({"path": "/verification_feedback",
                                 "message": f"more than {MAX_FINDINGS} entries"})
        envelope["verification_feedback"] = []
    errors = extra_errors + _error_list(_envelope_validator(version), envelope)
    if errors:
        raise ValidationFailed("Review document envelope is invalid", code="schema_invalid",
                               details=errors[:MAX_SCHEMA_ERRORS])
    assert isinstance(findings, list)

    unknown_top = set(doc) - top_props
    if unknown_top:
        warnings.add(f"Unknown top-level properties preserved: {_unknown(unknown_top)}")

    valid, rejected = _parse_findings(findings, version, finding_props, warnings)
    fb = _parse_feedback(feedback if isinstance(feedback, list) else [], warnings)

    return ParsedReview(
        kind="structured",
        raw_sha256=sha,
        file_name=filename,
        protocol_version=version,
        review_id=doc["review_id"],
        project_id=doc["project_id"],
        round=doc.get("round"),
        reviewer=dict(doc["reviewer"]),
        summary=doc.get("summary"),
        findings=valid,
        rejected=rejected,
        warnings=warnings.finish(),
        markdown_report=doc.get("markdown_report"),
        verification_feedback=fb,
        document=doc,
    )


def _label(index: int, fid: Any) -> str:
    return f"Finding {truncate(fid, 64)}" if isinstance(fid, str) else f"Finding at index {index}"


def _parse_findings(findings: list[Any], version: str, finding_props: frozenset[str],
                    warnings: _Warnings) -> tuple[list[ValidFinding], list[RejectedFinding]]:
    validator = _finding_validator(version)

    id_counts: dict[str, int] = {}
    for item in findings:
        if isinstance(item, dict) and isinstance(item.get("finding_id"), str):
            fid = item["finding_id"]
            id_counts[fid] = id_counts.get(fid, 0) + 1
    duplicated = {fid for fid, n in id_counts.items() if n > 1}
    for fid in sorted(duplicated):
        warnings.add(f"Duplicate finding_id {truncate(fid, 64)!r} appears {id_counts[fid]} times; "
                     "all findings sharing it were rejected")

    valid: list[ValidFinding] = []
    rejected: list[RejectedFinding] = []
    unknown_names: set[str] = set()
    unknown_count = 0

    for index, item in enumerate(findings):
        if not isinstance(item, dict):
            rejected.append(RejectedFinding(index=index, finding_id=None,
                                            errors=["finding must be a JSON object"]))
            continue
        fid = item.get("finding_id")
        normalized = copy.deepcopy(item)
        for name, allowed in _NORMALISED_FIELDS.items():
            value = normalized.get(name)
            if isinstance(value, str) and value not in allowed and value.lower() in allowed:
                normalized[name] = value.lower()
                warnings.add(f"{_label(index, fid)}: {name} {truncate(value, 32)!r} normalised to "
                             f"{value.lower()!r} (original preserved)")

        errors = [truncate(f"{_path(e.absolute_path)}: {e.message}")
                  for e in sorted(validator.iter_errors(normalized),
                                  key=lambda e: (_path(e.absolute_path), e.message))][:MAX_SCHEMA_ERRORS]
        if isinstance(fid, str) and fid in duplicated:
            errors.append("duplicate finding_id")
        if errors:
            rejected.append(RejectedFinding(index=index, finding_id=truncate(fid) if isinstance(fid, str) else None,
                                            errors=errors))
            continue

        extra = set(item) - finding_props
        if extra:
            unknown_names |= extra
            unknown_count += 1
        valid.append(ValidFinding(index=index, normalized=normalized, raw=item))

    if unknown_names:
        warnings.add(f"Unknown finding properties preserved in {unknown_count} finding(s): {_unknown(unknown_names)}")
    return valid, rejected


def _parse_feedback(items: list[Any], warnings: _Warnings) -> list[dict[str, Any]]:
    """Loose validation: keep entries that identify a finding; flag anything odd."""
    kept: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not isinstance(item.get("finding_id"), str) or not item["finding_id"]:
            warnings.add(f"verification_feedback[{index}] ignored: must be an object with a finding_id string")
            continue
        entry = copy.deepcopy(item)
        agreement = entry.get("agreement")
        if agreement is not None:
            if isinstance(agreement, str) and agreement not in _AGREEMENTS and agreement.lower() in _AGREEMENTS:
                entry["agreement"] = agreement.lower()
                warnings.add(f"verification_feedback[{index}]: agreement {truncate(agreement, 32)!r} normalised")
            elif agreement not in _AGREEMENTS:
                warnings.add(f"verification_feedback[{index}]: unrecognised agreement value kept as-is")
        comment = entry.get("comment")
        if comment is not None and (not isinstance(comment, str) or len(comment) > 20000):
            warnings.add(f"verification_feedback[{index}]: comment is not a string of at most 20000 characters")
        kept.append(entry)
    return kept
