"""Templates that build optimization models from WorkForge data.

All templates are pure: the service resolves files (through their grants), scheduling models and rules,
and passes the loaded data in. Unknown values are never treated as 0: a blank cost forbids the pair, a
blank amount or effort excludes the row, and every such decision is listed in the notes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

import polars as pl

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.engines.rule_engine import evaluate_rule
from app.engines.rule_engine.compiler import compile_rule, internal_name
from app.engines.scheduling.index import build_index
from app.models.optimization import (AllocationTemplate, AssignmentTemplate, OptimizationModel, RuleMapping,
                                     ScheduleCapacityTemplate, SelectionTemplate, TemplateResult, WorkloadTemplate)
from app.models.rules import AggregateRule, ReferenceRule, Rule, RowRule, UniqueRule
from app.models.scheduling import SchedulingProblem

MAX_ROWS = 5000
MAX_PAIRS = 200_000
RULE_SAMPLE_LIMIT = 1000
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def slug(value: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_.\-]", "_", value.strip())[:24] or "item"
    out, k = base, 2
    while out in used:
        out = f"{base[:24]}_{k}"
        k += 1
    used.add(out)
    return out


def _require(df: pl.DataFrame, col: str | None, what: str) -> None:
    if col is not None and col not in df.columns:
        raise ValidationFailed(f"Column '{col}' ({what}) is not in the table", code="unknown_column",
                               details={"column": col, "available": df.columns[:200]})


def _numbers(df: pl.DataFrame, col: str) -> list[float | None]:
    s = df.get_column(col)
    if s.dtype == pl.Boolean:
        raise ValidationFailed(f"Column '{col}' holds true/false values, not numbers", code="not_numeric")
    vals = s.cast(pl.Float64, strict=False).to_list()
    return [None if v is None or not math.isfinite(v) else float(v) for v in vals]


def _labels(df: pl.DataFrame, col: str | None, prefix: str) -> list[str]:
    if col is None:
        return [f"{prefix} {i + 1}" for i in range(df.height)]
    return [f"{prefix} {i + 1}" if v is None or str(v).strip() == "" else str(v)
            for i, v in enumerate(df.get_column(col).to_list())]


def _check_rows(df: pl.DataFrame, what: str, limit: int = MAX_ROWS) -> None:
    if df.height == 0:
        raise ValidationFailed(f"The {what} table has no rows", code="empty_table")
    if df.height > limit:
        raise ValidationFailed(f"The {what} table has {df.height} rows (template limit {limit})", code="table_too_large")


def _unique_ids(labels: list[str], what: str) -> None:
    seen: set[str] = set()
    dups = sorted({x for x in labels if x in seen or seen.add(x)})  # type: ignore[func-returns-value]
    if dups:
        raise ValidationFailed(f"Duplicate {what} id(s): {', '.join(dups[:10])}", code="duplicate_ids")


def _r(v: float) -> float:
    return float(round(v, 9))


# ---------------------------------------------------------------- 1. assignment
def assignment(t: AssignmentTemplate, table: LoadedTable) -> TemplateResult:
    df = table.df
    _check_rows(df, "cost", 2000)
    _require(df, t.row_label_column, "row label")
    cols = list(t.cost_columns) or [c for c in df.columns if c != t.row_label_column and df.schema[c].is_numeric()]
    if not cols:
        raise ValidationFailed("No numeric cost columns found; choose the cost columns explicitly", code="no_cost_columns")
    for c in cols:
        _require(df, c, "cost")
    if df.height * len(cols) > MAX_PAIRS:
        raise ValidationFailed(f"{df.height} x {len(cols)} pairs exceed the template limit {MAX_PAIRS}",
                               code="table_too_large")
    labels = _labels(df, t.row_label_column, "Row")
    used_r: set[str] = set()
    used_c: set[str] = set()
    rids = [slug(lab, used_r) for lab in labels]
    cids = [slug(c, used_c) for c in cols]
    costs = {c: _numbers(df, c) for c in cols}
    allowed, forbidden = [], []
    for i, rid in enumerate(rids):
        for j, cid in enumerate(cids):
            v = costs[cols[j]][i]
            (forbidden if v is None else allowed).append((rid, cid, v))
    if not allowed:
        raise ValidationFailed("No pair has a numeric cost", code="no_costs")
    cons: list[dict[str, Any]] = []
    sense_r = "eq" if t.row_coverage == "exactly" else "le"
    sense_c = "eq" if t.column_coverage == "exactly" else "le"
    for i, rid in enumerate(rids):
        cons.append({"name": f"row[{rid}]", "label": f"{labels[i]}: tasks", "group": "per row", "sense": sense_r,
                     "rhs": t.tasks_per_row, "terms": [{"var": f"x[{rid},{cid}]", "coef": 1} for cid in cids]})
    for j, cid in enumerate(cids):
        cons.append({"name": f"col[{cid}]", "label": f"{cols[j]}: coverage", "group": "per column", "sense": sense_c,
                     "rhs": 1, "terms": [{"var": f"x[{rid},{cid}]", "coef": 1} for rid in rids]})
    if forbidden:
        cons.append({"name": "forbidden_pairs", "label": "Pairs without a numeric cost are not allowed",
                     "group": "forbidden", "sense": "le", "rhs": 0,
                     "terms": [{"var": f"x[{r},{c}]", "coef": 1} for r, c, _v in forbidden]})
    model = OptimizationModel.model_validate({
        "name": "Assignment from cost table",
        "description": f"Rows of table '{table.table_id}' assigned to columns {', '.join(cols[:10])}.",
        "sets": [{"name": "rows", "label": "Rows", "members": [{"id": r, "label": lab} for r, lab in zip(rids, labels)]},
                 {"name": "cols", "label": "Columns", "members": [{"id": c, "label": n} for c, n in zip(cids, cols)]}],
        "variables": [{"name": "x", "label": "Assign", "kind": "binary", "index_sets": ["rows", "cols"]}],
        "constraints": cons,
        "objectives": [{"name": "cost", "label": "Total cost" if t.sense == "minimize" else "Total value",
                        "sense": t.sense, "terms": [{"var": f"x[{r},{c}]", "coef": v} for r, c, v in allowed]}],
    })
    notes = [f"{len(rids)} rows x {len(cids)} columns; {len(allowed)} allowed pairs."]
    if forbidden:
        notes.append(f"{len(forbidden)} pair(s) have a blank or non-numeric cost and are forbidden (never cost 0).")
    if t.column_coverage == "exactly" and len(rids) * t.tasks_per_row < len(cids):
        notes.append("Every column must be covered but there are not enough row slots: the model will be infeasible.")
    return TemplateResult(model=model, source=f"assignment template on table '{table.table_id}'", notes=notes)


# ---------------------------------------------------------------- 2. allocation / capacity planning
def allocation(t: AllocationTemplate, demand: LoadedTable, capacity: LoadedTable) -> TemplateResult:
    ddf, cdf = demand.df, capacity.df
    _check_rows(ddf, "demand", 2000)
    _check_rows(cdf, "capacity", 2000)
    for c, w in ((t.demand_id_column, "demand id"), (t.demand_amount_column, "demand amount"),
                 (t.demand_penalty_column, "unmet penalty")):
        _require(ddf, c, w)
    for c, w in ((t.resource_id_column, "resource id"), (t.capacity_column, "capacity"),
                 (t.unit_cost_column, "unit cost"), (t.expansion_cost_column, "expansion cost"),
                 (t.fixed_cost_column, "fixed cost")):
        _require(cdf, c, w)
    if t.max_open_resources is not None and not t.fixed_cost_column:
        raise ValidationFailed("max_open_resources needs a fixed cost column (the activation decision)",
                               code="template_invalid")
    notes: list[str] = []
    d_lab = _labels(ddf, t.demand_id_column, "Demand")
    r_lab = _labels(cdf, t.resource_id_column, "Resource")
    _unique_ids(d_lab, "demand")
    _unique_ids(r_lab, "resource")
    amounts = _numbers(ddf, t.demand_amount_column)
    pens = _numbers(ddf, t.demand_penalty_column) if t.demand_penalty_column else [None] * ddf.height
    caps = _numbers(cdf, t.capacity_column)
    ucost = _numbers(cdf, t.unit_cost_column) if t.unit_cost_column else [None] * cdf.height
    ecost = _numbers(cdf, t.expansion_cost_column) if t.expansion_cost_column else [None] * cdf.height
    fcost = _numbers(cdf, t.fixed_cost_column) if t.fixed_cost_column else [None] * cdf.height
    fixed_by_label = {r_lab[i]: fcost[i] for i in range(cdf.height)}
    demands = [(d_lab[i], amounts[i], pens[i]) for i in range(ddf.height) if amounts[i] is not None]
    if len(demands) < ddf.height:
        notes.append(f"{ddf.height - len(demands)} demand row(s) have no numeric amount and are left out.")
    resources = [(r_lab[i], caps[i], ucost[i], ecost[i]) for i in range(cdf.height) if caps[i] is not None]
    if len(resources) < cdf.height:
        notes.append(f"{cdf.height - len(resources)} resource row(s) have no numeric capacity and are left out.")
    if not demands or not resources:
        raise ValidationFailed("No usable demand or resource rows", code="no_rows")
    if any(a < 0 for _d, a, _p in demands) or any(c < 0 for _r, c, _u, _e in resources):
        raise ValidationFailed("Demand amounts and capacities must not be negative", code="negative_values")
    if len(demands) * len(resources) > MAX_PAIRS:
        raise ValidationFailed("Too many resource x demand pairs for the template", code="table_too_large")
    used_d: set[str] = set()
    used_r: set[str] = set()
    dids = [slug(d, used_d) for d, _a, _p in demands]
    rids = [slug(r, used_r) for r, _c, _u, _e in resources]
    kind = "integer" if t.integer_allocation else "continuous"
    variables: list[dict[str, Any]] = [{"name": "alloc", "label": "Allocate", "kind": kind,
                                        "index_sets": ["resources", "demands"], "lower": 0}]
    expandable = t.expansion_cost_column is not None
    if expandable:
        variables.append({"name": "expand", "label": "Extra capacity", "kind": kind, "index_sets": ["resources"],
                          "lower": 0})
    fixed = t.fixed_cost_column is not None
    openable = [rid for (rname, *_rest), rid in zip(resources, rids, strict=True)
                if fixed and fixed_by_label.get(rname) is not None]
    if openable:
        variables.append({"name": "open", "label": "Use resource", "kind": "binary", "index_sets": ["openable"]})
    total_demand = sum(a for _d, a, _p in demands)
    cons: list[dict[str, Any]] = []
    missing_pen = 0
    for (dname, amount, pen), did in zip(demands, dids, strict=True):
        weight = pen if pen is not None else t.default_unmet_penalty
        if pen is None and t.demand_penalty_column:
            missing_pen += 1
        c: dict[str, Any] = {"name": f"demand[{did}]", "label": f"Demand {dname}", "group": "demand", "sense": "ge",
                             "rhs": amount, "terms": [{"var": f"alloc[{rid},{did}]", "coef": 1} for rid in rids]}
        if t.unmet_demand == "soft":
            c.update({"kind": "soft", "weight": max(0.0, weight), "penalty": "per_unit"})
        cons.append(c)
    obj_terms: list[dict[str, Any]] = []
    missing_cost = 0
    for (rname, cap, uc, ec), rid in zip(resources, rids, strict=True):
        terms = [{"var": f"alloc[{rid},{did}]", "coef": 1} for did in dids]
        if expandable:
            terms.append({"var": f"expand[{rid}]", "coef": -1})
        if rid in openable:
            terms.append({"var": f"open[{rid}]", "coef": -cap})
            fc = fixed_by_label[rname]
            if fc:
                obj_terms.append({"var": f"open[{rid}]", "coef": fc})
            if expandable:  # extra capacity only on a used resource; more than the total demand is never needed
                cons.append({"name": f"expand_if_open[{rid}]", "label": f"{rname}: expansion only if used",
                             "group": "capacity", "sense": "le", "rhs": 0,
                             "terms": [{"var": f"expand[{rid}]", "coef": 1}, {"var": f"open[{rid}]", "coef": -total_demand}]})
        cons.append({"name": f"capacity[{rid}]", "label": f"Capacity {rname}", "group": "capacity", "sense": "le",
                     "rhs": 0 if rid in openable else cap, "terms": terms})
        if uc is not None:
            obj_terms += [{"var": f"alloc[{rid},{did}]", "coef": uc} for did in dids if uc != 0]
        elif t.unit_cost_column:
            missing_cost += 1
        if expandable:
            if ec is None:
                cons.append({"name": f"no_expand[{rid}]", "label": f"{rname}: expansion cost unknown, no expansion",
                             "group": "capacity", "sense": "le", "rhs": 0, "terms": [{"var": f"expand[{rid}]", "coef": 1}]})
            elif ec != 0:
                obj_terms.append({"var": f"expand[{rid}]", "coef": ec})
    if openable and t.max_open_resources is not None:
        cons.append({"name": "max_open", "label": f"At most {t.max_open_resources} resource(s) used", "group": "capacity",
                     "sense": "le", "rhs": t.max_open_resources,
                     "terms": [{"var": f"open[{rid}]", "coef": 1} for rid in openable]})
    objectives = [{"name": "cost", "label": "Allocation, expansion and fixed cost", "sense": "minimize",
                   "terms": obj_terms}] if obj_terms else []
    extra_sets = [{"name": "openable", "members": [{"id": rid, "label": r[0]} for r, rid in zip(resources, rids)
                                                   if rid in openable]}] if openable else []
    model = OptimizationModel.model_validate({
        "name": "Resource allocation" + (" and capacity planning" if expandable or openable else ""),
        "description": f"Demands from '{demand.table_id}', capacities from '{capacity.table_id}'.",
        "sets": [{"name": "resources", "members": [{"id": i, "label": r[0]} for i, r in zip(rids, resources)]},
                 {"name": "demands", "members": [{"id": i, "label": d[0]} for i, d in zip(dids, demands)]},
                 *extra_sets],
        "variables": variables, "constraints": cons, "objectives": objectives})
    notes.insert(0, f"{len(resources)} resource(s), {len(demands)} demand(s); unmet demand is {t.unmet_demand}"
                    + (f" (penalty per unit from '{t.demand_penalty_column}', default {t.default_unmet_penalty:g})"
                       if t.unmet_demand == "soft" else "") + ".")
    if missing_pen:
        notes.append(f"{missing_pen} demand(s) have no penalty value; the default {t.default_unmet_penalty:g} is used.")
    if missing_cost:
        notes.append(f"{missing_cost} resource(s) have no unit cost; their allocations carry no cost (stated, not 0 "
                     "by assumption: the cost column is blank there).")
    if fixed:
        always = len(resources) - len(openable)
        notes.append(f"Capacity planning: {len(openable)} resource(s) have a fixed cost and are used only if chosen"
                     + (f" (at most {t.max_open_resources})" if t.max_open_resources is not None else "") + "."
                     + (f" {always} resource(s) have no fixed cost value and are treated as already available, without "
                        "an activation decision." if always else ""))
    if not obj_terms:
        notes.append("No cost data: the model only minimises unmet demand (soft) or checks feasibility (hard).")
    return TemplateResult(model=model, source=f"allocation template on '{demand.table_id}' and '{capacity.table_id}'",
                          notes=notes)


# ---------------------------------------------------------------- 3. workload balancing
def workload(t: WorkloadTemplate, table: LoadedTable) -> TemplateResult:
    df = table.df
    _check_rows(df, "task", 2000)
    _require(df, t.task_id_column, "task id")
    _require(df, t.effort_column, "effort")
    labels = _labels(df, t.task_id_column, "Task")
    effort = _numbers(df, t.effort_column)
    tasks = [(labels[i], effort[i]) for i in range(df.height) if effort[i] is not None]
    notes: list[str] = []
    if len(tasks) < df.height:
        notes.append(f"{df.height - len(tasks)} task(s) have no numeric effort and are left out.")
    if not tasks:
        raise ValidationFailed("No task has a numeric effort", code="no_rows")
    if any(e < 0 for _t, e in tasks):
        raise ValidationFailed("Efforts must not be negative", code="negative_values")
    _unique_ids([w.id for w in t.workers], "worker")
    if len(tasks) * len(t.workers) > MAX_PAIRS:
        raise ValidationFailed("Too many task x worker pairs for the template", code="table_too_large")
    used: set[str] = set()
    tids = [slug(name, used) for name, _e in tasks]
    total = sum(e for _t, e in tasks)
    cap_total = sum(w.capacity for w in t.workers)
    cons: list[dict[str, Any]] = []
    for (name, _e), tid in zip(tasks, tids, strict=True):
        cons.append({"name": f"assign[{tid}]", "label": f"{name} assigned once", "group": "each task once",
                     "sense": "eq", "rhs": 1, "terms": [{"var": f"x[{tid},{w.id}]", "coef": 1} for w in t.workers]})
    for w in t.workers:
        load = [{"var": f"x[{tid},{w.id}]", "coef": e} for (_n, e), tid in zip(tasks, tids, strict=True) if e != 0]
        cons.append({"name": f"ratio[{w.id}]", "label": f"{w.label or w.id}: load <= capacity x peak ratio",
                     "group": "peak ratio", "sense": "le", "rhs": 0,
                     "terms": [*load, {"var": "peak_ratio", "coef": -w.capacity}]})
        target = _r(total * w.capacity / cap_total)
        cons.append({"name": f"share[{w.id}]", "label": f"{w.label or w.id}: deviation from fair share {target:g}",
                     "group": "fair share", "sense": "eq", "rhs": target,
                     "terms": [*load, {"var": f"over[{w.id}]", "coef": -1}, {"var": f"under[{w.id}]", "coef": 1}]})
        if t.enforce_capacity:
            cons.append({"name": f"capacity[{w.id}]", "label": f"{w.label or w.id}: capacity {w.capacity:g}",
                         "group": "capacity", "sense": "le", "rhs": w.capacity, "terms": load or
                         [{"var": f"x[{tids[0]},{w.id}]", "coef": 0}]})
    model = OptimizationModel.model_validate({
        "name": "Workload balancing",
        "description": f"Tasks from '{table.table_id}' (effort '{t.effort_column}') over {len(t.workers)} workers.",
        "sets": [{"name": "tasks", "members": [{"id": i, "label": n} for i, (n, _e) in zip(tids, tasks)]},
                 {"name": "workers", "members": [{"id": w.id, "label": w.label} for w in t.workers]}],
        "variables": [{"name": "x", "label": "Assign", "kind": "binary", "index_sets": ["tasks", "workers"]},
                      {"name": "peak_ratio", "label": "Largest load / capacity", "kind": "continuous", "lower": 0},
                      {"name": "over", "label": "Above fair share", "kind": "continuous", "lower": 0,
                       "index_sets": ["workers"]},
                      {"name": "under", "label": "Below fair share", "kind": "continuous", "lower": 0,
                       "index_sets": ["workers"]}],
        "constraints": cons,
        "objectives": [
            {"name": "peak", "label": "Largest load / capacity", "sense": "minimize",
             "terms": [{"var": "peak_ratio", "coef": 1}], "priority": 0},
            {"name": "deviation", "label": "Total deviation from fair shares", "sense": "minimize", "priority": 1,
             "terms": [*({"var": f"over[{w.id}]", "coef": 1} for w in t.workers),
                       *({"var": f"under[{w.id}]", "coef": 1} for w in t.workers)]}],
        "multi_objective": "lexicographic"})
    notes.insert(0, f"{len(tasks)} task(s), total effort {total:g}, capacity {cap_total:g}; fair share = effort x "
                    "capacity / total capacity.")
    if t.enforce_capacity and total > cap_total:
        notes.append("Total effort exceeds total capacity: with capacity enforced the model is infeasible.")
    return TemplateResult(model=model, source=f"workload template on table '{table.table_id}'", notes=notes)


# ---------------------------------------------------------------- 4. capacity from a scheduling model
def _patterns(work_days: int, max_consecutive: int) -> list[tuple[int, ...]]:
    out = []
    for mask in range(128):
        bits = tuple((mask >> (6 - d)) & 1 for d in range(7))
        if sum(bits) != work_days:
            continue
        if work_days == 7:
            run = 7
        else:
            run, cur = 0, 0
            for b in bits + bits:
                cur = cur + 1 if b else 0
                run = max(run, cur)
        if run <= max_consecutive:
            out.append(bits)
    return out


def _pattern_label(bits: tuple[int, ...]) -> str:
    return " ".join(WEEKDAYS[d] for d in range(7) if bits[d])


def schedule_capacity(t: ScheduleCapacityTemplate, problem: SchedulingProblem, model_name: str) -> TemplateResult:
    idx = build_index(problem)
    max_c = problem.rules.max_consecutive_days
    work_days = t.work_days_per_week if t.work_days_per_week is not None else min(5, max_c)
    patterns = _patterns(work_days, max_c)
    if not patterns:
        raise ValidationFailed(f"No weekly pattern with {work_days} working days respects the maximum of {max_c} "
                               "consecutive days", code="no_patterns")
    req: dict[tuple[int, int], int] = {}
    present = sorted(set(idx.weekday))
    for (d, s), cell in idx.cells.items():
        key = (s, idx.weekday[d])
        req[key] = max(req.get(key, 0), cell.required)
    shifts = [s for s in range(len(idx.shifts)) if any(req.get((s, w), 0) > 0 for w in range(7))]
    if not shifts:
        raise ValidationFailed("The scheduling model has no staffing demand", code="no_demand")
    pids = ["".join(str(b) for b in p) for p in patterns]
    sids = [idx.shifts[s].id for s in shifts]
    cons: list[dict[str, Any]] = []
    for s, sid in zip(shifts, sids, strict=True):
        for w in present:
            need = req.get((s, w), 0)
            if need <= 0:
                continue
            terms = [{"var": f"staff[{sid},{pid}]", "coef": 1} for pid, p in zip(pids, patterns) if p[w]]
            cons.append({"name": f"cover[{sid},{WEEKDAYS[w]}]", "label": f"{idx.shifts[s].name} on {WEEKDAYS[w]}: "
                         f"at least {need} on duty", "group": "coverage", "sense": "ge", "rhs": need, "terms": terms})
    obj_terms = []
    for s, sid in zip(shifts, sids, strict=True):
        cost = 1.0 if t.cost == "headcount" else _r(round(idx.weighted_load(s) * work_days, 2))
        obj_terms += [{"var": f"staff[{sid},{pid}]", "coef": cost} for pid in pids]
    ub = max(sum(req.get((s, w), 0) for w in range(7)) for s in shifts)
    model = OptimizationModel.model_validate({
        "name": f"Capacity plan for {model_name}"[:200],
        "description": "Minimum staff per shift on weekly work patterns that cover the demand of each weekday.",
        "sets": [{"name": "shifts", "members": [{"id": sid, "label": idx.shifts[s].name}
                                                for s, sid in zip(shifts, sids)]},
                 {"name": "patterns", "members": [{"id": pid, "label": _pattern_label(p)}
                                                  for pid, p in zip(pids, patterns)]}],
        "variables": [{"name": "staff", "label": "People on pattern", "kind": "integer", "lower": 0, "upper": ub,
                       "index_sets": ["shifts", "patterns"]}],
        "constraints": cons,
        "objectives": [{"name": "staff_cost", "label": "Headcount" if t.cost == "headcount"
                        else "Weekly weighted hours", "sense": "minimize", "terms": obj_terms}]})
    notes = [
        f"Honoured: each weekday's demand (the largest minimum staffing of that weekday in the {problem.days}-day "
        f"horizon), {work_days} working days per person per week, and at most {max_c} consecutive days "
        "(weekly patterns repeat, so runs wrap around the week).",
        "Not modelled: individual availability, absences, part-time (FTE), qualifications per person, minimum rest "
        "between different shift types (each person works one shift type), maximum staffing and fairness. The result "
        "is a lower-level capacity estimate, not a schedule; the Scheduling Lab solves the full model.",
    ]
    for s, sid in zip(shifts, sids, strict=True):
        quals = set(idx.shifts[s].required_qualifications)
        qualified = [e for e in problem.employees if quals <= set(e.qualifications)]
        notes.append(f"Shift '{idx.shifts[s].name}': {len(qualified)} employee(s) in the model are qualified "
                     f"({sum(e.fte for e in qualified):g} FTE); they may also be needed on other shifts.")
    if len(present) < 7:
        notes.append("The horizon does not contain every weekday; missing weekdays have no demand here.")
    return TemplateResult(model=model, source=f"scheduling capacity template on '{model_name}'", notes=notes)


# ---------------------------------------------------------------- 5. selection with Rule Builder rules
def _internal(df: pl.DataFrame) -> pl.DataFrame:
    return df.select([pl.nth(i).alias(internal_name(i)) for i in range(df.width)]).with_row_index("__wf_row")


def selection(t: SelectionTemplate, table: LoadedTable, rules: list[Rule],
              load_reference: Callable[[str, str], pl.DataFrame | None]) -> TemplateResult:
    df = table.df
    _check_rows(df, "selection")
    _require(df, t.row_label_column, "row label")
    _require(df, t.value_column, "value")
    for col, _lim in t.budgets:
        _require(df, col, "budget")
    labels = _labels(df, t.row_label_column, "Row")
    used: set[str] = set()
    rids = [slug(lab, used) for lab in labels]
    var = [f"pick[{r}]" for r in rids]
    values = _numbers(df, t.value_column)
    unknown_rows = {i for i, v in enumerate(values) if v is None}
    cons: list[dict[str, Any]] = []
    for k, (col, lim) in enumerate(t.budgets):
        nums = _numbers(df, col)
        unknown_rows |= {i for i, v in enumerate(nums) if v is None}
        terms = [{"var": var[i], "coef": v} for i, v in enumerate(nums) if v is not None and v != 0]
        if terms:
            cons.append({"name": f"budget_{k + 1}", "label": f"Sum of '{col}' <= {lim:g}", "group": "budget",
                         "sense": "le", "rhs": lim, "terms": terms})
    if t.min_selected is not None:
        cons.append({"name": "min_selected", "label": f"At least {t.min_selected} rows", "group": "count", "sense": "ge",
                     "rhs": t.min_selected, "terms": [{"var": v, "coef": 1} for v in var]})
    if t.max_selected is not None:
        cons.append({"name": "max_selected", "label": f"At most {t.max_selected} rows", "group": "count", "sense": "le",
                     "rhs": t.max_selected, "terms": [{"var": v, "coef": 1} for v in var]})
    notes = [f"{df.height} rows; maximise the sum of '{t.value_column}' over chosen rows."]
    if unknown_rows:
        cons.append({"name": "unknown_values", "label": "Rows with a blank value or budget figure cannot be chosen",
                     "group": "data", "sense": "le", "rhs": 0,
                     "terms": [{"var": var[i], "coef": 1} for i in sorted(unknown_rows)]})
        notes.append(f"{len(unknown_rows)} row(s) have a blank value or budget figure and cannot be chosen (unknown, not 0).")
    sets: list[dict[str, Any]] = [{"name": "rows", "members": [{"id": r, "label": lab} for r, lab in zip(rids, labels)]}]
    variables: list[dict[str, Any]] = [{"name": "pick", "label": "Choose", "kind": "binary", "index_sets": ["rows"]}]
    mappings: list[RuleMapping] = []
    if t.use_rules:
        wanted = set(t.rule_ids)
        for rule in rules:
            if wanted and rule.id not in wanted:
                continue
            if rule.binding.table_id != table.table_id or (rule.binding.file_id != t.table.file_id):
                if wanted:
                    mappings.append(RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=False,
                                                reason="The rule is bound to another table."))
                continue
            if not rule.enabled:
                mappings.append(RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=False, reason="Disabled."))
                continue
            mappings.append(_map_rule(rule, df, var, cons, sets, variables, load_reference, len(mappings)))
        if mappings:
            notes.append(f"Rule Builder: {sum(m.mapped for m in mappings)} of {len(mappings)} rule(s) mapped. A rule "
                         "applies to the chosen rows: the chosen subset must pass it (soft rules add their penalty).")
    model = OptimizationModel.model_validate({
        "name": "Selection from table",
        "description": f"Choose rows of '{table.table_id}' maximising '{t.value_column}'.",
        "sets": sets, "variables": variables, "constraints": cons,
        "objectives": [{"name": "value", "label": f"Total {t.value_column}", "sense": "maximize",
                        "terms": [{"var": var[i], "coef": v} for i, v in enumerate(values) if v is not None and v != 0]
                        or [{"var": var[0], "coef": 0}]}]})
    return TemplateResult(model=model, source=f"selection template on table '{table.table_id}'", notes=notes,
                          rule_mappings=mappings)


def _map_order_aggregate(rule: Rule, body: AggregateRule, df: pl.DataFrame, compiled: Any, var: list[str],
                         cons: list[dict[str, Any]], sets: list[dict[str, Any]], variables: list[dict[str, Any]],
                         base: str, k: int) -> RuleMapping:
    """Hard min/max/mean/distinct_count rules, mapped exactly to the rule engine's semantics on the chosen rows:

    - nulls are ignored; a min/max/mean over no non-null value is null and the rule fails;
    - distinct_count ignores nulls and is 0 for no value;
    - without group_by the rule always applies (an empty choice is evaluated too); with group_by it applies only
      to groups that have a chosen row (``y_g`` = the group exists, linked both ways to the rows).
    Each case is checked against ``evaluate_rule`` by brute force in the tests."""
    frame = _internal(df)
    if compiled.when is not None:
        frame = frame.filter(compiled.when)
    col = internal_name(df.columns.index(body.column)) if body.column else None
    frame = frame.with_columns(pl.col(col).alias("__wf_val") if col else pl.lit(None).alias("__wf_val"))
    keys = [internal_name(df.columns.index(g)) for g in body.group_by]
    if keys:
        grouped = frame.group_by(keys, maintain_order=True).agg(pl.col("__wf_row"), pl.col("__wf_val"))
        groups = list(zip(grouped.get_column("__wf_row").to_list(), grouped.get_column("__wf_val").to_list()))
    else:
        groups = [(frame.get_column("__wf_row").to_list(), frame.get_column("__wf_val").to_list())]
    agg, op, c = body.aggregate, body.op, body.value
    cmp = {"le": lambda a: a <= c, "lt": lambda a: a < c, "ge": lambda a: a >= c, "gt": lambda a: a > c,
           "eq": lambda a: a == c}[op]
    names: list[str] = []
    fam = f"grp{k + 1}_{base[-8:]}"
    if keys:
        sets.append({"name": f"g{k + 1}_{base[-8:]}", "label": f"Groups of {rule.name}"[:200],
                     "members": [{"id": f"g{g + 1}"} for g in range(len(groups))]})
        variables.append({"name": fam, "label": f"{rule.name}: group has a chosen row"[:200], "kind": "binary",
                          "index_sets": [f"g{k + 1}_{base[-8:]}"]})
    zfam = f"val{k + 1}_{base[-8:]}"
    zmembers: list[dict[str, Any]] = []

    def add(name: str, label: str, terms: list[dict[str, Any]], sense: str, ycoef: float, g: int) -> None:
        """terms + ycoef * y_g  <sense>  0, with y_g = 1 when the rule has no group_by."""
        rhs = 0.0
        terms = list(terms)
        if ycoef:
            if keys:
                terms.append({"var": f"{fam}[g{g + 1}]", "coef": ycoef})
            else:
                rhs = -ycoef
        if not terms:
            if not {"le": 0 <= rhs, "ge": 0 >= rhs, "eq": rhs == 0}[sense]:
                # 0 <sense> rhs is false: no choice can satisfy it; keep it so the model reports infeasibility.
                terms = [{"var": var[0], "coef": 0}]
            else:
                return
        cons.append({"name": name, "label": label[:200], "group": "rules", "sense": sense, "rhs": rhs,
                     "terms": terms})
        names.append(name)

    for g, (rows, vals) in enumerate(groups):
        tag = f"{base}[g{g + 1}" if keys else f"{base}["
        if keys:
            y = f"{fam}[g{g + 1}]"
            for i in rows:
                cons.append({"name": f"{tag}_l{i}]", "label": f"{rule.name}: group {g + 1} link",
                             "group": "rule links", "sense": "le", "rhs": 0,
                             "terms": [{"var": var[i], "coef": 1}, {"var": y, "coef": -1}]})
            cons.append({"name": f"{tag}_u]", "label": f"{rule.name}: group {g + 1} exists only if chosen",
                         "group": "rule links", "sense": "le", "rhs": 0,
                         "terms": [{"var": y, "coef": 1}, *({"var": var[i], "coef": -1} for i in rows)]})
        nonnull = [(i, float(v)) for i, v in zip(rows, vals) if v is not None] if agg != "distinct_count" else []
        if agg in ("min", "max"):
            # max <= c / < c, min >= c / > c: every chosen value must satisfy it, and one must exist.
            # max >= c / > c, min <= c / < c: one chosen value must satisfy it.
            # eq: values beyond c are excluded and one value equal to c must be chosen.
            every = (agg == "max" and op in ("le", "lt")) or (agg == "min" and op in ("ge", "gt"))
            if op == "eq":
                beyond = [i for i, v in nonnull if (v > c if agg == "max" else v < c)]
                witness = [i for i, v in nonnull if v == c]
            elif every:
                beyond = [i for i, v in nonnull if not cmp(v)]
                witness = [i for i, v in nonnull if cmp(v)]
            else:
                beyond, witness = [], [i for i, v in nonnull if cmp(v)]
            if beyond:
                add(f"{tag}_x]", f"{rule.name}: rows that would break the {agg}", [{"var": var[i], "coef": 1}
                                                                                      for i in beyond], "le", 0, g)
            add(f"{tag}_w]", f"{rule.name}: a chosen row must give the {agg}",
                [{"var": var[i], "coef": 1} for i in witness], "ge", -1, g)
        elif agg == "mean":
            add(f"{tag}_m]", f"{rule.name}: mean of chosen values {op} {c:g}",
                [{"var": var[i], "coef": v - c} for i, v in nonnull if v != c] or [], op, 0, g)
            add(f"{tag}_n]", f"{rule.name}: a chosen non-blank value must exist",
                [{"var": var[i], "coef": 1} for i, _v in nonnull], "ge", -1, g)
        else:  # distinct_count
            by_value: dict[Any, list[int]] = {}
            for i, v in zip(rows, vals):
                if v is not None:
                    by_value.setdefault(v, []).append(i)
            zterms = []
            for u, members in enumerate(by_value.values()):
                zid = f"g{g + 1}v{u + 1}"
                zmembers.append({"id": zid})
                z = f"{zfam}[{zid}]"
                zterms.append({"var": z, "coef": 1})
                for i in members:  # z = OR of the rows holding this value, exactly
                    cons.append({"name": f"{tag}_z{u + 1}_{i}]", "label": f"{rule.name}: value link",
                                 "group": "rule links", "sense": "le", "rhs": 0,
                                 "terms": [{"var": var[i], "coef": 1}, {"var": z, "coef": -1}]})
                cons.append({"name": f"{tag}_zu{u + 1}]", "label": f"{rule.name}: value counted only if chosen",
                             "group": "rule links", "sense": "le", "rhs": 0,
                             "terms": [{"var": z, "coef": 1}, *({"var": var[i], "coef": -1} for i in members)]})
            sense, rhs = {"le": ("le", c), "ge": ("ge", c), "eq": ("eq", c),
                          "lt": ("le", float(math.ceil(c) - 1)), "gt": ("ge", float(math.floor(c) + 1))}[op]
            if op == "eq" and c != round(c):
                add(f"{tag}_d]", f"{rule.name}: no whole count equals {c:g}", [], "le", 1, g)
            else:
                add(f"{tag}_d]", f"{rule.name}: distinct values {sense} {rhs:g}", zterms, sense, -rhs, g)
    if zmembers:
        sets.append({"name": f"v{k + 1}_{base[-8:]}", "label": f"Distinct values of {rule.name}"[:200],
                     "members": zmembers})
        variables.append({"name": zfam, "label": f"{rule.name}: value is among the chosen rows"[:200],
                          "kind": "binary", "index_sets": [f"v{k + 1}_{base[-8:]}"]})
    scope = (f"per group of {', '.join(body.group_by)} that has a chosen row" if keys
             else "over the whole choice (an empty choice is evaluated too)")
    return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=True, constraints=names,
                       reason=f"{agg} of {body.column or 'rows'} over the chosen rows {op} {c:g}, {scope}; blank values "
                              "are ignored as the rule engine ignores them, and a group with no value fails "
                              f"{'nothing' if agg == 'distinct_count' else 'the rule'}.")


def _rule_name(rule: Rule) -> str:
    return "rule_" + re.sub(r"[^A-Za-z0-9]", "", rule.id)[-16:]


def _map_rule(rule: Rule, df: pl.DataFrame, var: list[str], cons: list[dict[str, Any]], sets: list[dict[str, Any]],
              variables: list[dict[str, Any]], load_reference: Callable[[str, str], pl.DataFrame | None],
              k: int) -> RuleMapping:
    def no(reason: str) -> RuleMapping:
        return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=False, reason=reason)

    base = _rule_name(rule)
    soft = rule.constraint == "soft"
    body = rule.body
    if isinstance(body, (RowRule, ReferenceRule)) or (isinstance(body, UniqueRule) and not soft):
        ref = None
        if isinstance(body, ReferenceRule):
            ref = load_reference(body.reference.file_id, body.reference.table_id)
            if ref is None:
                return no("The reference table is not available.")
        if isinstance(body, UniqueRule):
            res = evaluate_rule(rule, df, max_violations=RULE_SAMPLE_LIMIT)
            if res.status == "error":
                return no(f"The rule does not compile on this table: {(res.error or {}).get('message', '')}")
            frame = _internal(df)
            keys = [internal_name(df.columns.index(cname)) for cname in body.columns]
            if body.ignore_nulls:
                frame = frame.filter(pl.all_horizontal([pl.col(c).is_not_null() for c in keys]))
            groups = frame.group_by(keys, maintain_order=True).agg(pl.col("__wf_row")).get_column("__wf_row").to_list()
            names = []
            for g, rows in enumerate(gr for gr in groups if len(gr) > 1):
                name = f"{base}[d{g + 1}]"
                cons.append({"name": name, "label": f"{rule.name}: at most one of a duplicated key", "group": "rules",
                             "sense": "le", "rhs": 1, "terms": [{"var": var[i], "coef": 1} for i in rows]})
                names.append(name)
            return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=True, constraints=names,
                               reason="Unique rule: at most one chosen row per duplicated key." if names else
                               "Unique rule: no duplicated key, so no constraint is needed.")
        res = evaluate_rule(rule, df, reference_df=ref, max_violations=RULE_SAMPLE_LIMIT)
        if res.status == "error":
            return no(f"The rule does not compile on this table: {(res.error or {}).get('message', '')}")
        if res.violations_truncated:
            return no(f"{res.violation_count} rows violate the rule, more than {RULE_SAMPLE_LIMIT} the mapping handles.")
        bad = sorted({v.row_index for v in res.violations if v.row_index is not None})
        if not bad:
            return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=True,
                               reason="Every row passes the rule, so any choice passes it; no constraint is needed.")
        c: dict[str, Any] = {"name": base, "label": f"{rule.name}: rows failing the rule", "group": "rules",
                             "sense": "le", "rhs": 0, "terms": [{"var": var[i], "coef": 1} for i in bad]}
        if soft:
            c.update({"kind": "soft", "weight": rule.weight, "penalty": "per_unit"})
        cons.append(c)
        how = (f"each chosen failing row costs {rule.weight:g} (the rule's penalty per violation)" if soft else
               "rows that fail it cannot be chosen")
        return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=True, constraints=[base],
                           reason=f"{len(bad)} row(s) fail this {body.kind} rule; {how}.")
    if isinstance(body, UniqueRule):
        return no("Soft unique rules are not mapped: their penalty counts every row of a duplicated key, which is "
                  "not linear in the choice.")
    assert isinstance(body, AggregateRule)
    if body.op == "ne":
        return no("'not equal' is not a convex condition; it is not mapped.")
    compiled = compile_rule(body, df.schema)
    if compiled.errors:
        return no("The rule does not compile on this table: " + " ".join(compiled.errors))
    if body.aggregate not in ("sum", "count"):
        if soft:
            return no(f"Soft '{body.aggregate}' rules are not mapped: their penalty per violated group needs a "
                      "violation indicator per group, which this template does not build. Hard rules are mapped.")
        if body.aggregate == "mean" and body.op not in ("le", "ge"):
            return no("Mean rules are mapped only with <= or >=: strict or exact comparison of a mean is not "
                      "linear without a tolerance, and a tolerance would change the rule.")
        return _map_order_aggregate(rule, body, df, compiled, var, cons, sets, variables, base, k)
    frame = _internal(df)
    if compiled.when is not None:
        frame = frame.filter(compiled.when)
    if body.column is None:
        coef_expr = pl.lit(1.0)
    elif body.aggregate == "count":
        coef_expr = pl.col(internal_name(df.columns.index(body.column))).is_not_null().cast(pl.Float64)
    else:
        coef_expr = pl.col(internal_name(df.columns.index(body.column))).cast(pl.Float64).fill_null(0.0)
    frame = frame.with_columns(coef_expr.alias("__wf_coef"))
    keys = [internal_name(df.columns.index(g)) for g in body.group_by]
    if keys:
        grouped = frame.group_by(keys, maintain_order=True).agg(pl.col("__wf_row"), pl.col("__wf_coef"))
        groups = list(zip(grouped.get_column("__wf_row").to_list(), grouped.get_column("__wf_coef").to_list()))
    else:
        groups = [(frame.get_column("__wf_row").to_list(), frame.get_column("__wf_coef").to_list())]
    all_coefs = [x for _r, cs in groups for x in cs]
    integral = all(abs(x - round(x)) < 1e-9 for x in all_coefs)
    v = body.value
    if body.op in ("lt", "gt") and not integral:
        return no("Strict comparisons are mapped only when the summed values are whole numbers.")
    op_map = {"le": ("le", v), "ge": ("ge", v), "eq": ("eq", v),
              "lt": ("le", float(math.ceil(v) - 1)), "gt": ("ge", float(math.floor(v) + 1))}
    sense, rhs = op_map[body.op]
    names: list[str] = []
    extra: dict[str, Any] = {"kind": "soft", "weight": rule.weight, "penalty": "per_violation"} if soft else {}
    if not keys:
        rows, cs = groups[0]
        terms = [{"var": var[i], "coef": x} for i, x in zip(rows, cs) if x != 0]
        if not terms:
            ok = {"le": 0 <= rhs, "ge": 0 >= rhs, "eq": rhs == 0}[sense]
            return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=ok, reason=(
                "No row contributes to the aggregate, so the rule holds for every choice." if ok else
                "No row contributes to the aggregate and the rule fails for every choice; it is reported, not mapped."))
        cons.append({"name": base, "label": f"{rule.name}", "group": "rules", "sense": sense, "rhs": rhs,
                     "terms": terms, **extra})
        return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=True, constraints=[base],
                           reason=f"{body.aggregate} over the chosen rows {sense} {rhs:g}.")
    set_name = f"g{k + 1}_{base[-8:]}"
    fam = f"grp{k + 1}_{base[-8:]}"
    members = [{"id": f"g{g + 1}"} for g in range(len(groups))]
    sets.append({"name": set_name, "label": f"Groups of {rule.name}"[:200], "members": members})
    variables.append({"name": fam, "label": f"{rule.name}: group has a chosen row"[:200], "kind": "binary",
                      "index_sets": [set_name]})
    for g, (rows, cs) in enumerate(groups):
        y = f"{fam}[g{g + 1}]"
        for i in rows:
            cons.append({"name": f"{base}[l{g + 1}_{i}]", "label": f"{rule.name}: group {g + 1} link", "group": "rule links",
                         "sense": "le", "rhs": 0, "terms": [{"var": var[i], "coef": 1}, {"var": y, "coef": -1}]})
        cons.append({"name": f"{base}[u{g + 1}]", "label": f"{rule.name}: group {g + 1} exists only if chosen",
                     "group": "rule links", "sense": "le", "rhs": 0,
                     "terms": [{"var": y, "coef": 1}, *({"var": var[i], "coef": -1} for i in rows)]})
        terms = [{"var": var[i], "coef": x} for i, x in zip(rows, cs) if x != 0]
        if rhs != 0:
            terms.append({"var": y, "coef": -rhs})
        if not terms:
            continue
        name = f"{base}[g{g + 1}]"
        cons.append({"name": name, "label": f"{rule.name}: group {g + 1}", "group": "rules", "sense": sense, "rhs": 0,
                     "terms": terms, **extra})
        names.append(name)
    return RuleMapping(rule_id=rule.id, rule_name=rule.name, mapped=True, constraints=names,
                       reason=f"Per group of {', '.join(body.group_by)}: {body.aggregate} over chosen rows {sense} {rhs:g}, "
                              "applied only to groups with a chosen row (as the rule engine sees only existing groups).")
