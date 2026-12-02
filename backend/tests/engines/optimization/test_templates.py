"""Optimization templates: built from WorkForge data, solved to known optima; Rule Builder mapping."""

from __future__ import annotations

from datetime import datetime, timezone

import polars as pl
import pytest

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.engines.optimization import optimize
from app.engines.optimization import templates as tpl
from app.engines.scheduling.examples import example_problem
from app.models.optimization import (AllocationTemplate, AssignmentTemplate, ScheduleCapacityTemplate,
                                     SelectionTemplate, WorkerSpec, WorkloadTemplate)
from app.models.rules import Rule

REF = {"file_id": "pfl_x", "table_id": "data"}


def _table(data: dict) -> LoadedTable:
    return LoadedTable(df=pl.DataFrame(data), table_id="data", source_format="csv", column_types={})


def _vals(r):
    return {v.name: v.value for v in r.variables}


def test_assignment_template_blank_cost_forbids_pair():
    t = _table({"Agent": ["Ann", "Bo", "Cy"], "T1": [9, 6, 5], "T2": [2, 4, 8], "T3": [7, None, 1]})
    out = tpl.assignment(AssignmentTemplate(table=REF, row_label_column="Agent"), t)
    assert any("forbidden" in n for n in out.notes)
    r = optimize(out.model)
    assert r.status == "optimal" and r.objective == 9
    assert _vals(r)["x[Bo,T3]"] == 0


def test_allocation_template_soft_unmet_and_expansion():
    d = _table({"id": ["d1", "d2"], "amount": [30, 50], "penalty": [100, None]})
    c = _table({"res": ["r1", "r2"], "cap": [40, 20], "cost": [1, 3], "exp": [10, None]})
    out = tpl.allocation(AllocationTemplate(demand_table=REF, demand_id_column="id", demand_amount_column="amount",
                                            demand_penalty_column="penalty", capacity_table=REF,
                                            resource_id_column="res", capacity_column="cap", unit_cost_column="cost",
                                            expansion_cost_column="exp", default_unmet_penalty=1000), d, c)
    r = optimize(out.model)
    # 80 units: r1 40 @1, r2 20 @3 = 100; remaining 20 via expansion of r1 @ (1+10) = 220 -> 320 (cheaper than
    # unmet at 100 for d1 or 1000 for d2). r2 cannot expand (unknown expansion cost).
    assert r.status == "optimal" and r.objective == pytest.approx(320) and r.soft_penalty == 0
    assert _vals(r)["expand[r2]"] == 0


def test_workload_template_lexicographic():
    t = _table({"task": [f"t{i}" for i in range(6)], "hours": [7, 5, 4, 3, 3, 2]})
    out = tpl.workload(WorkloadTemplate(table=REF, task_id_column="task", effort_column="hours",
                                        workers=[WorkerSpec(id="w1", capacity=20), WorkerSpec(id="w2", capacity=10)]), t)
    r = optimize(out.model)
    assert r.backend == "scip" and r.status == "optimal"
    # 24 hours on capacities 20/10: best peak ratio 16/20 = 8/10 = 0.8
    assert r.stages[0].objective == pytest.approx(0.8)
    assert r.stages[1].objective == pytest.approx(0)


def test_schedule_capacity_template_uses_scheduling_model():
    problem = example_problem()
    out = tpl.schedule_capacity(ScheduleCapacityTemplate(schedule_model_id="scm_1"), problem, "Example")
    r = optimize(out.model)
    assert r.status == "optimal" and r.backend == "cp_sat"
    assert any("Not modelled" in n for n in out.notes)
    # Coverage holds for every weekday and shift (independently verified).
    assert r.verification.feasible and all(c.violation == 0 for c in r.constraints)
    # Lower bound on headcount: total weekly person-days needed / 5 days each.
    need = sum(c.rhs for c in r.constraints)
    assert r.objective >= need / 5


def test_schedule_capacity_rejects_impossible_patterns():
    problem = example_problem().model_copy(update={"rules": example_problem().rules.model_copy(
        update={"max_consecutive_days": 2})})
    with pytest.raises(ValidationFailed):
        tpl.schedule_capacity(ScheduleCapacityTemplate(schedule_model_id="s", work_days_per_week=7), problem, "x")


def _rule(rid: str, body: dict, constraint="hard", weight=1.0) -> Rule:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Rule.model_validate({"id": rid, "project_id": "prj", "version": 1, "created_at": now, "updated_at": now,
                                "explanation": "", "name": rid, "binding": REF, "constraint": constraint,
                                "weight": weight, "body": body})


def test_selection_template_maps_rules_soundly():
    t = _table({"item": ["a", "b", "c", "d", "e"], "value": [10, 9, 8, 7, 6], "cost": [4, 3, 3, 2, 2],
                "dept": ["X", "X", "Y", "Y", "Y"], "ok": [True, False, True, True, True]})
    rules = [
        _rule("rul_0000000000000001", {"kind": "row", "condition": {"type": "compare", "op": "eq",
                                                                     "left": {"type": "column", "name": "ok"},
                                                                     "right": {"type": "literal", "value": True}}}),
        _rule("rul_0000000000000002", {"kind": "aggregate", "group_by": ["dept"], "aggregate": "count", "op": "le",
                                       "value": 1}),
        _rule("rul_0000000000000003", {"kind": "aggregate", "aggregate": "mean", "column": "value", "op": "ge",
                                       "value": 1}),
    ]
    out = tpl.selection(SelectionTemplate(table=REF, row_label_column="item", value_column="value",
                                          budgets=[("cost", 7)]), t, rules, lambda f, tb: None)
    m = {x.rule_id[-1]: x for x in out.rule_mappings}
    assert m["1"].mapped and m["2"].mapped and not m["3"].mapped
    r = optimize(out.model)
    picked = {k for k, v in _vals(r).items() if k.startswith("pick") and v == 1}
    # b fails the row rule; at most one per dept; cost <= 7: a (X) + c (Y) = 18
    assert r.status == "optimal" and r.objective == 18 and picked == {"pick[a]", "pick[c]"}


def test_selection_soft_aggregate_rule_penalty_per_group():
    t = _table({"item": ["a", "b", "c"], "value": [10, 10, 10], "dept": ["X", "X", "Y"]})
    rules = [_rule("rul_0000000000000004", {"kind": "aggregate", "group_by": ["dept"], "aggregate": "count",
                                            "op": "le", "value": 1}, constraint="soft", weight=4)]
    out = tpl.selection(SelectionTemplate(table=REF, row_label_column="item", value_column="value"), t, rules,
                        lambda f, tb: None)
    r = optimize(out.model)
    # Taking all three pays one violated group (weight 4): 30 - 4 = 26 > 20
    assert r.objective == 26 and r.soft_penalty == 4
