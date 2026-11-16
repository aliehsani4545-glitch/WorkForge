"""Rule Engine storage: project rules (user configuration) and rule runs (jobs).

Rules and runs live in the project's own database (``rules``, ``rule_runs``).
Both are stored whole as JSON (``Rule`` / ``RuleRun``); ordering and summary
columns are duplicated as real columns so listings never parse full records.

Security: rules are structured JSON validated by Pydantic and compiled by the
Rule Engine's whitelist compiler. Rule content is never evaluated as code and
only ever reaches SQLite as a bound parameter.

Design choices (documented for the frontend and the lead architect):

* **Validation on create/update** loads the bound table (and, for reference
  rules, the reference table) *in full*, synchronously, to obtain the exact
  schema the run will see (``load_table(...).df.schema``; ``max_rows`` would
  save nothing because the loader truncates after a full load). Loader errors
  propagate (e.g. 404 ``table_not_found``, 404 ``grant_file_missing``,
  422 ``unsupported_format``). Binding files must be attached to the project
  (404 otherwise). Schema/type errors -> 422 ``rule_invalid`` with
  ``details.errors``.
* **PATCH** merges the non-null fields of :class:`RuleUpdate` into the stored
  rule, re-validates the merged rule (Pydantic + schema) and increments
  ``version``. Exception: when the patch touches neither ``binding`` nor
  ``body`` and a bound file is no longer attached (or its file is gone), the
  schema check is skipped, so an orphaned rule can still be renamed, disabled
  or re-prioritised. A concurrent update between validation and write -> 409
  ``rule_conflict``.
* **Detach**: rules bound to a detached file are kept; they produce an error
  result (``table_not_available``) at run time. Deleting a rule is a hard
  delete; past runs keep their results.
* **Runs** snapshot the selected rules at submission. In the job, each needed
  ``(file_id, table_id)`` (bindings and reference bindings of enabled rules)
  is loaded once. A table whose file is detached, missing on disk or fails to
  load is omitted, so the engine reports ``table_not_available`` for the rules
  that need it (listed in the audit event as ``tables_unavailable``).
  ``data_fingerprints`` maps each file that was loaded to its streaming
  SHA-256, computed immediately before loading.
* **Counters**: ``hard_violations`` = sum of ``violation_count`` over hard
  results; ``soft_penalty`` = sum of ``penalty``; ``rules_passed`` /
  ``rules_violated`` / ``rules_errored`` count results by status (skipped,
  i.e. disabled, rules count in none of them).
"""

from __future__ import annotations

import secrets
import sqlite3
from pathlib import Path
from typing import Any

import polars as pl
from pydantic import ValidationError

from app.core.errors import ConflictError, NotFoundError, ValidationFailed, WorkForgeError
from app.engines.datasets import load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.rule_engine import TEMPLATES, evaluate_rules, explain_rule, validate_rule
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.rules import (ReferenceRule, Rule, RuleCreate, RuleResult, RuleRun, RuleRunRequest,
                              RuleTemplate, RuleUpdate, TableBinding)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.timeutil import to_db, utcnow

RULES_RUN_JOB_KIND = "rules.run"
_CREATE_FIELDS = tuple(RuleCreate.model_fields)


def new_rule_id() -> str:
    return "rul_" + secrets.token_hex(8)


def new_run_id() -> str:
    return "run_" + secrets.token_hex(8)


def _rule_not_found() -> NotFoundError:
    return NotFoundError("Rule not found", code="rule_not_found")


def _run_not_found() -> NotFoundError:
    return NotFoundError("Rule run not found", code="run_not_found")


def _bindings(rule: RuleCreate) -> list[TableBinding]:
    out = [rule.binding]
    if isinstance(rule.body, ReferenceRule):
        out.append(rule.body.reference)
    return out


def summarize(results: list[RuleResult]) -> dict[str, Any]:
    return {
        "hard_violations": sum(r.violation_count for r in results if r.constraint == "hard"),
        "soft_penalty": float(sum(r.penalty for r in results)),
        "rules_passed": sum(1 for r in results if r.status == "passed"),
        "rules_violated": sum(1 for r in results if r.status == "violated"),
        "rules_errored": sum(1 for r in results if r.status == "error"),
    }


