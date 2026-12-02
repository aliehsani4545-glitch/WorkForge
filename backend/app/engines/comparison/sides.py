"""Build comparison sides (metrics + provenance) from the records of other modules.

* stored results (results index envelopes) are used as they are;
* a dataset comparison (Data Intelligence) gives one side per table: row and column counts and, per common
  column, the summaries the drift engine computed (metric keys ``<column>.mean`` etc. use the same column
  key form as Statistics Lab, so the same quantity has the same key);
* a workbook cell comparison gives one side per workbook (sheets, cells, formulas, unknown cached values);
* a scheduling run baseline or scenario gives coverage, violations, fairness and objective metrics.

Scheduling results record no monetary cost: the solver objective (penalty units) and hours are reported as
what they are, and no metric is called a cost.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.engines.statistics.common import col_key
from app.models.comparison import WorkbookCellComparison
from app.models.data_quality import DatasetComparison
from app.models.results import (AnalysisResult, Direction, InputRef, Metric, MetricBasis, Provenance)
from app.models.scheduling import ScheduleResult, ScheduleRun, SolveStatus
from app.storage.results_store import fingerprint_inputs

from .metrics import Side

_LOWER, _HIGHER, _NEUTRAL = Direction.lower_is_better, Direction.higher_is_better, Direction.neutral


def _prov(inputs: list[InputRef], parameters: dict[str, Any], seed: int | None, engine: str, version: str,
          deterministic: bool) -> Provenance:
    return Provenance(inputs=inputs, parameters=parameters, seed=seed, engine=engine, engine_version=version,
                      deterministic=deterministic,
                      input_fingerprint=fingerprint_inputs([i.model_dump(mode="json") for i in inputs], parameters, seed))


def result_side(r: AnalysisResult) -> Side:
    return Side(ref=r.id, label=f"{r.title} ({r.id})"[:300], module=r.module, kind=r.kind, status=r.status.value,
                quality=r.quality, provenance=r.provenance, metrics=list(r.metrics), evidence_kind="result")


# ---------------------------------------------------------------- datasets
_NUM_STATS = {"count": ("Finite values", MetricBasis.measured), "null_count": ("Missing values", MetricBasis.measured),
              "mean": ("Mean", MetricBasis.calculated), "std": ("Standard deviation", MetricBasis.calculated),
              "median": ("Median", MetricBasis.calculated), "min": ("Minimum", MetricBasis.measured),
              "max": ("Maximum", MetricBasis.measured)}
_CAT_STATS = {"count": ("Non-missing values", MetricBasis.measured),
              "null_count": ("Missing values", MetricBasis.measured),
              "distinct_count": ("Distinct values", MetricBasis.measured)}


def _num(v: Any) -> float | int | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def dataset_sides(c: DatasetComparison, engine_version: str, baseline: dict[str, str], current: dict[str, str],
                  temporal: set[str] | frozenset[str] = frozenset()) -> list[Side]:
    """``baseline``/``current``: file_id, table_id, file_name, sha256. ``temporal``: date/time/duration columns
    (on either side); the drift engine summarises them on their physical integer form, which has no unit here,
    so only their value and missing counts are reported."""
    out = []
    common = len(c.drift)
    for which, ref, rows, own in (("baseline", baseline, c.baseline_rows, c.columns_removed),
                                  ("current", current, c.current_rows, c.columns_added)):
        metrics = [Metric(key="dataset.rows", label="Rows", value=rows, unit="rows", basis=MetricBasis.measured),
                   Metric(key="dataset.columns", label="Columns", value=common + len(own), unit="columns",
                          basis=MetricBasis.measured)]
        for d in c.drift:
            summary = d.baseline_summary if which == "baseline" else d.current_summary
            ck = col_key(d.column)
            if "type" in summary:  # types not comparable: only the missing count is meaningful
                stats = {"null_count": _NUM_STATS["null_count"]}
            elif d.column in temporal:
                stats = {"count": _NUM_STATS["count"], "null_count": _NUM_STATS["null_count"]}
            elif "mean" in summary:
                stats = _NUM_STATS
            else:
                stats = _CAT_STATS
            for stat, (label, basis) in stats.items():
                if stat in summary:
                    metrics.append(Metric(key=f"{ck}.{stat}"[:120], label=f"{label} of {d.column}"[:200],
                                          value=_num(summary.get(stat)), basis=basis, group=d.column[:80]))
        inputs = [InputRef(kind="file", ref=ref["file_id"], fingerprint=ref["sha256"], label=ref["file_name"][:300]),
                  InputRef(kind="table", ref=f"{ref['file_id']}:{ref['table_id']}"[:500], fingerprint=ref["sha256"],
                           label=ref["table_id"][:300])]
        out.append(Side(ref=ref["file_id"], label=f"{which.capitalize()}: {ref['file_name']} / {ref['table_id']}"[:300],
                        module="data_intelligence", kind="table_profile", status="completed", quality="deterministic",
                        provenance=_prov(inputs, {"table_id": ref["table_id"]}, None, "data_intelligence",
                                         engine_version, True),
                        metrics=metrics, evidence_kind="table"))
    return out


# ---------------------------------------------------------------- workbooks
def workbook_sides(cells: WorkbookCellComparison, engine_version: str, left_id: str, right_id: str) -> list[Side]:
    out = []
    for which, fid, name, sha, st in (("Baseline", left_id, cells.left_file, cells.left_sha256, cells.left_stats),
                                      ("Current", right_id, cells.right_file, cells.right_sha256, cells.right_stats)):
        metrics = [
            Metric(key="workbook.sheets", label="Worksheets", value=st.sheets, unit="sheets", basis=MetricBasis.measured),
            Metric(key="workbook.non_empty_cells", label="Non-empty cells read", value=st.non_empty_cells, unit="cells",
                   basis=MetricBasis.measured),
            Metric(key="workbook.formula_cells", label="Formula cells", value=st.formula_cells, unit="cells",
                   basis=MetricBasis.measured),
            Metric(key="workbook.formulas_without_cached_value", label="Formulas without a cached value",
                   value=st.formulas_without_cached_value, unit="cells", basis=MetricBasis.measured, direction=_LOWER),
            Metric(key="workbook.error_values", label="Cached error values (#DIV/0!, #REF!, ...)", value=st.error_values,
                   unit="cells", basis=MetricBasis.measured, direction=_LOWER),
        ]
        inputs = [InputRef(kind="file", ref=fid, fingerprint=sha, label=name[:300])]
        out.append(Side(ref=fid, label=f"{which}: {name}"[:300], module="workbook", kind="workbook_cells",
                        status="completed", quality="static" if not st.truncated_sheets else "truncated",
                        provenance=_prov(inputs, {"max_cells_per_sheet": cells.max_cells_per_sheet}, None, "comparison",
                                         engine_version, True),
                        metrics=metrics, evidence_kind="file"))
    return out


# ---------------------------------------------------------------- schedules
_NO_SCHEDULE = {SolveStatus.infeasible, SolveStatus.unknown, SolveStatus.cancelled}


def _schedule_metrics(res: ScheduleResult) -> list[Metric]:
    has = not (res.status in _NO_SCHEDULE and not res.assignments)
    f = res.fairness if has else None
    opt = MetricBasis.optimised

    def m(key: str, label: str, value: Any, unit: str | None, direction: Direction = _NEUTRAL,
          basis: MetricBasis = opt, note: str | None = None) -> Metric:
        return Metric(key=key, label=label, value=value, unit=unit, basis=basis, direction=direction, note=note)

    missing = sum(max(0, c.required - c.assigned) for c in res.coverage_shortfalls) if has else None
    high_risks = sum(1 for r in res.risks if r.severity.value in ("critical", "high"))
    return [
        m("schedule.status", "Solve status", res.status.value, None, basis=MetricBasis.measured),
        m("schedule.coverage_shortfall_cells", "Cells below minimum staffing", len(res.coverage_shortfalls) if has else None,
          "cells", _LOWER),
        m("schedule.coverage_missing_shifts", "Shifts missing to minimum staffing", missing, "shifts", _LOWER),
        m("schedule.hard_violations", "Hard-rule violations (independent re-check)", len(res.hard_violations) if has else None,
          "violations", _LOWER),
        m("schedule.conflicts", "Conflicts (pre-check or solver core)", len(res.conflicts), "conflicts", _LOWER,
          basis=MetricBasis.calculated),
        m("schedule.tight_cells", "Cells with no slack", res.tight_cells, "cells", basis=MetricBasis.calculated),
        m("schedule.assigned_shifts", "Assigned shifts", len(res.assignments) if has else None, "shifts"),
        m("schedule.total_hours", "Total assigned hours", round(sum(e.hours for e in res.employees), 6) if has else None,
          "h"),
        m("schedule.max_abs_deviation_h", "Largest deviation from fair load", f.max_abs_deviation if f else None,
          "weighted h", _LOWER),
        m("schedule.mean_abs_deviation_h", "Mean deviation from fair load", f.mean_abs_deviation if f else None,
          "weighted h", _LOWER),
        m("schedule.load_per_fte_gap_h", "Load per capacity gap (max - min)", f.load_per_fte_gap if f else None,
          "weighted h", _LOWER),
        m("schedule.gini", "Gini of load per capacity unit", f.gini if f else None, None, _LOWER),
        m("schedule.weekend_gap", "Weekend shift gap (max - min vs target)", f.weekend_gap if f else None, "shifts", _LOWER),
        m("schedule.preference_violations", "Preference violations", f.preference_violations if f else None,
          "violations", _LOWER),
        m("schedule.changes_from_baseline", "Assignments changed from the baseline schedule",
          f.changes_from_baseline if f else None, "assignments", _LOWER),
        m("schedule.objective", "Soft objective (penalty units)", res.objective, "penalty units", _LOWER,
          note="Solver penalty units (10 = one weighted hour, one shift or one preference at weight 1); not money."),
        m("schedule.best_bound", "Proven lower bound of the objective", res.best_bound, "penalty units",
          basis=MetricBasis.bound),
        m("schedule.high_risks", "Critical and high risks", high_risks, "risks", _LOWER, basis=MetricBasis.calculated),
    ]


def scenario_fingerprint(changes: list[Any]) -> str:
    text = json.dumps(changes, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def schedule_side(run: ScheduleRun, scenario_id: str | None) -> tuple[Side, ScheduleResult, list[dict[str, Any]], str]:
    """Raises KeyError when the scenario is not in the run."""
    inputs = [InputRef(kind="model", ref=run.id, fingerprint=run.problem_fingerprint, label=run.problem_name[:300])]
    changes: list[dict[str, Any]] = []
    if scenario_id is None:
        res, label = run.baseline, f"{run.problem_name} · baseline ({run.id})"
    else:
        sc = next((s for s in run.scenarios if s.scenario_id == scenario_id), None)
        if sc is None:
            raise KeyError(scenario_id)
        res, label = sc.result, f"{run.problem_name} · scenario {sc.name} ({run.id})"
        changes = [c.model_dump(mode="json") for c in sc.changes]
        inputs.append(InputRef(kind="scenario", ref=f"{run.id}:{scenario_id}"[:500],
                               fingerprint=scenario_fingerprint(changes), label=sc.name[:300]))
    solver = run.request.solver
    params = {"solver": solver.model_dump(mode="json"), "scenario_changes": changes}
    quality = res.optimisation.quality.value if res.optimisation else None
    side = Side(ref=f"{run.id}:{scenario_id or 'baseline'}", label=label[:300], module="scheduling",
                kind="scenario" if scenario_id else "baseline", status=res.status.value, quality=quality,
                provenance=_prov(inputs, params, solver.random_seed, "scheduling", "not_recorded",
                                 solver.workers == 1),
                metrics=_schedule_metrics(res), evidence_kind="run")
    return side, res, changes, label
