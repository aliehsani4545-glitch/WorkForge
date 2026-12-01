"""Scheduling scale benchmark (reproducible; no network, no randomness beyond fixed seeds).

Usage (from the repository root):
    backend/.venv/Scripts/python.exe scripts/benchmark_scheduling.py --sizes 20x28,60x56,100x84,200x84 \
        --limits 10,30,60 --out docs/benchmarks/scheduling.json [--legacy REV] [--repeat]

* ``20x28`` is the built-in example problem; other sizes use ``benchmark_problem(n, days)``.
* ``--legacy REV`` also runs the solver module as it was at git revision REV (loaded with
  ``git show``), so old and new approaches are measured on the same machine and inputs. Its
  schedules are scored with the *current* objective, so objective values are comparable.
* ``--repeat`` runs every configuration twice and records whether the schedules are identical.

Every schedule is re-validated by the independent validator; violations are recorded, never hidden.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

with contextlib.redirect_stdout(sys.stderr):  # OR-Tools prints DLL loads on import
    from app.engines.scheduling import example_problem, solve
    from app.engines.scheduling.examples import benchmark_problem
    from app.engines.scheduling.heuristic import objective_value
    from app.engines.scheduling.index import build_index
    from app.engines.scheduling.metrics import compute_metrics, validate
    from app.models.scheduling import SolverOptions


def problem_for(size: str):
    n, days = (int(x) for x in size.split("x"))
    if (n, days) == (20, 28):
        return example_problem()
    return benchmark_problem(n, days)


def load_legacy(rev: str):
    src = subprocess.run(["git", "show", f"{rev}:backend/app/engines/scheduling/solver.py"], cwd=ROOT,
                         check=True, capture_output=True, text=True, encoding="utf-8").stdout
    path = ROOT / "backend" / ".benchmark_legacy_solver.py"
    path.write_text(src, encoding="utf-8")
    try:
        spec = importlib.util.spec_from_file_location("legacy_solver", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["legacy_solver"] = mod  # dataclasses look the module up while the class is created
        spec.loader.exec_module(mod)
    finally:
        path.unlink(missing_ok=True)
    return mod.solve


def measure(label: str, solver, size: str, limit: float) -> dict:
    problem = problem_for(size)
    idx = build_index(problem)
    t = time.perf_counter()
    r = solver(problem, SolverOptions(time_limit_seconds=limit))
    wall = time.perf_counter() - t
    grid = [[None] * idx.days for _ in idx.employees]
    for a in r.assignments:
        grid[idx.emp_pos[a.employee_id]][a.day] = idx.shift_pos[a.shift_id]
    violations, shortfalls = validate(idx, r.assignments)
    _, f = compute_metrics(idx, r.assignments) if r.assignments else (None, None)
    opt = getattr(r, "optimisation", None)
    digest = hashlib.sha256(json.dumps([a.model_dump() for a in r.assignments]).encode()).hexdigest()[:16]
    return {
        "solver": label, "size": size, "employees": len(idx.employees), "days": idx.days, "limit_s": limit,
        "wall_s": round(wall, 1), "status": str(r.status), "quality": str(opt.quality) if opt else None,
        "assignments": len(r.assignments), "hard_violations": len(violations), "coverage_shortfalls": len(shortfalls),
        "objective": objective_value(idx, grid) if r.assignments else None,
        "lower_bound": opt.lower_bound if opt else None, "gap_percent": opt.gap_percent if opt else None,
        "construction_objective": opt.construction_objective if opt else None,
        "mean_abs_dev": f.mean_abs_deviation if f else None, "max_abs_dev": f.max_abs_deviation if f else None,
        "night_gap": f.tag_gaps.get("night") if f else None, "weekend_gap": f.weekend_gap if f else None,
        "gini": f.gini if f else None, "deterministic_flag": opt.deterministic if opt else None,
        "phases": [p.model_dump() for p in opt.phases] if opt else [],
        "notes": r.notes, "schedule_sha256_16": digest,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="20x28,60x56,100x84,200x84")
    ap.add_argument("--limits", default="10,30,60")
    ap.add_argument("--legacy", default=None, help="git revision of the previous solver to compare")
    ap.add_argument("--repeat", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    solvers = [("current", solve)]
    if args.legacy:
        solvers.append((f"legacy@{args.legacy}", load_legacy(args.legacy)))
    rows = []
    for size in args.sizes.split(","):
        for limit in (float(x) for x in args.limits.split(",")):
            for label, fn in solvers:
                row = measure(label, fn, size, limit)
                if args.repeat:
                    again = measure(label, fn, size, limit)
                    row["repeat_identical"] = again["schedule_sha256_16"] == row["schedule_sha256_16"]
                    row["repeat_wall_s"] = again["wall_s"]
                rows.append(row)
                print(json.dumps({k: v for k, v in row.items() if k not in ("phases", "notes")}), flush=True)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"machine": {"platform": platform.platform(), "python": platform.python_version(),
                                               "processor": platform.processor()},
                                   "rows": rows}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