class RuleService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, jobs: JobRunner) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs

    # ------------------------------------------------------------- helpers
    def _grant_id(self, project_id: str, file_id: str) -> str | None:
        """Grant of an attached project file, or None when not attached."""
        if not is_project_file_id(file_id):
            return None
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT grant_id FROM project_files WHERE id = ?", (file_id,)).fetchone()
        return None if row is None else str(row["grant_id"])

    def _schema(self, project_id: str, binding: TableBinding) -> pl.Schema:
        grant_id = self._grant_id(project_id, binding.file_id)
        if grant_id is None:
            raise NotFoundError("Project file not found", details={"file_id": binding.file_id})
        path = self._grants.resolve_grant(grant_id)
        return load_table(path, binding.table_id).df.schema

    def _validate(self, project_id: str, rule: RuleCreate) -> None:
        columns = self._schema(project_id, rule.binding)
        ref_columns = None
        if isinstance(rule.body, ReferenceRule):
            ref_columns = self._schema(project_id, rule.body.reference)
        errors = validate_rule(rule, columns, ref_columns)
        if errors:
            raise ValidationFailed("The rule is not valid for the bound table", code="rule_invalid",
                                   details={"errors": errors})

    def _bindings_available(self, project_id: str, rule: RuleCreate) -> bool:
        for b in _bindings(rule):
            grant_id = self._grant_id(project_id, b.file_id)
            if grant_id is None:
                return False
            try:
                self._grants.resolve_grant(grant_id)
            except NotFoundError:
                return False
        return True

    def _row(self, conn: sqlite3.Connection, rule_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT record, version FROM rules WHERE id = ?", (rule_id,)).fetchone()

    # ------------------------------------------------------------- templates
    @staticmethod
    def templates() -> list[RuleTemplate]:
        return list(TEMPLATES)

    # ------------------------------------------------------------- rules CRUD
    def list(self, project_id: str) -> list[Rule]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM rules ORDER BY priority, name, id").fetchall()
        return [Rule.model_validate_json(r["record"]) for r in rows]

    def get(self, project_id: str, rule_id: str) -> Rule:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = self._row(conn, rule_id)
        if row is None:
            raise _rule_not_found()
        return Rule.model_validate_json(row["record"])

    def create(self, project_id: str, data: RuleCreate) -> Rule:
        self._projects.get(project_id)
        self._validate(project_id, data)
        now = utcnow()
        rule = Rule(**data.model_dump(), id=new_rule_id(), project_id=project_id, version=1,
                    created_at=now, updated_at=now, explanation=explain_rule(data))
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO rules (id, name, priority, version, created_at, updated_at, record)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (rule.id, rule.name, rule.priority, rule.version, to_db(now), to_db(now),
                     rule.model_dump_json()))
        self._audit.record_audit(project_id, "user", "rule.created", target=rule.id,
                                 details={"name": rule.name, "kind": rule.body.kind,
                                          "constraint": rule.constraint, "binding": rule.binding.model_dump()})
        return rule

    def update(self, project_id: str, rule_id: str, patch: RuleUpdate) -> Rule:
        current = self.get(project_id, rule_id)
        changes = {k: v for k, v in patch.model_dump(exclude_unset=True).items() if v is not None}
        merged_data = current.model_dump(include=set(_CREATE_FIELDS))
        merged_data.update(changes)
        try:
            merged = RuleCreate.model_validate(merged_data)
        except ValidationError as exc:
            raise ValidationFailed("The updated rule is not valid", code="rule_invalid",
                                   details={"errors": [e.get("msg") for e in exc.errors()]}) from None
        structural = "binding" in changes or "body" in changes
        if structural or self._bindings_available(project_id, merged):
            self._validate(project_id, merged)
        now = utcnow()
        rule = Rule(**merged.model_dump(), id=current.id, project_id=project_id,
                    version=current.version + 1, created_at=current.created_at, updated_at=now,
                    explanation=explain_rule(merged))
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                row = self._row(conn, rule_id)
                if row is None:
                    raise _rule_not_found()
                if int(row["version"]) != current.version:
                    raise ConflictError("The rule was changed concurrently; reload and retry",
                                        code="rule_conflict")
                conn.execute("UPDATE rules SET name = ?, priority = ?, version = ?, updated_at = ?, record = ?"
                             " WHERE id = ?",
                             (rule.name, rule.priority, rule.version, to_db(now), rule.model_dump_json(),
                              rule_id))
        self._audit.record_audit(project_id, "user", "rule.updated", target=rule_id,
                                 details={"version": rule.version, "fields": sorted(changes)})
        return rule

    def delete(self, project_id: str, rule_id: str) -> None:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                row = self._row(conn, rule_id)
                if row is None:
                    raise _rule_not_found()
                name = Rule.model_validate_json(row["record"]).name
                conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        self._audit.record_audit(project_id, "user", "rule.deleted", target=rule_id,
                                 details={"name": name, "version": int(row["version"])})

    # ------------------------------------------------------------- runs
    def list_runs(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute(
                "SELECT id, created_at, hard_violations, soft_penalty, rules_passed, rules_violated,"
                " rules_errored FROM rule_runs ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        return [{"run_id": r["id"], "created_at": r["created_at"], "hard_violations": r["hard_violations"],
                 "soft_penalty": r["soft_penalty"], "rules_passed": r["rules_passed"],
                 "rules_violated": r["rules_violated"], "rules_errored": r["rules_errored"]} for r in rows]

    def get_run(self, project_id: str, run_id: str) -> RuleRun:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM rule_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise _run_not_found()
        return RuleRun.model_validate_json(row["record"])

    def start_run(self, project_id: str, request: RuleRunRequest) -> Job:
        rules = self.list(project_id)
        if request.rule_ids:
            by_id = {r.id: r for r in rules}
            wanted = list(dict.fromkeys(request.rule_ids))
            unknown = [i for i in wanted if i not in by_id]
            if unknown:
                raise ValidationFailed("Unknown rule id(s)", code="unknown_rule", details={"unknown": unknown})
            selected = [by_id[i] for i in wanted]
        else:
            selected = [r for r in rules if r.enabled]

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, selected)

        return self._jobs.submit(RULES_RUN_JOB_KIND, run, project_id=project_id)

    def _run(self, ctx: JobContext, project_id: str, rules: list[Rule]) -> dict[str, Any]:
        ctx.report(0.0, "Loading tables")
        needed: list[tuple[str, str]] = []
        for rule in rules:
            if rule.enabled:
                for b in _bindings(rule):
                    if (b.file_id, b.table_id) not in needed:
                        needed.append((b.file_id, b.table_id))

        tables: dict[tuple[str, str], pl.DataFrame] = {}
        fingerprints: dict[str, str] = {}
        unavailable: list[dict[str, str]] = []
        paths: dict[str, Path | None] = {}
        for i, (file_id, table_id) in enumerate(needed):
            ctx.check_cancelled()
            ctx.report(0.6 * i / max(len(needed), 1), f"Loading {table_id}")
            if file_id not in paths:
                paths[file_id] = self._resolve_and_hash(ctx, project_id, file_id, fingerprints, unavailable)
            path = paths[file_id]
            if path is None:
                continue
            try:
                tables[(file_id, table_id)] = load_table(path, table_id, cancel_check=ctx.check_cancelled).df
            except WorkForgeError as exc:
                unavailable.append({"file_id": file_id, "table_id": table_id, "code": exc.code})
        # Fingerprint only files whose data was actually evaluated.
        loaded_files = {f for f, _ in tables}
        fingerprints = {f: h for f, h in fingerprints.items() if f in loaded_files}

        ctx.report(0.6, "Evaluating rules")
        results = evaluate_rules(rules, tables, cancel_check=ctx.check_cancelled)
        ctx.check_cancelled()
        counts = summarize(results)
        now = utcnow()
        run = RuleRun(run_id=new_run_id(), project_id=project_id, created_at=now, results=results,
                      data_fingerprints=fingerprints, **counts)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO rule_runs (id, created_at, hard_violations, soft_penalty, rules_passed,"
                    " rules_violated, rules_errored, record) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (run.run_id, to_db(now), run.hard_violations, run.soft_penalty, run.rules_passed,
                     run.rules_violated, run.rules_errored, run.model_dump_json()))
        self._audit.record_audit(project_id, "user", RULES_RUN_JOB_KIND, target=run.run_id,
                                 details={**counts, "rule_count": len(results),
                                          "data_fingerprints": fingerprints,
                                          "tables_unavailable": unavailable})
        ctx.report(1.0, "Done")
        return {"run_id": run.run_id}

    def _resolve_and_hash(self, ctx: JobContext, project_id: str, file_id: str, fingerprints: dict[str, str],
                          unavailable: list[dict[str, str]]) -> Path | None:
        grant_id = self._grant_id(project_id, file_id)
        if grant_id is None:
            unavailable.append({"file_id": file_id, "table_id": "*", "code": "file_not_attached"})
            return None
        try:
            path = self._grants.resolve_grant(grant_id)
            fingerprints[file_id] = sha256_file(path, cancel_check=ctx.check_cancelled)
        except WorkForgeError as exc:
            unavailable.append({"file_id": file_id, "table_id": "*", "code": exc.code})
            return None
        except OSError:
            unavailable.append({"file_id": file_id, "table_id": "*", "code": "file_unreadable"})
            return None
        return path
