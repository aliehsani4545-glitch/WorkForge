"""Change impact of a scheduling model: composition, capacity, rotation, fairness and the source
workbook's formulas, before and after a proposed change. Offline and deterministic; nothing is solved."""

from __future__ import annotations

from app.engines.schedule_impact.model_impact import (build_indexes, capacity, composition, fairness, impact_risks,
                                                      rotation, summary_lines)
from app.engines.schedule_impact.workbook import analyse_workbook
from app.models.schedule_impact import ScheduleImpactReport, WorkbookImpact
from app.models.scheduling import ScenarioChange, ScheduleResult, SchedulingProblem

__all__ = ["analyse_impact", "analyse_workbook"]


def analyse_impact(problem: SchedulingProblem, changes: list[ScenarioChange], *, run: ScheduleResult | None = None,
                   run_id: str | None = None, run_note: str | None = None,
                   workbook: WorkbookImpact | None = None) -> ScheduleImpactReport:
    before, after, warnings = build_indexes(problem, changes)
    comp = composition(before, after)
    cap = capacity(before, after)
    rot = rotation(before, after)
    fair = fairness(before, after, run, run_id, run_note)
    wbk = workbook or WorkbookImpact(status="skipped", reason="Not requested")
    risks = impact_risks(comp, cap, rot, fair, wbk, changes)
    return ScheduleImpactReport(model_name=problem.name, changes=changes, applied_warnings=warnings, composition=comp,
                                capacity=cap, rotation=rot, fairness=fair, workbook=wbk, risks=risks,
                                summary=summary_lines(comp, cap, rot, fair, wbk))

