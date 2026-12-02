"""Optimization Lab scale benchmark (reproducible: fixed seeds, no network).

Usage (from the repository root):
    backend/.venv/Scripts/python.exe scripts/benchmark_optimization.py \
        [--limit 30] [--out docs/benchmarks/optimization_current.json]

Generated problems of increasing size:
* ``assignment-n``: n x n assignment, integer costs 1..100 (CP-SAT or SCIP by routing).
* ``transport-n``:  n sources x n sinks transportation LP (GLOP).
* ``knapsack-n``:   multi-dimensional 0/1 knapsack with 3 budgets (CP-SAT).
* ``balance-n``:    n tasks over n/5 workers, minimise the peak load (MIP, SCIP).

Every run is deterministic (one worker, seed 0). The script records the honest status label, objective,
best bound, gap, solve time and whether the independent evaluator accepted the solution.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import platform
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

with contextlib.redirect_stdout(sys.stderr):  # OR-Tools prints DLL loads on import
    from app.engines.optimization import ENGINE_VERSION, optimize
    from app.models.optimization import AnalysisOptions, OptimizationModel, SolverSettings


def _var(name, kind="continuous", lower=0.0, upper=None, index_sets=()):
    return {"name": name, "kind": kind, "lower": lower, "upper": upper, "index_sets": list(index_sets)}


def _row(name, terms, sense, rhs):
    return {"name": name, "terms": [{"var": v, "coef": c} for v, c in terms], "sense": sense, "rhs": rhs}


def _set(name, n, prefix):
    return {"name": name, "members": [{"id": f"{prefix}{i}"} for i in range(n)]}


def assignment(n: int) -> OptimizationModel:
    rng = random.Random(n)
    cost = [[rng.randint(1, 100) for _ in range(n)] for _ in range(n)]
    rows = [_row(f"agent_{i}", [(f"x[a{i},t{j}]", 1) for j in range(n)], "eq", 1) for i in range(n)]
    rows += [_row(f"task_{j}", [(f"x[a{i},t{j}]", 1) for i in range(n)], "eq", 1) for j in range(n)]
    obj = [{"var": f"x[a{i},t{j}]", "coef": cost[i][j]} for i in range(n) for j in range(n)]
    return OptimizationModel.model_validate({
        "name": f"assignment-{n}", "sets": [_set("A", n, "a"), _set("T", n, "t")],
        "variables": [_var("x", "binary", 0, 1, ["A", "T"])], "constraints": rows,
        "objectives": [{"name": "cost", "sense": "minimize", "terms": obj}],
    })


def transport(n: int) -> OptimizationModel:
    rng = random.Random(1000 + n)
    supply = [rng.randint(50, 150) for _ in range(n)]
    total = sum(supply)
    demand = [total // n] * n
    demand[-1] += 0  # supply >= demand by construction (floor)
    cost = [[rng.randint(1, 50) for _ in range(n)] for _ in range(n)]
    rows = [_row(f"supply_{i}", [(f"f[s{i},d{j}]", 1) for j in range(n)], "le", supply[i]) for i in range(n)]
    rows += [_row(f"demand_{j}", [(f"f[s{i},d{j}]", 1) for i in range(n)], "ge", demand[j]) for j in range(n)]
    obj = [{"var": f"f[s{i},d{j}]", "coef": cost[i][j]} for i in range(n) for j in range(n)]
    return OptimizationModel.model_validate({
        "name": f"transport-{n}", "sets": [_set("S", n, "s"), _set("D", n, "d")],
        "variables": [_var("f", "continuous", 0, None, ["S", "D"])], "constraints": rows,
        "objectives": [{"name": "cost", "sense": "minimize", "terms": obj}],
    })


def knapsack(n: int) -> OptimizationModel:
    rng = random.Random(2000 + n)
    weights = [[rng.randint(5, 60) for _ in range(n)] for _ in range(3)]
    values = [rng.randint(10, 100) for _ in range(n)]
    rows = [_row(f"budget_{k}", [(f"pick[i{i}]", weights[k][i]) for i in range(n)], "le", sum(weights[k]) // 3) for k in range(3)]
    return OptimizationModel.model_validate({
        "name": f"knapsack-{n}", "sets": [_set("I", n, "i")],
        "variables": [_var("pick", "binary", 0, 1, ["I"])], "constraints": rows,
        "objectives": [{"name": "value", "sense": "maximize", "terms": [{"var": f"pick[i{i}]", "coef": values[i]} for i in range(n)]}],
    })


def balance(n: int) -> OptimizationModel:
    rng = random.Random(3000 + n)
    w = max(2, n // 5)
    effort = [rng.randint(1, 20) for _ in range(n)]
    rows = [_row(f"task_{t}", [(f"y[t{t},w{k}]", 1) for k in range(w)], "eq", 1) for t in range(n)]
    rows += [_row(f"peak_{k}", [(f"y[t{t},w{k}]", effort[t]) for t in range(n)] + [("peak", -1)], "le", 0) for k in range(w)]
    return OptimizationModel.model_validate({
        "name": f"balance-{n}", "sets": [_set("T", n, "t"), _set("W", w, "w")],
        "variables": [_var("y", "binary", 0, 1, ["T", "W"]), _var("peak", "continuous", 0, float(sum(effort)))],
        "constraints": rows,
        "objectives": [{"name": "peak", "sense": "minimize", "terms": [{"var": "peak", "coef": 1}]}],
    })


CASES = [
    ("assignment", assignment, [10, 30, 60, 100]),
    ("transport", transport, [10, 50, 100]),
    ("knapsack", knapsack, [50, 200, 1000]),
    ("balance", balance, [20, 50, 100]),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=float, default=30.0, help="time limit per solve (seconds)")
    ap.add_argument("--out", default="docs/benchmarks/optimization_current.json")
    ap.add_argument("--quick", action="store_true", help="only the smallest size of each family")
    args = ap.parse_args()
    settings = SolverSettings(time_limit_seconds=args.limit, deterministic=True, random_seed=0, workers=1)
    analysis = AnalysisOptions(sensitivity=False, diagnose_infeasibility=False)
    runs = []
    for family, gen, sizes in CASES:
        for n in sizes[:1] if args.quick else sizes:
            model = gen(n)
            t0 = time.perf_counter()
            with contextlib.redirect_stdout(sys.stderr):
                p = optimize(model, settings, analysis)
            wall = time.perf_counter() - t0
            row = {
                "problem": model.name, "family": family, "size": n, "variables": p.summary.variables,
                "constraints": p.summary.hard_constraints, "class": p.summary.problem_class, "backend": p.backend,
                "label": p.quality.label, "proven_optimal": p.quality.proven_optimal, "time_limited": p.quality.time_limited,
                "objective": p.objective, "best_bound": p.best_bound, "gap": p.gap,
                "solve_seconds": round(p.solve_seconds, 3), "wall_seconds": round(wall, 3),
                "verified": p.verification.feasible if p.verification else None,
            }
            runs.append(row)
            print(json.dumps(row), file=sys.stderr)
    out = {
        "engine_version": ENGINE_VERSION, "time_limit_seconds": args.limit, "deterministic": True, "seed": 0, "workers": 1,
        "machine": {"platform": platform.platform(), "processor": platform.processor(), "python": platform.python_version()},
        "runs": runs,
    }
    path = ROOT / args.out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
