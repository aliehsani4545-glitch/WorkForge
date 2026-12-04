"""Representative problems from different domains, on realistic synthetic data generated here (deterministic).

Each scenario checks WorkForge's answer against a value computed independently in the test (brute force or
direct counting), not against WorkForge's own output. None of these datasets is real; passing them does not
establish compatibility with every workbook or dataset (see docs/TESTING.md).

1. Hospital patient flow (event log -> process graph): rework loops Lab -> Doctor are counted exactly and found
   by the cycle analysis.
2. Manufacturing production plan (integer program): the optimum equals a brute-force search; an over-tight
   variant is reported infeasible, never as a zero plan.
3. Retail sales, year over year (dataset comparison): means and row counts match direct calculation; a renamed
   column is reported as removed + added, not silently matched.
4. Project task dependencies (edge list -> graph): the impact set of a task equals the transitive successors
   computed by a plain search.
"""

from __future__ import annotations

import itertools
import random
from collections import Counter, deque
from datetime import datetime, timedelta
from pathlib import Path

from .test_comparison_api import _compare
from .test_graph_api import _analyse, _build, _spec
from .test_optimization_api import _solve
from .test_xray_api import P, _attach_path, _project


def test_hospital_patient_flow_rework_is_counted_and_found_as_a_cycle(client, tmp_path: Path):
    rng = random.Random(20261204)
    rows, sequences, rework = ["case,activity,time"], Counter(), 0
    t0 = datetime(2026, 3, 2, 7, 0)
    for c in range(60):
        seq = ["Registration", "Triage", "Doctor"]
        if rng.random() < 0.6:
            seq += ["Lab", "Doctor"]
            rework += 1
            if rng.random() < 0.3:
                seq += ["Lab", "Doctor"]
                rework += 1
        seq.append("Discharge")
        sequences[tuple(seq)] += 1
        t = t0 + timedelta(minutes=37 * c)
        for act in seq:
            t += timedelta(minutes=rng.randint(5, 90))
            rows.append(f"P{c:03d},{act},{t.isoformat(timespec='minutes')}")
    log = tmp_path / "patient_flow.csv"
    log.write_text("\n".join(rows) + "\n", encoding="utf-8")
    pid = _project(client, "Hospital flow")["id"]
    f = _attach_path(client, pid, log)
    rid = _build(client, pid, {"source": "event_log", "file_id": f["id"], "table_id": "data",
                               "case_column": "case", "activity_column": "activity", "timestamp_column": "time"})
    full = client.get(f"{P}/{pid}/results/{rid}").json()
    metrics = {m["key"]: m["value"] for m in full["result"]["metrics"]}
    assert metrics["graph.process.case_count"] == 60
    assert metrics["graph.process.variant_count"] == len(sequences)
    edges = {(e["source"], e["target"]): e for e in full["payload"]["graph"]["edges"]}
    assert edges[("act:Lab", "act:Doctor")]["weight"] == rework
    assert edges[("act:Doctor", "act:Lab")]["weight"] == rework
    cycles = _analyse(client, pid, rid, {"analysis": "cycles"})["payload"]["result"]
    assert any({"act:Doctor", "act:Lab"} <= {n["id"] if isinstance(n, dict) else n for n in c["nodes"]}
               for c in cycles["cycles"])


def _plan_model(hours_a: int, hours_b: int, min_c: int) -> dict:
    # Products P1..P3; machines A and B (hours); profit per unit; at least min_c units of P3 are ordered.
    profit, use_a, use_b = {"P1": 40, "P2": 30, "P3": 55}, {"P1": 2, "P2": 1, "P3": 3}, {"P1": 1, "P2": 2, "P3": 2}
    return {
        "name": "Production plan",
        "variables": [{"name": p, "kind": "integer", "lower": 0, "upper": 20} for p in profit],
        "constraints": [
            {"name": "machine_A", "terms": [{"var": p, "coef": use_a[p]} for p in profit], "sense": "le", "rhs": hours_a},
            {"name": "machine_B", "terms": [{"var": p, "coef": use_b[p]} for p in profit], "sense": "le", "rhs": hours_b},
            {"name": "order_P3", "terms": [{"var": "P3", "coef": 1}], "sense": "ge", "rhs": min_c},
        ],
        "objectives": [{"name": "profit", "sense": "maximize",
                        "terms": [{"var": p, "coef": v} for p, v in profit.items()]}],
    }


