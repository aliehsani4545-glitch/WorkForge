"""Project risk register service: reads the latest stored analysis of every input and maps it to one register.

Read-only. Nothing is re-analysed, no file is opened, and no job is started. The latest record per input is used:
per workbook (structure), per (file, table) (data quality), per scheduling problem (runs) and per
(module, kind, input fingerprint) (results index). Review findings come from the review loop with their current
verification status. See :mod:`app.engines.risk_register` for the mapping rules.
"""

from __future__ import annotations

import json
from typing import Any

from app.engines.file_intelligence.engine import SUPPORTED_EXTENSIONS
from app.engines.risk_register import (CoverageItem, RiskEntry, RiskRegister, Source, build_register, from_quality,
                                       from_result, from_review_finding, from_schedule_run, from_structure)
from app.storage.audit import ProjectDatabases
from app.storage.fingerprints import current_file_hashes
from app.storage.projects import ProjectService
from app.storage.review_loop import ReviewLoopService
from app.storage.timeutil import utcnow

WORKBOOK_EXTENSIONS = {"xlsx", "xlsm"}
_TABULAR = {e.lstrip(".").lower() for e in SUPPORTED_EXTENSIONS}
MAX_NAMES = 50


def _latest(rows: list[Any], key: str) -> list[Any]:
    """Rows ordered newest first; keep the first row per value of ``key``."""
    seen: set[Any] = set()
    out = []
    for r in rows:
        k = r[key]
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


class RiskRegisterService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, review_loop: ReviewLoopService) -> None:
        self._dbs = databases
        self._projects = projects
        self._review_loop = review_loop

    def register(self, project_id: str, *, min_severity: str | None = None,
                 source: Source | None = None) -> RiskRegister:
        self._projects.get(project_id)
        entries: list[RiskEntry] = []
        with self._dbs.connect(project_id) as conn:
            files = conn.execute("SELECT id, name, extension FROM project_files ORDER BY seq").fetchall()
            hashes = current_file_hashes(conn)
            structures = _latest(conn.execute(
                "SELECT file_id, record FROM workbook_structures ORDER BY seq DESC").fetchall(), "file_id")
            quality = conn.execute(
                "SELECT file_id, table_id, record FROM data_quality_records ORDER BY seq DESC").fetchall()
            runs = _latest(conn.execute(
                "SELECT problem_fingerprint, problem_name, record FROM schedule_runs ORDER BY seq DESC").fetchall(),
                "problem_fingerprint")
            models = conn.execute("SELECT name FROM schedule_models ORDER BY name").fetchall()
            results = conn.execute(
                "SELECT module, kind, input_fingerprint, created_at, envelope FROM analysis_results "
                "ORDER BY seq DESC").fetchall()

        def mark(new: list[RiskEntry], file_id: str, analysed_sha: str | None) -> list[RiskEntry]:
            current = hashes.get(file_id)
            if current and analysed_sha and current != analysed_sha:
                for e in new:
                    e.stale = True
            return new

        for r in structures:
            rec = json.loads(r["record"])
            entries += mark(from_structure(rec), r["file_id"], rec.get("sha256"))
        seen_tables: set[tuple[str, str]] = set()
        for r in quality:
            k = (r["file_id"], r["table_id"])
            if k in seen_tables:
                continue
            seen_tables.add(k)
            rec = json.loads(r["record"])
            entries += mark(from_quality(rec), r["file_id"], rec.get("sha256"))
        for r in runs:
            entries += from_schedule_run(json.loads(r["record"]))
        seen_results: set[tuple[str, str, str]] = set()
        for r in results:
            k = (r["module"], r["kind"], r["input_fingerprint"])
            if k in seen_results:
                continue
            seen_results.add(k)
            entries += from_result(json.loads(r["envelope"]), r["created_at"])
        findings = self._review_loop.list_findings(project_id)
        for f in findings:
            e = from_review_finding(f.model_dump(mode="json"))
            if e is not None:
                entries.append(e)
        if source is not None:
            entries = [e for e in entries if e.source == source]

        names = {str(f["id"]): str(f["name"]) for f in files}
        workbooks = [f for f in files if str(f["extension"]).lstrip(".").lower() in WORKBOOK_EXTENSIONS]
        tabular = [f for f in files if str(f["extension"]).lstrip(".").lower() in _TABULAR]
        analysed_wb = {r["file_id"] for r in structures}
        quality_files = {fid for fid, _ in seen_tables}
        run_names = {r["problem_name"] for r in runs}
        pending = sum(1 for f in findings if f.current_status.value in ("PENDING", "REQUIRES_HUMAN_REVIEW"))
        imports = {f.import_id for f in findings}
        coverage = [
            CoverageItem(source="workbook_structure", analysed=len(analysed_wb & {str(f["id"]) for f in workbooks}),
                         not_analysed=[str(f["name"]) for f in workbooks if str(f["id"]) not in analysed_wb][:MAX_NAMES],
                         note="Workbooks without a deep structure analysis contribute no structure risks."),
            CoverageItem(source="data_quality", analysed=len(seen_tables),
                         not_analysed=[str(f["name"]) for f in tabular if str(f["id"]) not in quality_files][:MAX_NAMES],
                         note="Counted per table; files listed here have no table with a data-quality report. Tables "
                              "of partly analysed files are not listed."),
            CoverageItem(source="scheduling", analysed=len(runs),
                         not_analysed=[str(m["name"]) for m in models if m["name"] not in run_names][:MAX_NAMES],
                         note="Latest run per scheduling problem. Models listed here have no run under their name "
                              "(matched by name, so a renamed model may be listed although it was run)."),
            CoverageItem(source="review", analysed=len(imports),
                         note=(f"{pending} finding(s) are not verified yet and are listed as potential." if pending
                               else None) if findings else "No review has been imported."),
            CoverageItem(source="analysis_results", analysed=len(seen_results),
                         note="Latest result per module, kind and input. Findings classed as calculation, assumption, "
                              "limitation or recommendation, and info findings, are not risks and are not listed."),
        ]
        for c in coverage:
            c.not_analysed = [names.get(n, n) for n in c.not_analysed]
        stale = sum(1 for e in entries if e.stale)
        if stale:
            for c in coverage:
                if c.source in ("workbook_structure", "data_quality"):
                    c.note = ((c.note or "") + f" {stale} entr{'y' if stale == 1 else 'ies'} come from an analysis "
                              "of an earlier version of the file (marked stale); re-run the analysis to refresh.")
        return build_register(project_id, entries, coverage, now=utcnow(), min_severity=min_severity)
