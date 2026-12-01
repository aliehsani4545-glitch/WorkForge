"""Change-impact analyses of scheduling models (a job, because the workbook part parses every formula).

Records are stored per project and removed with their model. The source workbook is only read.
"""

from __future__ import annotations

import re
import secrets
from typing import Any

from app.core.errors import NotFoundError, WorkForgeError
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_impact import analyse_impact, analyse_workbook
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.schedule_impact import ScheduleImpactRecord, ScheduleImpactRequest, WorkbookImpact
from app.models.scheduling import ScheduleResult
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.schedule_store import ScheduleService, fingerprint
from app.storage.timeutil import to_db, utcnow
from app.storage.xray_store import XRayService

SCHEDULE_IMPACT_JOB_KIND = "scheduling.impact"
IMPACT_ID_RE = re.compile(r"SCI-[0-9]{8}-[0-9a-f]{8}")


def _not_found() -> NotFoundError:
    return NotFoundError("Impact analysis not found", code="schedule_impact_not_found")


class ScheduleImpactService:
    def __init__(self, databases: ProjectDatabases, grants: GrantService, audit: AuditService, jobs: JobRunner,
                 xray: XRayService, scheduling: ScheduleService) -> None:
        self._dbs = databases
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._xray = xray
        self._scheduling = scheduling

    def start(self, project_id: str, model_id: str, req: ScheduleImpactRequest) -> Job:
        model = self._scheduling.get_model(project_id, model_id)
        run: ScheduleResult | None = None
        run_note: str | None = None
        if req.run_id:
            r = self._scheduling.get_run(project_id, req.run_id)
            if r.problem_fingerprint == fingerprint(model.problem):
                run = r.baseline
            else:
                run_note = ("The selected run was solved from a different version of the model, so its per-person "
                            "loads were not used")

        def job(ctx: JobContext) -> dict[str, Any]:
            ctx.report(0.05, "Comparing the model before and after the change")
            wbk = self._workbook(ctx, project_id, model, req) if req.include_workbook else \
                WorkbookImpact(status="skipped", reason="Not requested")
            ctx.check_cancelled()
            ctx.report(0.92, "Assessing composition, capacity, rotation and fairness")
            report = analyse_impact(model.problem, req.changes, run=run, run_id=req.run_id, run_note=run_note,
                                    workbook=wbk)
            rec = self._store(project_id, model.id, fingerprint(model.problem), req, report)
            ctx.report(1.0, "Done")
            return {"impact_id": rec.impact_id}

        return self._jobs.submit(SCHEDULE_IMPACT_JOB_KIND, job, project_id=project_id)

    def _workbook(self, ctx: JobContext, project_id: str, model: Any, req: ScheduleImpactRequest) -> WorkbookImpact:
        src = model.source
        if src is None:
            return WorkbookImpact(status="not_available", reason="This model was not imported from a workbook")
        info = {"file_id": src.file_id, "file_name": src.file_name, "sha256": src.sha256, "sheet": src.sheet,
                "layout": src.layout}
        if src.geometry is None:
            return WorkbookImpact(status="not_available", reason="The model was imported before the grid position "
                                                                 "was stored; import the workbook again", **info)
        if src.layout == "long_list":
            return WorkbookImpact(status="not_available", reason="The source is a list (one row per day and person), "
                                                                 "not a grid of person lines", **info)
        try:
            row = self._xray._workbook_row(project_id, src.file_id)  # noqa: SLF001 - raises if detached
            path = self._grants.resolve_grant(str(row["grant_id"]))
        except WorkForgeError as exc:
            return WorkbookImpact(status="not_available", reason=f"The source workbook is not available: {exc}",
                                  **info)
        ctx.report(0.1, "Checking that the workbook is unchanged since the import")
        if sha256_file(path) != src.sha256:
            return WorkbookImpact(status="not_available", reason="The workbook changed since the model was imported; "
                                                                 "import it again to analyse its formulas", **info)
        ctx.report(0.15, "Reading every formula of the workbook (read-only)")
        return analyse_workbook(path, src, req.changes, cancel_check=ctx.check_cancelled,
                                progress=lambda f, m: ctx.report(f, m))

    def _store(self, project_id: str, model_id: str, fp: str, req: ScheduleImpactRequest, report: Any
               ) -> ScheduleImpactRecord:
        now = utcnow()
        rec = ScheduleImpactRecord(impact_id=f"SCI-{now:%Y%m%d}-{secrets.token_hex(4)}", project_id=project_id,
                                   model_id=model_id, created_at=now, problem_fingerprint=fp, request=req,
                                   report=report)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO schedule_impacts (id, model_id, created_at, record) VALUES (?, ?, ?, ?)",
                             (rec.impact_id, model_id, to_db(now), rec.model_dump_json()))
        self._audit.record_audit(project_id, "user", "schedule.impact_analysed", target=rec.impact_id,
                                 details={"model_id": model_id, "changes": [c.kind for c in req.changes],
                                          "risks": len(report.risks), "workbook": report.workbook.status})
        return rec

    def list(self, project_id: str, model_id: str | None = None) -> list[ScheduleImpactRecord]:
        with self._dbs.connect(project_id) as conn:
            if model_id:
                rows = conn.execute("SELECT record FROM schedule_impacts WHERE model_id = ? ORDER BY seq DESC LIMIT 50",
                                    (model_id,)).fetchall()
            else:
                rows = conn.execute("SELECT record FROM schedule_impacts ORDER BY seq DESC LIMIT 200").fetchall()
        return [ScheduleImpactRecord.model_validate_json(r["record"]) for r in rows]

    def get(self, project_id: str, impact_id: str) -> ScheduleImpactRecord:
        if not IMPACT_ID_RE.fullmatch(impact_id):
            raise _not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM schedule_impacts WHERE id = ?", (impact_id,)).fetchone()
        if row is None:
            raise _not_found()
        return ScheduleImpactRecord.model_validate_json(row["record"])
