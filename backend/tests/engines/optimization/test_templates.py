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
    # The mean rule was unmapped before mean mapping existed; it is now mapped exactly (and holds here anyway).
    assert m["1"].mapped and m["2"].mapped and m["3"].mapped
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


def _facility_brute_force(demand, caps, unit, fixed, max_open=None):
    """Brute force over which fixed-cost resources are used; the allocation per choice is an LP solved greedily
    (single product, so cheapest unit cost first is optimal)."""
    import itertools
    best = None
    names = list(caps)
    for k in range(len(names) + 1):
        for chosen in itertools.combinations(names, k):
            if max_open is not None and len(chosen) > max_open:
                continue
            avail = sorted(((unit[r], caps[r]) for r in chosen), key=lambda x: x[0])
            need, cost = demand, sum(fixed[r] for r in chosen)
            for uc, cap in avail:
                take = min(cap, need)
                cost += take * uc
                need -= take
            if need > 1e-9:
                continue
            best = cost if best is None else min(best, cost)
    return best


@pytest.mark.parametrize("max_open", [None, 1, 2])
def test_allocation_capacity_planning_with_fixed_costs_matches_brute_force(max_open):
    d = _table({"id": ["d1", "d2", "d3"], "amount": [40, 25, 35]})
    caps, unit, fixed = {"A": 60, "B": 50, "C": 100}, {"A": 2, "B": 1, "C": 3}, {"A": 100, "B": 180, "C": 50}
    c = _table({"res": list(caps), "cap": list(caps.values()), "cost": list(unit.values()), "fix": list(fixed.values())})
    out = tpl.allocation(AllocationTemplate(demand_table=REF, demand_id_column="id", demand_amount_column="amount",
                                            capacity_table=REF, resource_id_column="res", capacity_column="cap",
                                            unit_cost_column="cost", fixed_cost_column="fix", unmet_demand="hard",
                                            max_open_resources=max_open), d, c)
    r = optimize(out.model)
    assert r.status == "optimal" and r.verification.feasible
    assert r.objective == pytest.approx(_facility_brute_force(100, caps, unit, fixed, max_open))
    opened = {k for k, v in _vals(r).items() if k.startswith("open[") and v > 0.5}
    if max_open is not None:
        assert len(opened) <= max_open
    assert any("Capacity planning" in n for n in out.notes)


def test_blank_fixed_cost_means_already_available_and_is_stated():
    d = _table({"id": ["d1"], "amount": [10]})
    c = _table({"res": ["A", "B"], "cap": [10, 10], "cost": [5, 1], "fix": [None, 100]})
    out = tpl.allocation(AllocationTemplate(demand_table=REF, demand_id_column="id", demand_amount_column="amount",
                                            capacity_table=REF, resource_id_column="res", capacity_column="cap",
                                            unit_cost_column="cost", fixed_cost_column="fix", unmet_demand="hard"), d, c)
    r = optimize(out.model)
    assert r.objective == pytest.approx(50)  # A (no activation decision) at 5/unit beats opening B: 100 + 10
    assert any("already available" in n for n in out.notes)


def test_max_open_without_fixed_costs_is_refused():
    d = _table({"id": ["d1"], "amount": [10]})
    c = _table({"res": ["A"], "cap": [10]})
    with pytest.raises(ValidationFailed):
        tpl.allocation(AllocationTemplate(demand_table=REF, demand_id_column="id", demand_amount_column="amount",
                                          capacity_table=REF, resource_id_column="res", capacity_column="cap",
                                          max_open_resources=1), d, c)


def _brute_best(t, rule, values):
    """Best total value over every subset that passes ``evaluate_rule`` on the chosen rows (None if none)."""
    import itertools
    from app.engines.rule_engine import evaluate_rule
    df = t.df
    best = None
    for k in range(df.height + 1):
        for chosen in itertools.combinations(range(df.height), k):
            sub = df[list(chosen)] if chosen else df.head(0)
            if evaluate_rule(rule, sub).status != "passed":
                continue
            total = sum(values[i] for i in chosen)
            best = total if best is None or total > best else best
    return best


@pytest.mark.parametrize("agg,op", [(a, o) for a in ("min", "max", "distinct_count") for o in ("le", "lt", "ge", "gt", "eq")]
                         + [("mean", "le"), ("mean", "ge")])
@pytest.mark.parametrize("grouped", [False, True])
def test_order_aggregate_rules_map_exactly_brute_force(agg, op, grouped):
    """min/max/mean/distinct_count hard rules: the optimum over the mapped model equals the best subset that the
    rule engine itself accepts, over random tables with blanks, ties, negative values and empty groups."""
    import random
    import zlib
    rng = random.Random(zlib.crc32(f"{agg}-{op}-{grouped}".encode()))  # fixed per case, not hash() (salted)
    for trial in range(10):
        n = rng.randint(3, 5)
        vals = [rng.choice([None, 1.0, 2.0, 2.0, 3.0, 5.0, -1.0]) for _ in range(n)]
        value = [rng.randint(-2, 9) for _ in range(n)]
        dept = [rng.choice(["X", "Y", None]) for _ in range(n)]
        t = _table({"item": [f"r{i}" for i in range(n)], "value": value, "v": vals, "dept": dept})
        c = rng.choice([0, 1, 2, 2.5, 3]) if agg == "distinct_count" else rng.choice([1.0, 2.0, 2.5, 3.0])
        body = {"kind": "aggregate", "aggregate": agg, "column": "v", "op": op, "value": c,
                "group_by": ["dept"] if grouped else []}
        rule = _rule("rul_00000000000000aa", body)
        out = tpl.selection(SelectionTemplate(table=REF, row_label_column="item", value_column="value"), t, [rule],
                            lambda f, tb: None)
        assert out.rule_mappings[0].mapped, out.rule_mappings[0].reason
        expected = _brute_best(t, rule, value)
        r = optimize(out.model)
        ctx = (trial, vals, value, dept, c)
        if expected is None:
            assert r.status == "infeasible", ctx
        else:
            assert r.status == "optimal" and abs(r.objective - expected) < 1e-6, (ctx, r.status, r.objective, expected)
            picked = [i for i in range(n) if _vals(r)[f"pick[r{i}]"] > 0.5]
            from app.engines.rule_engine import evaluate_rule
            sub = t.df[picked] if picked else t.df.head(0)
            assert evaluate_rule(rule, sub).status == "passed", ctx


def test_unmappable_aggregates_are_reported_with_the_reason():
    t = _table({"item": ["a", "b"], "value": [1, 2], "v": [1.0, 2.0]})
    rules = [_rule("rul_00000000000000b1", {"kind": "aggregate", "aggregate": "mean", "column": "v", "op": "eq",
                                            "value": 1}),
             _rule("rul_00000000000000b2", {"kind": "aggregate", "aggregate": "max", "column": "v", "op": "le",
                                            "value": 1}, constraint="soft"),
             _rule("rul_00000000000000b3", {"kind": "aggregate", "aggregate": "min", "column": "v", "op": "ne",
                                            "value": 1})]
    out = tpl.selection(SelectionTemplate(table=REF, row_label_column="item", value_column="value"), t, rules,
                        lambda f, tb: None)
    m = {x.rule_id[-2:]: x for x in out.rule_mappings}
    assert not m["b1"].mapped and "tolerance" in m["b1"].reason
    assert not m["b2"].mapped and "Soft" in m["b2"].reason
    assert not m["b3"].mapped and "not equal" in m["b3"].reason
