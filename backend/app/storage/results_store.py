"""The results index: every analytical module stores its completed analyses here (see ``app.models.results``).

Rows are append-only. The envelope and the module's payload are stored as JSON. ``fingerprint_inputs``
gives modules one way to compute ``Provenance.input_fingerprint``.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.models.results import (AnalysisResult, AnalysisResultCreate, AnalysisResultSummary,
                                AnalysisResultWithPayload, RESULT_ID_PATTERN)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.timeutil import to_db, utcnow

RESULT_ID_RE = re.compile(RESULT_ID_PATTERN)
MAX_PAYLOAD_BYTES = 50 * 1024 * 1024
LIST_LIMIT = 500


def fingerprint_inputs(inputs: Any, parameters: Any, seed: int | None = None) -> str:
    """SHA-256 over a canonical JSON of inputs, parameters and seed (sorted keys, no whitespace)."""
    doc = {"inputs": inputs, "parameters": parameters, "seed": seed}
    text = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _not_found() -> NotFoundError:
    return NotFoundError("Result not found", code="result_not_found")


class ResultsService:
    def __init__(self, databases: ProjectDatabases, audit: AuditService) -> None:
        self._dbs = databases
        self._audit = audit

    def record(self, project_id: str, create: AnalysisResultCreate, payload: dict[str, Any] | None = None
               ) -> AnalysisResult:
        payload_json = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":"), default=str)
        if len(payload_json.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValidationFailed("The result payload is larger than 50 MB", code="result_too_large")
        now = utcnow()
        result = AnalysisResult(id=f"RES-{now:%Y%m%d}-{secrets.token_hex(6)}", project_id=project_id,
                                created_at=now, **create.model_dump())
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO analysis_results (id, module, kind, title, status, created_at, input_fingerprint, "
                    "envelope, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (result.id, result.module, result.kind, result.title, result.status.value, to_db(now),
                     result.provenance.input_fingerprint, result.model_dump_json(), payload_json))
        self._audit.record_audit(project_id, "user", "result.recorded", target=result.id,
                                 details={"module": result.module, "kind": result.kind, "status": result.status.value})
        return result

    def list(self, project_id: str, module: str | None = None, kind: str | None = None,
             limit: int = LIST_LIMIT) -> list[AnalysisResultSummary]:
        sql, args = "SELECT envelope FROM analysis_results", []
        where = []
        if module:
            where.append("module = ?")
            args.append(module)
        if kind:
            where.append("kind = ?")
            args.append(kind)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY seq DESC LIMIT ?"
        args.append(max(1, min(limit, LIST_LIMIT)))
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute(sql, args).fetchall()
        out = []
        for r in rows:
            res = AnalysisResult.model_validate_json(r["envelope"])
            out.append(AnalysisResultSummary(
                id=res.id, module=res.module, kind=res.kind, title=res.title, status=res.status, quality=res.quality,
                created_at=res.created_at, input_fingerprint=res.provenance.input_fingerprint,
                metric_count=len(res.metrics), finding_count=len(res.findings)))
        return out

    def get(self, project_id: str, result_id: str) -> AnalysisResultWithPayload:
        if not RESULT_ID_RE.fullmatch(result_id):
            raise _not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT envelope, payload FROM analysis_results WHERE id = ?", (result_id,)).fetchone()
        if row is None:
            raise _not_found()
        return AnalysisResultWithPayload(result=AnalysisResult.model_validate_json(row["envelope"]),
                                         payload=json.loads(row["payload"]))

    def get_result(self, project_id: str, result_id: str) -> AnalysisResult:
        return self.get(project_id, result_id).result