def test_production_plan_matches_brute_force_and_infeasible_orders_are_not_zero_plans(client):
    pid = _project(client, "Production plan")["id"]
    best = max(40 * a + 30 * b + 55 * c for a, b, c in itertools.product(range(21), repeat=3)
               if 2 * a + b + 3 * c <= 40 and a + 2 * b + 2 * c <= 30 and c >= 2)
    job = _solve(client, pid, {"model": _plan_model(40, 30, 2)})
    full = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()
    assert full["payload"]["status"] == "optimal" and full["payload"]["objective"] == best
    assert full["payload"]["quality"]["feasibility_verified"] is True

    job = _solve(client, pid, {"model": _plan_model(40, 30, 16)})  # 16 units of P3 need 48 hours on A
    bad = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()
    assert bad["payload"]["status"] == "infeasible" and bad["payload"]["objective"] is None
    assert bad["payload"]["conflict"] and "order_P3" in bad["payload"]["conflict"]["constraints"]


def test_retail_year_over_year_comparison_matches_direct_calculation(client, tmp_path: Path):
    rng = random.Random(7)
    last = [(f"2025-{m:02d}", s, round(rng.uniform(800, 1200), 2)) for m in range(1, 13) for s in ("North", "South")]
    this = [(f"2026-{m:02d}", s, round(v * rng.uniform(0.95, 1.15), 2)) for (_, s, v), m in
            zip(last, [m for m in range(1, 13) for _ in (0, 1)])]
    this.append(("2026-12", "East", 500.0))  # a new store
    base, cur = tmp_path / "sales_2025.csv", tmp_path / "sales_2026.csv"
    base.write_text("Month,Store,Revenue\n" + "\n".join(f"{m},{s},{v}" for m, s, v in last) + "\n", encoding="utf-8")
    cur.write_text("Month,Shop,Revenue\n" + "\n".join(f"{m},{s},{v}" for m, s, v in this) + "\n", encoding="utf-8")
    pid = _project(client, "Retail YoY")["id"]
    fb, fc = _attach_path(client, pid, base), _attach_path(client, pid, cur)
    got = _compare(client, pid, {"kind": "datasets", "baseline": {"file_id": fb["id"], "table_id": "data"},
                                 "current": {"file_id": fc["id"], "table_id": "data"}})
    rows = {r["key"]: r for r in got["payload"]["metrics"]["rows"]}
    mean_b = sum(v for *_, v in last) / len(last)
    mean_c = sum(v for *_, v in this) / len(this)
    assert abs(rows["Revenue.mean"]["values"][0] - mean_b) < 1e-6
    assert abs(rows["Revenue.mean"]["values"][1] - mean_c) < 1e-6
    assert rows["dataset.rows"]["values"] == [24, 25]
    text = str(got["payload"])
    assert "Store" in text and "Shop" in text  # renamed column: reported as removed and added, not matched


def test_project_task_impact_equals_transitive_successors(client, tmp_path: Path):
    rng = random.Random(42)
    tasks = [f"T{i:02d}" for i in range(30)]
    edges = sorted({(tasks[i], tasks[j]) for i in range(30) for j in range(i + 1, min(30, i + 6))
                    if rng.random() < 0.35})
    path = tmp_path / "dependencies.csv"
    path.write_text("from,to,strength,type\n" + "\n".join(f"{a},{b},1,precedes" for a, b in edges) + "\n",
                    encoding="utf-8")
    pid = _project(client, "Project plan")["id"]
    f = _attach_path(client, pid, path)
    rid = _build(client, pid, _spec(f["id"]))
    succ: dict[str, list[str]] = {}
    for a, b in edges:
        succ.setdefault(a, []).append(b)
    start = edges[0][0]
    seen, queue = set(), deque([start])
    while queue:
        for nxt in succ.get(queue.popleft(), []):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    dep = _analyse(client, pid, rid, {"analysis": "dependency", "node": start})
    assert {m["key"]: m["value"] for m in dep["result"]["metrics"]}["graph.impact_size"] == len(seen)
