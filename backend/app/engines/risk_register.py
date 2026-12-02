"""Project risk register: one list of the risks and issues every module has already found, with evidence.

Nothing is re-analysed and nothing is estimated. Each entry comes from a stored record and keeps the source's own
classification, mapped to one scale:

* ``basis``: ``confirmed`` (the source established it: a confirmed structure issue, a confirmed data-quality
  finding, an existing schedule defect, a fact finding, a review finding WorkForge's own verification confirmed),
  ``potential`` (a potential risk, a heuristic or an inference), or ``information``;
* ``severity``: critical / high / medium / low / info, as the source stated it.

No probabilities or likelihood scores are produced: WorkForge has no evidence base for them. Coverage is reported
alongside: which inputs were never analysed, so an empty register is not mistaken for "no risk".
"""

from __future__ import annotations

import hashlib

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel

Source = Literal["workbook_structure", "data_quality", "scheduling", "review", "analysis_results"]
Basis = Literal["confirmed", "potential", "information"]
Sev = Literal["critical", "high", "medium", "low", "info"]
SEVERITY_ORDER: dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
MAX_EVIDENCE = 10
MAX_AFFECTED = 20


class RiskEntry(ApiModel):
    key: str = Field(description="Stable id: hash of source, record and the source's own item id")
    source: Source
    source_ref: str = Field(description="Id of the record the entry comes from (structure, quality, run, result, finding)")
    item_ref: str = Field(description="The source's own id for the item")
    file_id: str | None = None
    title: str
    severity: Sev
    basis: Basis
    evidence: list[str] = Field(default_factory=list)
    affected: list[str] = Field(default_factory=list)
    consequence: str | None = None
    next_step: str | None = Field(default=None, description="The source's suggested check or mitigation; never run "
                                                             "automatically")
    recorded_at: datetime | None = None
    stale: bool = Field(default=False, description="The file was re-inspected with a different SHA-256 after this "
                                                   "analysis; the entry may describe an earlier version of the file")


class CoverageItem(ApiModel):
    source: Source
    analysed: int = Field(description="Inputs with a stored analysis (files, tables, models, imports, results)")
    not_analysed: list[str] = Field(default_factory=list, description="Inputs that were never analysed (names)")
    note: str | None = None


class RiskRegister(ApiModel):
    project_id: str
    generated_at: datetime
    entries: list[RiskEntry]
    counts_by_severity: dict[str, int]
    counts_by_basis: dict[str, int]
    counts_by_source: dict[str, int]
    coverage: list[CoverageItem]
    method: str = Field(default=(
        "Aggregated from the latest stored analysis of each input. Severity and basis are the source's own; "
        "no probabilities are estimated. Entries are deduplicated by source and item id."))


def _key(*parts: str) -> str:
    return "RSK-" + hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


def _sev(v: str | None) -> Sev:
    v = (v or "").lower()
    return "info" if v in ("informational", "information", "") else v if v in SEVERITY_ORDER else "info"  # type: ignore[return-value]


def _clip(items: Iterable[Any], n: int) -> list[str]:
    return [str(x)[:500] for x in list(items)[:n]]


# ---------------------------------------------------------------- per-source mapping (pure functions)
def from_structure(record: dict[str, Any]) -> list[RiskEntry]:
    s = record.get("structure") or {}
    out = []
    for r in s.get("risks", []):
        basis: Basis = {"confirmed_issue": "confirmed", "potential_risk": "potential"}.get(r.get("kind"), "information")  # type: ignore[assignment]
        out.append(RiskEntry(
            key=_key("structure", record.get("file_id", ""), r.get("risk_id", "")), source="workbook_structure",
            source_ref=str(record.get("structure_id") or record.get("id") or ""), item_ref=str(r.get("risk_id", "")),
            file_id=record.get("file_id"), title=f"{s.get('file_name', 'Workbook')}: {r.get('title', '')}",
            severity=_sev(r.get("severity")), basis=basis, evidence=_clip(r.get("evidence", []), MAX_EVIDENCE),
            affected=_clip((f"{a.get('sheet')}!{a.get('range')}" if a.get("range") else str(a.get("sheet"))
                            for a in r.get("affected", [])), MAX_AFFECTED),
            consequence=r.get("consequence"), recorded_at=record.get("created_at")))
    return out


