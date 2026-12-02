"""Analytical cases: named, versioned reference sets with provenance (see :mod:`app.models.cases`).

Tables (project DB, migration v15): ``analysis_cases`` (header: name, description, archived, latest version) and
``case_versions`` (append-only: a version can never be changed or removed). A case is archived, never deleted, so
its history stays complete; deleting the project removes everything.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.models.cases import (CASE_ID_PATTERN, Case, CaseCreate, CaseDetail, CaseRef, CaseRefIn, CaseUpdate,
                              CaseVersion, CaseVersionCreate, CaseVersionSummary, ResolvedRef)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.fingerprints import canonical_hash, lookup
from app.storage.projects import ProjectService
from app.storage.timeutil import from_db, to_db, utcnow

_CASE_RE = re.compile(CASE_ID_PATTERN.strip("^$"))


def _case(row: sqlite3.Row) -> Case:
    return Case(id=row["id"], name=row["name"], description=row["description"], created_at=from_db(row["created_at"]),
                updated_at=from_db(row["updated_at"]), latest_version=row["latest_version"],
                archived=bool(row["archived"]))


def _version(row: sqlite3.Row) -> CaseVersion:
    return CaseVersion(id=row["id"], case_id=row["case_id"], version=row["version"], parent_id=row["parent_id"],
                       created_at=from_db(row["created_at"]), note=row["note"], content_hash=row["content_hash"],
                       refs=[CaseRef(**r) for r in json.loads(row["record"])["refs"]])


class CaseService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, audit: AuditService) -> None:
        self._dbs = databases
        self._projects = projects
        self._audit = audit

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _pin(conn: sqlite3.Connection, refs: list[CaseRefIn]) -> list[CaseRef]:
        out: list[CaseRef] = []
        seen: set[tuple[str, str, str | None]] = set()
        for r in refs:
            if (r.kind == "table") != (r.table_id is not None):
                raise ValidationFailed("table_id is required for 'table' references and only for them",
                                       code="case_ref_invalid")
            k = (r.kind, r.ref, r.table_id)
            if k in seen:
                raise ValidationFailed(f"Duplicate reference {r.kind} {r.ref}", code="case_ref_duplicate")
            seen.add(k)
            found = lookup(conn, r.kind, r.ref, r.table_id)
            if found is None:
                raise ValidationFailed(f"{r.kind} {r.ref} does not exist in this project", code="case_ref_not_found")
            out.append(CaseRef(**r.model_dump(), label=found[0], fingerprint=found[1]))
        return out

    def _row(self, conn: sqlite3.Connection, case_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM analysis_cases WHERE id = ?", (case_id,)).fetchone() \
            if _CASE_RE.fullmatch(case_id) else None
        if row is None:
            raise NotFoundError("Case not found")
        return row

    @staticmethod
    def _insert_version(conn: sqlite3.Connection, case_id: str, version: int, parent: str | None, note: str,
                        refs: list[CaseRef], now: str) -> str:
        items = [r.model_dump(mode="json") for r in refs]
        vid = "csv_" + secrets.token_hex(8)
        conn.execute("INSERT INTO case_versions (id, case_id, version, parent_id, created_at, note, content_hash, "
                     "record) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (vid, case_id, version, parent, now, note, canonical_hash(items), json.dumps({"refs": items})))
        return vid

    # ------------------------------------------------------------- API
    def list(self, project_id: str, *, include_archived: bool = False) -> list[Case]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT * FROM analysis_cases ORDER BY updated_at DESC").fetchall()
        return [_case(r) for r in rows if include_archived or not r["archived"]]

    def create(self, project_id: str, body: CaseCreate) -> CaseDetail:
        self._projects.get(project_id)
        cid = "cas_" + secrets.token_hex(8)
        now = to_db(utcnow())
        with self._dbs.connect(project_id) as conn:
            refs = self._pin(conn, body.refs)
            conn.execute("INSERT INTO analysis_cases (id, name, description, created_at, updated_at, latest_version, "
                         "archived) VALUES (?, ?, ?, ?, ?, 1, 0)", (cid, body.name, body.description, now, now))
            self._insert_version(conn, cid, 1, None, body.note, refs, now)
            conn.commit()
        self._audit.record_audit(project_id, "user", "case.created", target=cid, details={"refs": len(refs)})
        return self.get(project_id, cid)

    def update(self, project_id: str, case_id: str, body: CaseUpdate) -> Case:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            cur = self._row(conn, case_id)
            conn.execute("UPDATE analysis_cases SET name = ?, description = ?, archived = ?, updated_at = ? WHERE id = ?",
                         (body.name or cur["name"],
                          cur["description"] if body.description is None else body.description,
                          int(cur["archived"] if body.archived is None else body.archived), to_db(utcnow()), case_id))
            conn.commit()
            row = self._row(conn, case_id)
        self._audit.record_audit(project_id, "user", "case.updated", target=case_id,
                                 details=body.model_dump(exclude_none=True))
        return _case(row)

    def add_version(self, project_id: str, case_id: str, body: CaseVersionCreate) -> CaseDetail:
        self._projects.get(project_id)
        now = to_db(utcnow())
        with self._dbs.connect(project_id) as conn:
            cur = self._row(conn, case_id)
            if body.expected_version is not None and body.expected_version != cur["latest_version"]:
                raise ConflictError(f"The case is at version {cur['latest_version']}", code="case_conflict")
            parent = conn.execute("SELECT id FROM case_versions WHERE case_id = ? AND version = ?",
                                  (case_id, cur["latest_version"])).fetchone()
            refs = self._pin(conn, body.refs)
            version = cur["latest_version"] + 1
            try:
                self._insert_version(conn, case_id, version, parent["id"] if parent else None, body.note, refs, now)
            except sqlite3.IntegrityError as exc:  # a concurrent writer took this version number
                raise ConflictError("The case was changed concurrently", code="case_conflict") from exc
            conn.execute("UPDATE analysis_cases SET latest_version = ?, updated_at = ? WHERE id = ?",
                         (version, now, case_id))
            conn.commit()
        self._audit.record_audit(project_id, "user", "case.versioned", target=case_id,
                                 details={"version": version, "refs": len(refs)})
        return self.get(project_id, case_id)

    def get(self, project_id: str, case_id: str, version: int | None = None) -> CaseDetail:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            case = _case(self._row(conn, case_id))
            rows = conn.execute("SELECT * FROM case_versions WHERE case_id = ? ORDER BY version DESC",
                                (case_id,)).fetchall()
            chosen = next((r for r in rows if r["version"] == (version or case.latest_version)), None)
            if chosen is None:
                raise NotFoundError("Case version not found")
            v = _version(chosen)
            resolved = []
            for r in v.refs:
                now = lookup(conn, r.kind, r.ref, r.table_id)
                if now is None:
                    resolved.append(ResolvedRef(ref=r, status="missing", current_label=None, current_fingerprint=None,
                                                explanation="The item no longer exists in this project."))
                elif now[1] != r.fingerprint:
                    resolved.append(ResolvedRef(
                        ref=r, status="changed", current_label=now[0], current_fingerprint=now[1],
                        explanation="The item's fingerprint differs from the one pinned in this version; analyses "
                                    "pinned with it may describe an earlier state. Pin a new version to accept it."))
                else:
                    resolved.append(ResolvedRef(ref=r, status="present", current_label=now[0],
                                                current_fingerprint=now[1], explanation="Unchanged since pinned."))
        counts = {s: sum(1 for x in resolved if x.status == s) for s in ("present", "changed", "missing")}
        return CaseDetail(case=case, version=v, resolved=resolved, counts=counts, versions=[
            CaseVersionSummary(id=r["id"], version=r["version"], parent_id=r["parent_id"],
                               created_at=from_db(r["created_at"]), note=r["note"], content_hash=r["content_hash"],
                               ref_count=len(json.loads(r["record"])["refs"])) for r in rows])
