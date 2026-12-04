"""WorkForge Review Protocol, import side: review import, findings, verification,
user decisions, verification-response export, review history and internal findings.

WorkForge never calls an AI service. The user hands a review package to a
reviewer manually and imports the reviewer's response file here. Everything in
that file is **untrusted data**: it is stored verbatim, never executed, never
rendered as markup by the backend and never applied automatically.

Import (``POST .../reviews/imports``)
-------------------------------------
* The granted file is read **once** with a capped read (20 MiB for .json/.md,
  50 MiB for .zip); that same buffer is hashed, parsed (``parse_review``) and
  stored at ``projects/<pid>/reviews/imports/<import_id>/original.<ext>``
  (server-chosen name, atomic write).
* Every rejection (file type, size, parse errors, ``already_imported``,
  ``project_mismatch``, ``review_link_required``) happens before anything is
  written, so a rejected attempt can be retried (e.g. with
  ``accept_project_mismatch``).
* Linkage: the import is linked to the ``review_package`` export of this project
  whose id equals the document's ``review_id``. The round is the linked export's
  round + 1, otherwise the highest round in the project + 1. The document's own
  ``round`` is never used (a differing value is recorded as a warning).
* Import never verifies anything: every finding starts ``PENDING``.
* ``markdown_only`` imports (a ``.md`` file) carry no findings. They must be
  attached to an earlier import (by its ``review_id``) or to an export id; they
  take the review id, round and protocol version of what they are attached to
  (``protocol_version`` is ``"none"`` when attached to an export directly) and
  ``reviewer_provider`` ``"unknown"``.

Verification
------------
Verification runs in jobs with a :class:`ProjectVerificationContext` (per-job
caches). Each run appends one ``verification_records`` row; nothing is ever
updated. When a verify request carries no method/parameters, the latest
``assign_method`` decision of the finding (if any) is used; otherwise the
reviewer's hint. ``file_hashes`` records the sha256 of every file the method
touched. A file whose hash differs from the linked export's ``source_hashes``
adds the limitation "Source file changed since export (...)"; a stored X-Ray
made from a different file version is not used and adds a limitation as well.

Decisions
---------
``accept`` / ``reject`` / ``defer`` / ``note`` / ``assign_method`` only record
the decision. ``override_status`` additionally appends a verification record
with ``decided_by='user'`` so the current status reflects the human decision
while the system records stay in the history. No decision changes rules, files
or models. The whole :class:`UserDecision` is stored as JSON in the
``user_decisions.decision`` column (the v5 schema has no separate payload
column).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from pydantic import Field

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.engines.cross_validation import CATALOGUE, CATALOGUE_BY_ID, verify
from app.engines.review_protocol.compare import ReviewComparison, compare_reviews
from app.engines.review_protocol.importer import ParsedReview, parse_review
from app.engines.review_protocol.package_builder import PackageContext, build_review_package
from app.engines.review_protocol.safe_json import truncate
from app.engines.review_protocol.verification_response import (
    build_verification_response,
    build_verification_zip,
    render_verification_markdown,
)
from app.engines.review_protocol.renderers import dump_json
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import ApiModel, Job
from app.models.reviews import (
    ExportFormat,
    ExportMode,
    Finding,
    RejectedFinding,
    ReviewExportRequest,
    ReviewImport,
    UserDecision,
    UserDecisionCreate,
    VerificationRecord,
    VerificationStatus,
    VerifyRequest,
)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.layout import DataLayout
from app.storage.projects import ProjectService
from app.storage.reviews_store import (
    EXPORTS_SUBDIR,
    FILE_EXTENSIONS,
    REVIEW_ID_RE,
    ReviewExportRecord,
    ReviewService,
    new_review_id,
)
from app.storage.timeutil import from_db, to_db, utcnow
from app.storage.verification_context import ProjectVerificationContext

VERIFY_JOB_KIND = "review.verify"
VERIFY_ALL_JOB_KIND = "review.verify_all"
VERIFICATION_RESPONSE_JOB_KIND = "review.verification_response"

REVIEW_FILE_EXTENSIONS = ("json", "zip", "md")
MAX_TEXT_REVIEW_BYTES = 20 * 1024 * 1024
MAX_ZIP_REVIEW_BYTES = 50 * 1024 * 1024
MAX_DECISION_PAYLOAD_BYTES = 100_000
MAX_SOURCE_WARNINGS = 200
MAX_ROUND = 1000
RAW_MEDIA_TYPES = {"json": "application/json", "md": "text/markdown; charset=utf-8", "zip": "application/zip"}

IMPORT_ID_RE = re.compile(r"imp_[0-9a-f]{16}")
FINDING_KEY_RE = re.compile(r"fnd_[0-9a-f]{16}")
IMPORTS_SUBDIR = ("reviews", "imports")

_IMPORT_COLUMNS = ("id, review_id, linked_export_id, round, reviewer_provider, reviewer, protocol_version,"
                   " imported_at, raw_sha256, raw_file_name, kind, finding_count, rejected, warnings,"
                   " ignored_members, project_mismatch_accepted, has_markdown, markdown_text")
_FINDING_SELECT = (
    "SELECT f.seq, f.id, f.import_id, f.finding_id, f.raw, f.normalized, f.category, f.severity,"
    " f.reviewer_provider, f.round,"
    " (SELECT v.id FROM verification_records v WHERE v.finding_key = f.id ORDER BY v.seq DESC LIMIT 1) AS ver_id,"
    " (SELECT v.status FROM verification_records v WHERE v.finding_key = f.id ORDER BY v.seq DESC LIMIT 1)"
    " AS ver_status FROM review_findings f")


# ---------------------------------------------------------------- API models (import side)
class ReviewImportRequest(ApiModel):
    grant_id: str = Field(description="Grant of the reviewer's response file (.json, .zip or .md)")
    accept_project_mismatch: bool = Field(
        default=False, description="Import even though the document names another project and is not linked")
    attach_to_review_id: str | None = Field(
        default=None, max_length=128,
        description="Markdown-only files: review_id of an earlier import or id of an export in this project")


class IgnoredMember(TypedDict):
    """An archive member that was not imported, and why."""

    member: str
    reason: str


class ReviewImportDetail(ReviewImport):
    kind: Literal["structured", "markdown_only"]
    linked_export_id: str | None = None
    markdown_text: str | None = Field(default=None, description="Reviewer's markdown report, verbatim (plain text)")
    ignored_members: list[IgnoredMember] = Field(default_factory=list)


class ReviewRawContent(ApiModel):
    media_type: str
    text: str | None = Field(description="The original file as UTF-8 text; null for ZIP archives")
    size_bytes: int
    sha256: str


class FindingDetail(ApiModel):
    finding: Finding
    verifications: list[VerificationRecord] = Field(description="Oldest first")
    decisions: list[UserDecision] = Field(description="Oldest first")


class VerifyAllRequest(ApiModel):
    only_pending: bool = True


class VerificationResponseRequest(ApiModel):
    format: ExportFormat = ExportFormat.zip
    finding_keys: list[str] = Field(
        default_factory=list, max_length=50_000,
        description="Findings to include; empty = every finding of the import with at least one verification")


class ReviewHistoryEvent(ApiModel):
    type: Literal["export", "import", "verification", "decision", "verification_response"]
    id: str
    round: int | None
    created_at: datetime
    summary: dict[str, Any] = Field(default_factory=dict)


class InternalFinding(ApiModel):
    finding_id: str
    engine: str
    category: str
    severity: str
    finding_class: str
    location: dict[str, Any] = Field(default_factory=dict)
    claim: str
    evidence: list[Any] = Field(default_factory=list)
    method: str | None = None
    source_id: str | None = None


# ---------------------------------------------------------------- helpers
def reference_warnings(parsed: ParsedReview, index: dict[str, Any], export_id: str) -> list[str]:
    """Warnings for identifiers a response cites that are not in the linked package.

    Checked: ``related_finding_ids`` (WorkForge ``WF-`` ids against the package's findings, other ids against
    the response's own findings) and, in ``suggested_verification.parameters``, scheduling model ids, their
    fingerprints and the employee and shift ids in proposed changes. ``index`` is empty for packages exported
    before these identifiers were recorded; nothing is checked then.
    """
    if not index:
        return []
    package_ids = set(index.get("finding_ids", []))
    models: dict[str, Any] = index.get("schedule_models", {})
    own = {str(vf.normalized.get("finding_id")) for vf in parsed.findings}
    out: list[str] = []
    for vf in parsed.findings:
        n = vf.normalized
        fid = truncate(n.get("finding_id"), 128)
        for rid in n.get("related_finding_ids") or []:
            r = str(rid)
            if r.startswith("WF-") and r not in package_ids:
                out.append(f"Finding {fid} cites WorkForge finding {truncate(r, 128)}, which is not in export {export_id}")
            elif not r.startswith("WF-") and r not in own:
                out.append(f"Finding {fid} cites finding {truncate(r, 128)}, which is neither in this response nor a "
                           "WorkForge finding id")
        sv = n.get("suggested_verification")
        params = sv.get("parameters") if isinstance(sv, dict) else None
        method = sv.get("method") if isinstance(sv, dict) else None
        if method == "result_metric_check" and isinstance(params, dict) and "result_ids" in index:
            rid = str(params.get("result_id"))
            if rid not in set(index.get("result_ids", [])):
                out.append(f"Finding {fid} checks result {truncate(rid, 128)}, which is not in export {export_id}")
            continue
        if method == "optimization_scenario" and isinstance(params, dict):
            opt = index.get("optimization_models", {})
            mid = str(params.get("model_id"))
            if mid not in opt:
                out.append(f"Finding {fid} proposes a scenario for optimization model {truncate(mid, 128)}, which is "
                           f"not in export {export_id}")
            else:
                fp = params.get("model_fingerprint")
                if isinstance(fp, str) and fp and fp.lower() != opt[mid].get("fingerprint"):
                    out.append(f"Finding {fid}: model_fingerprint does not match model {mid} in export {export_id}")
            continue
        if not isinstance(params, dict) or "model_id" not in params:
            continue
        mid = str(params.get("model_id"))
        model = models.get(mid)
        if model is None:
            out.append(f"Finding {fid} proposes a scenario for scheduling model {truncate(mid, 128)}, which is not in "
                       f"export {export_id}")
            continue
        fp = params.get("problem_fingerprint")
        if isinstance(fp, str) and fp and fp.lower() != model.get("fingerprint"):
            out.append(f"Finding {fid}: problem_fingerprint does not match model {mid} in export {export_id}")
        emp, shifts = set(model.get("employees", [])), set(model.get("shifts", []))
        changes = params.get("changes")
        for i, ch in enumerate(changes if isinstance(changes, list) else []):
            if not isinstance(ch, dict):
                continue
            e = ch.get("employee_id")
            if e is not None and str(e) not in emp:
                out.append(f"Finding {fid}: change {i} names employee {truncate(e, 128)}, who is not in model {mid}")
            sh = ch.get("shift_id")
            if sh is not None and str(sh) not in shifts:
                out.append(f"Finding {fid}: change {i} names shift {truncate(sh, 128)}, which is not in model {mid}")
    if len(out) > MAX_SOURCE_WARNINGS:
        out = out[:MAX_SOURCE_WARNINGS] + [f"{len(out) - MAX_SOURCE_WARNINGS} further reference warnings omitted"]
    return out


def _hex_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def _import_not_found() -> NotFoundError:
    return NotFoundError("Review import not found", code="import_not_found")


def _finding_not_found() -> NotFoundError:
    return NotFoundError("Finding not found", code="finding_not_found")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    try:
        with open(tmp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def finding_from_row(row: sqlite3.Row) -> Finding:
    """The :class:`Finding` passed to the Cross-Validation Engine, built from stored rows only."""
    n = json.loads(row["normalized"])
    raw = json.loads(row["raw"])
    sv = n.get("suggested_verification")
    method: str | None = None
    params: dict[str, Any] = {}
    if isinstance(sv, dict):
        m = sv.get("method")
        method = m if isinstance(m, str) and m else None
        p = sv.get("parameters")
        params = p if isinstance(p, dict) else {}
    elif isinstance(sv, str) and sv.strip() in CATALOGUE_BY_ID:
        # A bare string is a free-text hint; it counts as a method only when it is exactly a catalogue id.
        method = sv.strip()
    status = row["ver_status"] if row["ver_status"] else VerificationStatus.PENDING
    loc = n.get("location")
    ev = n.get("evidence")
    return Finding(
        id=row["id"], import_id=row["import_id"], finding_id=row["finding_id"], origin="external",
        reviewer_provider=row["reviewer_provider"], round=row["round"],
        category=n.get("category"), severity=n.get("severity"), finding_type=n.get("finding_type"),
        confidence=n.get("confidence"), claim=n["claim"], location=loc if isinstance(loc, dict) else {},
        evidence=ev if isinstance(ev, list) else [], reasoning=n.get("reasoning"), suggested_method=method,
        suggested_parameters=params, requires_human_review=n.get("requires_human_review"),
        independently_verifiable=n.get("independently_verifiable"), raw=raw,
        current_status=VerificationStatus(status), latest_verification_id=row["ver_id"])


def _import_from_row(project_id: str, row: sqlite3.Row) -> ReviewImportDetail:
    return ReviewImportDetail(
        import_id=row["id"], project_id=project_id, review_id=row["review_id"],
        linked_export=row["linked_export_id"] is not None, reviewer_provider=row["reviewer_provider"],
        reviewer=json.loads(row["reviewer"]), round=row["round"], protocol_version=row["protocol_version"],
        imported_at=from_db(row["imported_at"]), raw_sha256=row["raw_sha256"], raw_file_name=row["raw_file_name"],
        finding_count=row["finding_count"],
        rejected_findings=[RejectedFinding(**r) for r in json.loads(row["rejected"])],
        warnings=json.loads(row["warnings"]), project_mismatch_accepted=bool(row["project_mismatch_accepted"]),
        has_markdown_report=bool(row["has_markdown"]), kind=row["kind"], linked_export_id=row["linked_export_id"],
        markdown_text=row["markdown_text"], ignored_members=json.loads(row["ignored_members"]))


# ---------------------------------------------------------------- service
class ReviewLoopService:
    def __init__(self, layout: DataLayout, databases: ProjectDatabases, projects: ProjectService,
                 grants: GrantService, audit: AuditService, jobs: JobRunner, reviews: ReviewService, *,
                 app_version: str) -> None:
        self._layout = layout
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._reviews = reviews
        self._app_version = app_version
        self._import_lock = threading.Lock()  # duplicate check, round numbering and insertion of imports

    # ============================================================= import
    def _read_grant(self, grant_id: str) -> tuple[bytes, str, str]:
        grant = self._grants.get(grant_id)
        ext = grant.extension.lower().lstrip(".")
        if ext not in REVIEW_FILE_EXTENSIONS:
            raise ValidationFailed("Review responses must be .json, .zip or .md files", code="unsupported_review_file",
                                   details={"extension": ext, "allowed": list(REVIEW_FILE_EXTENSIONS)})
        cap = MAX_ZIP_REVIEW_BYTES if ext == "zip" else MAX_TEXT_REVIEW_BYTES
        path = self._grants.resolve_grant(grant_id)
        with open(path, "rb") as fh:
            data = fh.read(cap + 1)
        if len(data) > cap:
            raise ValidationFailed("The review file is too large", code="payload_too_large",
                                   details={"max_bytes": cap})
        return data, ext, grant.name

    def import_review(self, project_id: str, request: ReviewImportRequest) -> ReviewImportDetail:
        self._projects.get(project_id)
        data, ext, name = self._read_grant(request.grant_id)
        sha = hashlib.sha256(data).hexdigest()
        parsed = parse_review(data, f"review.{ext}")
        if parsed.raw_sha256 != sha:  # pragma: no cover - same buffer
            raise RuntimeError("hash mismatch")
        with self._import_lock:
            with self._dbs.connect(project_id) as conn:
                dup = conn.execute("SELECT id FROM review_imports WHERE raw_sha256 = ?", (sha,)).fetchone()
                if dup is not None:
                    raise ConflictError("This review file has already been imported into the project",
                                        code="already_imported", details={"import_id": dup["id"]})
                if parsed.kind == "markdown_only":
                    plan = self._plan_markdown(conn, request, parsed)
                else:
                    plan = self._plan_structured(conn, project_id, request, parsed)
            return self._store_import(project_id, parsed, plan, data, ext, name)

    def _exports(self, conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
        return {r["id"]: r for r in conn.execute(
            "SELECT id, document_type, round, related_import_id, source_file_ids, source_hashes"
            " FROM review_exports").fetchall()}

    @staticmethod
    def _max_round(conn: sqlite3.Connection) -> int:
        a = conn.execute("SELECT MAX(round) FROM review_exports").fetchone()[0] or 0
        b = conn.execute("SELECT MAX(round) FROM review_imports").fetchone()[0] or 0
        return int(max(a, b))

    def _plan_structured(self, conn: sqlite3.Connection, project_id: str, request: ReviewImportRequest,
                         parsed: ParsedReview) -> dict[str, Any]:
        warnings = list(parsed.warnings)
        review_id = str(parsed.review_id)
        linked = conn.execute("SELECT id, round, source_file_ids, source_hashes, reference_index FROM review_exports"
                              " WHERE id = ? AND document_type = 'review_package'", (review_id,)).fetchone()
        mismatch = parsed.project_id != project_id
        accepted = False
        if mismatch and linked is None:
            if not request.accept_project_mismatch:
                raise ConflictError("The review names another project and does not match an export of this "
                                    "project", code="project_mismatch",
                                    details={"document_project_id": parsed.project_id, "review_id": review_id})
            accepted = True
            warnings.append(f"Project mismatch accepted by the user: the document names project "
                            f"{truncate(parsed.project_id, 128)!r}")
        elif mismatch:
            warnings.append(f"The document names project {truncate(parsed.project_id, 128)!r}, but its review_id "
                            f"matches export {review_id} of this project")
        round_ = int(linked["round"]) + 1 if linked is not None else self._max_round(conn) + 1
        round_ = min(round_, MAX_ROUND)
        if parsed.round is not None and parsed.round != round_:
            warnings.append(f"The document states round {parsed.round}; WorkForge recorded round {round_}")
        if request.attach_to_review_id:
            warnings.append("attach_to_review_id is ignored for structured reviews")
        warnings += self._source_warnings(conn, parsed, linked)
        if linked is not None:
            warnings += reference_warnings(parsed, json.loads(linked["reference_index"]), linked["id"])
        return {"review_id": review_id, "linked_export_id": linked["id"] if linked is not None else None,
                "round": round_, "warnings": warnings, "mismatch_accepted": accepted,
                "provider": str(parsed.reviewer.get("provider", "unknown")),
                "reviewer": parsed.reviewer, "protocol_version": str(parsed.protocol_version)}

    @staticmethod
    def _source_warnings(conn: sqlite3.Connection, parsed: ParsedReview, linked: sqlite3.Row | None) -> list[str]:
        files = conn.execute("SELECT id, name, sha256 FROM project_files").fetchall()
        names_by_id = {r["id"]: r["name"] for r in files}
        if linked is not None:
            ids = set(json.loads(linked["source_file_ids"]))
            hashes: dict[str, str] = json.loads(linked["source_hashes"])
            names = {names_by_id[i] for i in ids if i in names_by_id}
            scope = f"export {linked['id']}"
        else:
            ids = set(names_by_id)
            hashes = {r["id"]: r["sha256"] for r in files if r["sha256"]}
            names = set(names_by_id.values())
            scope = "the project's current files"
        out: list[str] = []
        for vf in parsed.findings:
            loc = vf.normalized.get("location")
            if not isinstance(loc, dict):
                continue
            fid = truncate(vf.normalized.get("finding_id"), 128)
            sid, fname, sha = loc.get("source_id"), loc.get("file"), loc.get("sha256")
            if isinstance(sid, str) and sid and sid not in ids:
                out.append(f"Finding {fid} references unknown source {truncate(sid, 128)} (not in {scope})")
            if isinstance(fname, str) and fname and fname not in names:
                out.append(f"Finding {fid} references unknown file {truncate(fname, 260)!r} (not in {scope})")
            if isinstance(sha, str) and sha:
                expected = hashes.get(sid) if isinstance(sid, str) else None
                if expected is not None and expected != sha.lower():
                    out.append(f"Finding {fid}: sha256 {sha} does not match source {sid} in {scope} ({expected})")
                elif expected is None and sha.lower() not in set(hashes.values()):
                    out.append(f"Finding {fid}: sha256 {sha} does not match any source in {scope}")
        if len(out) > MAX_SOURCE_WARNINGS:
            out = out[:MAX_SOURCE_WARNINGS] + [f"{len(out) - MAX_SOURCE_WARNINGS} further source reference "
                                               "warnings omitted"]
        return out

    def _plan_markdown(self, conn: sqlite3.Connection, request: ReviewImportRequest,
                       parsed: ParsedReview) -> dict[str, Any]:
        target = request.attach_to_review_id
        missing = ValidationFailed("A markdown-only review must be attached to an earlier import (review_id) or an "
                                   "export of this project (attach_to_review_id)", code="review_link_required")
        if not target:
            raise missing
        imp = conn.execute("SELECT review_id, linked_export_id, round, protocol_version FROM review_imports"
                           " WHERE review_id = ? ORDER BY seq DESC LIMIT 1", (target,)).fetchone()
        if imp is not None:
            review_id, linked, round_, version = (imp["review_id"], imp["linked_export_id"], int(imp["round"]),
                                                  imp["protocol_version"])
        else:
            exp = conn.execute("SELECT id, document_type, round, related_import_id FROM review_exports WHERE id = ?",
                               (target,)).fetchone() if REVIEW_ID_RE.fullmatch(target) else None
            if exp is None:
                raise missing
            version = "none"
            if exp["document_type"] == "review_package":
                review_id, linked = exp["id"], exp["id"]
            else:
                rel = conn.execute("SELECT review_id, linked_export_id FROM review_imports WHERE id = ?",
                                   (exp["related_import_id"],)).fetchone()
                review_id = rel["review_id"] if rel is not None else exp["id"]
                linked = rel["linked_export_id"] if rel is not None else None
            round_ = min(int(exp["round"]) + 1, MAX_ROUND)
        warnings = list(parsed.warnings) + [f"Attached to {truncate(target, 128)}"]
        return {"review_id": review_id, "linked_export_id": linked, "round": round_, "warnings": warnings,
                "mismatch_accepted": False, "provider": "unknown", "reviewer": {}, "protocol_version": version}

    def _store_import(self, project_id: str, parsed: ParsedReview, plan: dict[str, Any], data: bytes, ext: str,
                      name: str) -> ReviewImportDetail:
        import_id = _hex_id("imp")
        now = utcnow()
        directory = self._layout.project_dir(project_id).joinpath(*IMPORTS_SUBDIR, import_id)
        path = directory / f"original.{ext}"
        _write_atomic(path, data)
        markdown = parsed.markdown_report
        try:
            with self._dbs.connect(project_id) as conn:
                with transaction(conn):
                    conn.execute(
                        f"INSERT INTO review_imports ({_IMPORT_COLUMNS}) VALUES"
                        " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (import_id, plan["review_id"], plan["linked_export_id"], plan["round"], plan["provider"],
                         _json(plan["reviewer"]), plan["protocol_version"], to_db(now), parsed.raw_sha256, name,
                         parsed.kind, len(parsed.findings), _json([r.model_dump() for r in parsed.rejected]),
                         _json(plan["warnings"]), _json(parsed.ignored_members), int(plan["mismatch_accepted"]),
                         int(markdown is not None), markdown))
                    for vf in parsed.findings:
                        n = vf.normalized
                        cat, sev = n.get("category"), n.get("severity")
                        conn.execute(
                            "INSERT INTO review_findings (id, import_id, finding_id, raw, normalized, category,"
                            " severity, reviewer_provider, round, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (_hex_id("fnd"), import_id, n["finding_id"], _json(vf.raw), _json(n),
                             cat if isinstance(cat, str) else None, sev if isinstance(sev, str) else None,
                             plan["provider"], plan["round"], to_db(now)))
        except sqlite3.IntegrityError as exc:
            path.unlink(missing_ok=True)
            _rmdir(directory)
            if "raw_sha256" in str(exc):
                raise ConflictError("This review file has already been imported into the project",
                                    code="already_imported") from None
            raise
        except BaseException:
            path.unlink(missing_ok=True)
            _rmdir(directory)
            raise
        self._audit.record_audit(
            project_id, "user", "review.imported", target=import_id,
            details={"import_id": import_id, "review_id": plan["review_id"], "provider": plan["provider"],
                     "kind": parsed.kind, "finding_count": len(parsed.findings),
                     "rejected_count": len(parsed.rejected), "warnings": len(plan["warnings"]),
                     "linked": plan["linked_export_id"] is not None, "linked_export_id": plan["linked_export_id"],
                     "mismatch_accepted": plan["mismatch_accepted"], "round": plan["round"],
                     "raw_sha256": parsed.raw_sha256})
        return self.get_import(project_id, import_id)

    # ------------------------------------------------------------- import queries
    def list_imports(self, project_id: str) -> list[ReviewImport]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute(f"SELECT {_IMPORT_COLUMNS} FROM review_imports ORDER BY seq DESC").fetchall()
        return [ReviewImport(**_import_from_row(project_id, r).model_dump(
            exclude={"kind", "linked_export_id", "markdown_text", "ignored_members"})) for r in rows]

    def _import_row(self, conn: sqlite3.Connection, import_id: str) -> sqlite3.Row:
        if not IMPORT_ID_RE.fullmatch(import_id):
            raise _import_not_found()
        row = conn.execute(f"SELECT {_IMPORT_COLUMNS} FROM review_imports WHERE id = ?", (import_id,)).fetchone()
        if row is None:
            raise _import_not_found()
        return row

    def get_import(self, project_id: str, import_id: str) -> ReviewImportDetail:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            return _import_from_row(project_id, self._import_row(conn, import_id))

    def import_raw(self, project_id: str, import_id: str) -> ReviewRawContent:
        imp = self.get_import(project_id, import_id)
        ext = Path(imp.raw_file_name).suffix.lower().lstrip(".")
        if ext not in REVIEW_FILE_EXTENSIONS:  # pragma: no cover - checked on import
            raise _import_not_found()
        path = self._layout.project_dir(project_id).joinpath(*IMPORTS_SUBDIR, imp.import_id, f"original.{ext}")
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise NotFoundError("The stored original of this import is missing", code="raw_file_missing") from None
        if hashlib.sha256(data).hexdigest() != imp.raw_sha256:
            raise ConflictError("The stored original was modified after import", code="raw_file_modified")
        text = None if ext == "zip" else data.decode("utf-8")
        return ReviewRawContent(media_type=RAW_MEDIA_TYPES[ext], text=text, size_bytes=len(data),
                                sha256=imp.raw_sha256)

    # ============================================================= findings
    def _finding_rows(self, conn: sqlite3.Connection, where: str = "", params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        return conn.execute(f"{_FINDING_SELECT} {where} ORDER BY f.seq", params).fetchall()

    def list_findings(self, project_id: str, *, status: VerificationStatus | None = None,
                      severity: str | None = None, category: str | None = None, provider: str | None = None,
                      round: int | None = None, import_id: str | None = None) -> list[Finding]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = self._finding_rows(conn)
        out = []
        for r in rows:
            f = finding_from_row(r)
            if ((status is not None and f.current_status != status) or (severity is not None and f.severity != severity)
                    or (category is not None and f.category != category)
                    or (provider is not None and f.reviewer_provider != provider)
                    or (round is not None and f.round != round) or (import_id is not None and f.import_id != import_id)):
                continue
            out.append(f)
        return out

    def compare_imports(self, project_id: str, import_a: str, import_b: str) -> ReviewComparison:
        """Pair the findings of two imported reviews (see :mod:`app.engines.review_protocol.compare`)."""
        if import_a == import_b:
            raise ValidationFailed("Choose two different reviews to compare", code="same_import")
        self.get_import(project_id, import_a)
        self.get_import(project_id, import_b)
        return compare_reviews(import_a, import_b, self.list_findings(project_id, import_id=import_a),
                               self.list_findings(project_id, import_id=import_b))

    def _finding(self, conn: sqlite3.Connection, finding_key: str) -> Finding:
        if not FINDING_KEY_RE.fullmatch(finding_key):
            raise _finding_not_found()
        rows = self._finding_rows(conn, "WHERE f.id = ?", (finding_key,))
        if not rows:
            raise _finding_not_found()
        return finding_from_row(rows[0])

    def get_finding(self, project_id: str, finding_key: str) -> FindingDetail:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            finding = self._finding(conn, finding_key)
            vers = conn.execute("SELECT record FROM verification_records WHERE finding_key = ? ORDER BY seq",
                                (finding_key,)).fetchall()
            decs = conn.execute("SELECT decision FROM user_decisions WHERE finding_key = ? ORDER BY seq",
                                (finding_key,)).fetchall()
        return FindingDetail(finding=finding,
                             verifications=[VerificationRecord.model_validate_json(v["record"]) for v in vers],
                             decisions=[UserDecision.model_validate_json(d["decision"]) for d in decs])

    # ============================================================= verification
    def _linked_export(self, project_id: str, import_id: str) -> ReviewExportRecord | None:
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT linked_export_id FROM review_imports WHERE id = ?", (import_id,)).fetchone()
        if row is None or row["linked_export_id"] is None:
            return None
        try:
            return self._reviews.get_export(project_id, row["linked_export_id"])
        except NotFoundError:
            return None

    @staticmethod
    def _assigned(conn: sqlite3.Connection, finding_key: str) -> tuple[str | None, dict[str, Any] | None] | None:
        rows = conn.execute("SELECT decision FROM user_decisions WHERE finding_key = ? ORDER BY seq DESC",
                            (finding_key,)).fetchall()
        for r in rows:
            d = UserDecision.model_validate_json(r["decision"])
            if d.decision == "assign_method":
                return d.payload.get("method_id"), d.payload.get("parameters")
        return None

    def start_verify(self, project_id: str, finding_key: str, request: VerifyRequest) -> Job:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            finding = self._finding(conn, finding_key)
        explicit = request.method_id is not None or request.parameters is not None
        if explicit:
            self._insert_decision(project_id, finding, UserDecisionCreate(
                decision="assign_method", payload={"method_id": request.method_id, "parameters": request.parameters}))

        def run(ctx: JobContext) -> dict[str, Any]:
            export = self._linked_export(project_id, finding.import_id)
            with ProjectVerificationContext(self._dbs, self._grants, project_id,
                                            cancel_check=ctx.check_cancelled) as vctx:
                ctx.report(0.0, f"Verifying {finding.finding_id}")
                record = self._verify_one(project_id, finding_key, vctx, export,
                                          override=(request.method_id, request.parameters) if explicit else None)
            ctx.report(1.0, "Done")
            return record.model_dump(mode="json")

        return self._jobs.submit(VERIFY_JOB_KIND, run, project_id=project_id)

    def start_verify_all(self, project_id: str, import_id: str, request: VerifyAllRequest) -> Job:
        self.get_import(project_id, import_id)

        def run(ctx: JobContext) -> dict[str, Any]:
            with self._dbs.connect(project_id) as conn:
                findings = [finding_from_row(r) for r in self._finding_rows(conn, "WHERE f.import_id = ?",
                                                                             (import_id,))]
            if request.only_pending:
                findings = [f for f in findings if f.current_status == VerificationStatus.PENDING]
            export = self._linked_export(project_id, import_id)
            by_status: dict[str, int] = {}
            with ProjectVerificationContext(self._dbs, self._grants, project_id,
                                            cancel_check=ctx.check_cancelled) as vctx:
                for i, f in enumerate(findings):
                    ctx.check_cancelled()
                    ctx.report(i / max(len(findings), 1), f"Verifying {f.finding_id}")
                    record = self._verify_one(project_id, f.id, vctx, export)
                    by_status[record.status.value] = by_status.get(record.status.value, 0) + 1
            ctx.report(1.0, "Done")
            return {"import_id": import_id, "verified": sum(by_status.values()), "by_status": by_status}

        return self._jobs.submit(VERIFY_ALL_JOB_KIND, run, project_id=project_id)

    def _verify_one(self, project_id: str, finding_key: str, vctx: ProjectVerificationContext,
                    export: ReviewExportRecord | None, *,
                    override: tuple[str | None, dict[str, Any] | None] | None = None) -> VerificationRecord:
        """Verify one finding and append its record. ``override`` = the method/parameters of the request
        that started the job; without it the latest ``assign_method`` decision (if any) applies."""
        with self._dbs.connect(project_id) as conn:
            finding = self._finding(conn, finding_key)
            assigned = override if override is not None else self._assigned(conn, finding_key)
        method_id, parameters = assigned if assigned is not None else (None, None)
        vctx.begin_finding()
        outcome = verify(finding, vctx, method_id=method_id, parameters=parameters)
        # verify() turns every exception (including JobCancelled raised inside file hashing or table
        # loading) into a NOT_VERIFIABLE outcome. A cancelled job must not leave a permanent record.
        vctx.check_cancelled()
        extra: list[str] = []
        for info in vctx.stale_xrays.values():
            extra.append(f"The stored Workbook X-Ray of {info['name']} ({info['xray_id']}) was made from a different "
                         f"version of the file (X-Ray sha256 {info['xray_sha256']}, current sha256 "
                         f"{info['current_sha256']}), so it was not used. Re-run Workbook X-Ray on {info['name']}.")
        file_hashes = {fid: h for fid, h in vctx.used_files.items() if h}
        if export is not None:
            for fid, current in sorted(file_hashes.items()):
                exported = export.source_hashes.get(fid)
                if exported is not None and exported != current:
                    extra.append(f"Source file changed since export (sha256 {exported} in export {export.review_id}, "
                                 f"{current} now): project file {fid}")
        limitations = outcome.limitations[: max(0, 100 - len(extra))] + extra[:100]
        data = outcome.model_dump(mode="python")
        data["limitations"] = limitations
        record = VerificationRecord(verification_id=_hex_id("ver"), finding_key=finding.id,
                                    finding_id=finding.finding_id, decided_by="system", created_at=utcnow(), **data)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                self._insert_record(conn, record, file_hashes)
        self._audit.record_audit(project_id, "system", "review.verified", target=finding.id,
                                 details={"finding_key": finding.id, "finding_id": finding.finding_id,
                                          "verification_id": record.verification_id, "status": record.status.value,
                                          "method": record.method_id, "file_hashes": file_hashes})
        return record

    @staticmethod
    def _insert_record(conn: sqlite3.Connection, record: VerificationRecord, file_hashes: dict[str, str]) -> None:
        conn.execute("INSERT INTO verification_records (id, finding_key, record, status, decided_by, file_hashes,"
                     " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (record.verification_id, record.finding_key, record.model_dump_json(), record.status.value,
                      record.decided_by, json.dumps(file_hashes, sort_keys=True), to_db(record.created_at)))

    # ============================================================= decisions
    @staticmethod
    def _validate_decision(data: UserDecisionCreate) -> None:
        try:
            size = len(_json(data.payload).encode("utf-8"))
        except ValueError:
            raise ValidationFailed("Decision payload must be valid JSON (no NaN/Infinity)",
                                   code="invalid_payload") from None
        if size > MAX_DECISION_PAYLOAD_BYTES:
            raise ValidationFailed("Decision payload is too large", code="payload_too_large",
                                   details={"max_bytes": MAX_DECISION_PAYLOAD_BYTES})
        if data.decision == "override_status":
            status = data.payload.get("status")
            allowed = [s.value for s in VerificationStatus if s != VerificationStatus.PENDING]
            if status not in allowed:
                raise ValidationFailed("override_status requires payload.status (a verification status other than "
                                       "PENDING)", code="invalid_status", details={"allowed": allowed})
            if not (data.note or "").strip():
                raise ValidationFailed("override_status requires a note explaining the decision", code="note_required")
        if data.decision == "assign_method":
            extra = set(data.payload) - {"method_id", "parameters"}
            mid, params = data.payload.get("method_id"), data.payload.get("parameters")
            if extra or not (mid is None or isinstance(mid, str)) or not (params is None or isinstance(params, dict)):
                raise ValidationFailed("assign_method payload must be {method_id: string|null, parameters: "
                                       "object|null}", code="invalid_payload")

    def create_decision(self, project_id: str, finding_key: str, data: UserDecisionCreate) -> UserDecision:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            finding = self._finding(conn, finding_key)
        return self._insert_decision(project_id, finding, data)

    def _insert_decision(self, project_id: str, finding: Finding, data: UserDecisionCreate) -> UserDecision:
        self._validate_decision(data)
        now = utcnow()
        decision = UserDecision(decision_id=_hex_id("dec"), finding_key=finding.id, decision=data.decision,
                                payload=dict(data.payload), note=data.note, created_at=now)
        override: VerificationRecord | None = None
        if data.decision == "override_status":
            override = VerificationRecord(
                verification_id=_hex_id("ver"), finding_key=finding.id, finding_id=finding.finding_id,
                method_id=None, method_version=None, parameters={}, tested_proposition=None,
                status=VerificationStatus(data.payload["status"]),
                status_reason="User override: " + str(data.note).strip(), evidence=[],
                calculation_details={"decision_id": decision.decision_id}, decided_by="user", created_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO user_decisions (id, finding_key, decision, created_at) VALUES (?, ?, ?, ?)",
                             (decision.decision_id, finding.id, decision.model_dump_json(), to_db(now)))
                if override is not None:
                    self._insert_record(conn, override, {})
        details: dict[str, Any] = {"finding_key": finding.id, "finding_id": finding.finding_id,
                                   "decision_id": decision.decision_id, "decision": data.decision}
        if override is not None:
            details.update(status=override.status.value, verification_id=override.verification_id)
        if data.decision == "assign_method":
            details["method_id"] = data.payload.get("method_id")
        self._audit.record_audit(project_id, "user", "review.decision", target=finding.id, details=details)
        return decision

    # ============================================================= verification response
    def start_verification_response(self, project_id: str, import_id: str,
                                    request: VerificationResponseRequest) -> Job:
        imp = self.get_import(project_id, import_id)
        with self._dbs.connect(project_id) as conn:
            findings = {r["id"]: finding_from_row(r)
                        for r in self._finding_rows(conn, "WHERE f.import_id = ?", (import_id,))}
            keys = list(dict.fromkeys(request.finding_keys)) or [k for k, f in findings.items()
                                                                  if f.latest_verification_id]
            for k in keys:
                if k not in findings:
                    raise NotFoundError("Finding not found in this import", code="finding_not_found",
                                        details={"finding_key": truncate(k, 64)})
                if not findings[k].latest_verification_id:
                    raise ValidationFailed("The finding has not been verified yet", code="not_verified",
                                           details={"finding_key": k})
            if not keys:
                raise ValidationFailed("No finding of this import has been verified yet", code="nothing_to_export")
            items: list[tuple[Finding, VerificationRecord, dict[str, str]]] = []
            for k in keys:
                row = conn.execute("SELECT record, file_hashes FROM verification_records WHERE id = ?",
                                   (findings[k].latest_verification_id,)).fetchone()
                items.append((findings[k], VerificationRecord.model_validate_json(row["record"]),
                              json.loads(row["file_hashes"])))

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_verification_response(ctx, project_id, imp, request.format, items)

        return self._jobs.submit(VERIFICATION_RESPONSE_JOB_KIND, run, project_id=project_id)

    def _run_verification_response(self, ctx: JobContext, project_id: str, imp: ReviewImportDetail,
                                   fmt: ExportFormat,
                                   items: list[tuple[Finding, VerificationRecord, dict[str, str]]]) -> dict[str, Any]:
        ctx.report(0.1, "Building verification response")
        round_ = min(imp.round + 1, MAX_ROUND)
        now = utcnow()
        review_id = new_review_id("VRS", now)
        doc = build_verification_response(review_id=imp.review_id, project_id=project_id, round=round_,
                                          created_at=now, workforge_version=self._app_version,
                                          items=[(f, r) for f, r, _ in items], methods=list(CATALOGUE))
        ctx.check_cancelled()
        markdown = render_verification_markdown(doc)
        if fmt == ExportFormat.json:
            data = dump_json(doc)
        elif fmt == ExportFormat.markdown:
            data = markdown.encode("utf-8")
        else:
            data = build_verification_zip(doc, markdown)
        source_hashes: dict[str, str] = {}
        for _, _, hashes in items:
            source_hashes.update(hashes)
        counts: dict[str, int] = {}
        for _, r, _ in items:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1
        file_name = review_id + FILE_EXTENSIONS[fmt]
        sha = hashlib.sha256(data).hexdigest()
        record = ReviewExportRecord(
            review_id=review_id, project_id=project_id, round=round_, created_at=now, mode=ExportMode.findings_only,
            format=fmt, file_name=file_name, sha256=sha, size_bytes=len(data), document_type="verification_response",
            related_import_id=imp.import_id, source_file_ids=sorted(source_hashes),
            source_hashes=dict(sorted(source_hashes.items())),
            included=[f"{len(items)} WorkForge verification result(s) for review {imp.review_id} (import "
                      f"{imp.import_id}), each with the reviewer's original claim verbatim",
                      "Verification method catalogue, reviewer instructions and the response format"],
            excluded=["Original source files (never copied into the export)",
                      "Data extracts, workbook structure and formula inventory",
                      "Findings without a verification record"])
        exports_dir = self._layout.project_dir(project_id) / EXPORTS_SUBDIR
        ctx.report(0.8, "Writing verification response")
        self._reviews._write_atomic(exports_dir, file_name, data)  # noqa: SLF001 - shared storage helper
        try:
            self._reviews._insert(record)  # noqa: SLF001
        except BaseException:
            (exports_dir / file_name).unlink(missing_ok=True)
            raise
        self._audit.record_audit(
            project_id, "user", "review.verification_exported", target=review_id,
            details={"export_id": review_id, "import_id": imp.import_id, "review_id": imp.review_id,
                     "round": round_, "format": fmt.value, "result_count": len(items), "by_status": counts,
                     "sha256": sha, "size_bytes": len(data), "file_name": file_name})
        ctx.report(1.0, "Done")
        return record.model_dump(mode="json")

    # ============================================================= history
    def history(self, project_id: str) -> list[ReviewHistoryEvent]:
        self._projects.get(project_id)
        events: list[tuple[datetime, int, int, ReviewHistoryEvent]] = []
        with self._dbs.connect(project_id) as conn:
            for r in conn.execute("SELECT seq, id, document_type, round, related_import_id, created_at, format,"
                                  " file_name, source_file_ids FROM review_exports").fetchall():
                vrs = r["document_type"] == "verification_response"
                ts = from_db(r["created_at"])
                events.append((ts, 4 if vrs else 0, r["seq"], ReviewHistoryEvent(
                    type="verification_response" if vrs else "export", id=r["id"], round=r["round"], created_at=ts,
                    summary={"file_name": r["file_name"], "format": r["format"],
                             "related_import_id": r["related_import_id"],
                             "source_count": len(json.loads(r["source_file_ids"]))})))
            for r in conn.execute("SELECT seq, id, review_id, linked_export_id, round, reviewer_provider, imported_at,"
                                  " kind, finding_count, rejected, warnings FROM review_imports").fetchall():
                ts = from_db(r["imported_at"])
                events.append((ts, 1, r["seq"], ReviewHistoryEvent(
                    type="import", id=r["id"], round=r["round"], created_at=ts,
                    summary={"review_id": r["review_id"], "linked_export_id": r["linked_export_id"],
                             "reviewer_provider": r["reviewer_provider"], "kind": r["kind"],
                             "finding_count": r["finding_count"], "rejected_count": len(json.loads(r["rejected"])),
                             "warning_count": len(json.loads(r["warnings"]))})))
            for r in conn.execute("SELECT v.seq, v.id, v.finding_key, v.record, v.status, v.decided_by, v.created_at,"
                                  " f.finding_id, f.import_id, f.round FROM verification_records v"
                                  " JOIN review_findings f ON f.id = v.finding_key").fetchall():
                ts = from_db(r["created_at"])
                method = json.loads(r["record"]).get("method_id")
                events.append((ts, 3, r["seq"], ReviewHistoryEvent(
                    type="verification", id=r["id"], round=r["round"], created_at=ts,
                    summary={"finding_key": r["finding_key"], "finding_id": r["finding_id"],
                             "import_id": r["import_id"], "status": r["status"], "method_id": method,
                             "decided_by": r["decided_by"]})))
            for r in conn.execute("SELECT d.seq, d.id, d.decision, d.created_at, f.finding_id, f.import_id, f.round"
                                  " FROM user_decisions d JOIN review_findings f ON f.id = d.finding_key").fetchall():
                d = UserDecision.model_validate_json(r["decision"])
                events.append((d.created_at, 2, r["seq"], ReviewHistoryEvent(
                    type="decision", id=r["id"], round=r["round"], created_at=d.created_at,
                    summary={"finding_key": d.finding_key, "finding_id": r["finding_id"],
                             "import_id": r["import_id"], "decision": d.decision, "payload": d.payload,
                             "note": d.note})))
        events.sort(key=lambda e: (e[0], e[1], e[2]))
        return [e[3] for e in events]

    # ============================================================= internal findings
    def internal_findings(self, project_id: str) -> list[InternalFinding]:
        """WorkForge's own current findings for every inspected project file (nothing is stored)."""
        project = self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM project_files WHERE id IN (SELECT DISTINCT file_id FROM file_inspections)"
                " ORDER BY seq").fetchall()]
            models = [r["id"] for r in conn.execute("SELECT id FROM schedule_models ORDER BY created_at, id"
                                                     ).fetchall()]
        if not ids and not models:
            return []
        request = ReviewExportRequest(mode=ExportMode.findings_only, project_file_ids=ids,
                                      schedule_model_ids=models[:50], user_confirmed_contents=True)
        plan = self._reviews._plan(project_id, request, require_confirmation=False)  # noqa: SLF001
        pctx = PackageContext(
            review_id="INTERNAL", project_id=project_id, project_name=project.name, round=1, created_at=utcnow(),
            workforge_version=self._app_version, mode=ExportMode.findings_only,
            sources=[ReviewService._source_entry(s) for s in plan.sources],  # noqa: SLF001
            inspections={s.file_id: s.inspection.inspection for s in plan.sources},
            xrays={s.file_id: s.xray.xray for s in plan.sources if s.xray is not None},
            quality_reports=[(s.file_id, q.report) for s in plan.sources for q in s.quality],
            rule_results=[r for s in plan.sources for r in s.rule_results], methods=list(CATALOGUE),
            included=list(plan.included), excluded=list(plan.excluded), schedules=list(plan.schedules))
        findings = build_review_package(pctx)["findings"]
        return [InternalFinding(**f, source_id=(f.get("location") or {}).get("source_id")) for f in findings]


def _rmdir(directory: Path) -> None:
    try:
        directory.rmdir()
    except OSError:
        pass