def from_quality(record: dict[str, Any]) -> list[RiskEntry]:
    rep = record.get("report") or {}
    out = []
    for f in rep.get("findings", []):
        basis: Basis = "confirmed" if f.get("finding_class") == "confirmed" else "potential"
        out.append(RiskEntry(
            key=_key("quality", record.get("file_id", ""), record.get("table_id", ""), f.get("finding_id", "")),
            source="data_quality", source_ref=str(record.get("quality_id", "")), item_ref=str(f.get("finding_id", "")),
            file_id=record.get("file_id"), title=f"{record.get('table_id', '')}: {f.get('claim', '')}"[:500],
            severity=_sev(f.get("severity")), basis=basis, evidence=[str(f.get("method", ""))[:500]],
            affected=_clip(f.get("columns", []), MAX_AFFECTED), recorded_at=record.get("created_at")))
    return out


def from_schedule_run(run: dict[str, Any]) -> list[RiskEntry]:
    out = []
    results = [("baseline", "Baseline", run.get("baseline") or {})]
    results += [(sc.get("scenario_id", ""), sc.get("name", ""), sc.get("result") or {}) for sc in run.get("scenarios", [])]
    for sid, sname, res in results:
        for r in res.get("risks", []):
            basis: Basis = "confirmed" if r.get("kind") == "existing_defect" else "potential"
            out.append(RiskEntry(
                key=_key("schedule", run.get("problem_fingerprint", ""), sid, r.get("id", "")), source="scheduling",
                source_ref=str(run.get("id", "")), item_ref=str(r.get("id", "")),
                title=f"{run.get('problem_name', '')} · {sname}: {r.get('title', '')}", severity=_sev(r.get("severity")),
                basis=basis, evidence=_clip(r.get("evidence", []), MAX_EVIDENCE),
                affected=_clip(r.get("affected", []), MAX_AFFECTED), consequence=r.get("description"),
                next_step=r.get("mitigation"), recorded_at=run.get("created_at")))
    return out


def from_review_finding(f: dict[str, Any]) -> RiskEntry | None:
    status = f.get("current_status")
    if status in ("CONFIRMED", "PARTIALLY_CONFIRMED"):
        basis: Basis = "confirmed"
    elif status in ("PENDING", "REQUIRES_HUMAN_REVIEW", "NOT_VERIFIABLE"):
        basis = "potential"
    else:  # CONTRADICTED: WorkForge's own check refuted it
        return None
    return RiskEntry(
        key=_key("review", f.get("id", "")), source="review", source_ref=str(f.get("import_id", "")),
        item_ref=str(f.get("finding_id", "")), title=str(f.get("claim", ""))[:500], severity=_sev(f.get("severity")),
        basis=basis, evidence=[f"Reviewer: {f.get('reviewer_provider') or 'unknown'}, round {f.get('round')}; "
                               f"verification status {status}"],
        next_step=f.get("suggested_method"))


def from_result(res: dict[str, Any], created_at: Any = None) -> list[RiskEntry]:
    out = []
    for f in res.get("findings", []):
        sev = _sev(f.get("severity"))
        cls = f.get("finding_class")
        if sev == "info" or cls in ("calculation", "assumption", "limitation", "recommendation"):
            continue
        basis: Basis = "confirmed" if cls == "fact" else "potential"
        out.append(RiskEntry(
            key=_key("result", res.get("module", ""), res.get("kind", ""),
                     (res.get("provenance") or {}).get("input_fingerprint", ""), f.get("id", "")),
            source="analysis_results", source_ref=str(res.get("id", "")), item_ref=str(f.get("id", "")),
            title=f"{res.get('title', res.get('module', ''))}: {f.get('statement', '')}"[:500], severity=sev,
            basis=basis, evidence=_clip((f"{e.get('kind')}:{e.get('ref')}" for e in f.get("evidence", [])), MAX_EVIDENCE),
            recorded_at=created_at or res.get("created_at")))
    return out


def build_register(project_id: str, entries: list[RiskEntry], coverage: list[CoverageItem], *,
                   now: datetime, min_severity: str | None = None) -> RiskRegister:
    seen: dict[str, RiskEntry] = {}
    for e in entries:
        seen.setdefault(e.key, e)  # inputs are newest first, so the latest record wins
    floor = SEVERITY_ORDER.get(min_severity or "info", 0)
    kept = [e for e in seen.values() if SEVERITY_ORDER[e.severity] >= floor]
    basis_rank = {"confirmed": 0, "potential": 1, "information": 2}
    kept.sort(key=lambda e: (-SEVERITY_ORDER[e.severity], basis_rank[e.basis], e.source, e.title))
    return RiskRegister(
        project_id=project_id, generated_at=now, entries=kept,
        counts_by_severity=dict(Counter(e.severity for e in kept)), counts_by_basis=dict(Counter(e.basis for e in kept)),
        counts_by_source=dict(Counter(e.source for e in kept)), coverage=coverage)


