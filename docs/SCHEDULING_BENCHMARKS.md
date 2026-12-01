# Scheduling benchmarks: large-scale fairness

Measured on 2026-11-30 on the development laptop (Windows 11, Python 3.12.9, AMD64 Family 25 Model 80, OR-Tools CP-SAT).
Raw data:

- [benchmarks/scheduling_current.json](benchmarks/scheduling_current.json): the current solver, every size and limit, each run twice.
- [benchmarks/scheduling_legacy_raw.json](benchmarks/scheduling_legacy_raw.json): the previous solver (commit `701ca70`), same problems.

Reproduce with:

```powershell
backend\.venv\Scripts\python.exe scripts\benchmark_scheduling.py --sizes 20x28,60x56,100x84,200x84 --limits 10,30,60 --repeat --out docs\benchmarks\scheduling_current.json
```

Use `--legacy <git rev>` to benchmark the solver from an earlier commit on the same problems. Every schedule from both solvers is scored with the same objective function (`heuristic.objective_value`) and the same independent validator. Neither solver's own internal numbers are used for comparison.

## Problems

**20 × 28** is the built-in example problem (`example_problem()`: 20 people, 4 weeks, night balance 4 and evening balance 2), so it matches what users see in the Scheduling Lab. The larger sizes use `examples.benchmark_problem(employees, days)`:

- 8 teams; 3 shifts (Day; Evening ×1.1 workload; Night ×1.4, which needs a night qualification).
- Every 7th person works 75 % FTE; every 2nd person is night-qualified; every 9th has a 5-day absence.
- Demand scales with headcount.
- 11 h minimum rest; at most 5 consecutive days; night balance weight 4.

Larger sizes benchmarked: 60 people × 8 weeks, 100 × 12 and 200 × 12.

## What the solver does

1. **Construction.** It builds a schedule day by day with a fairness-aware choice of who works. The independent validator then checks the result against every hard rule.
2. **Feasibility search.** This runs only if the construction breaks a hard rule. CP-SAT (deterministic interleaved portfolio) then searches for any valid schedule. In this mode it gets no hint: the failed construction is an infeasible hint, and CP-SAT 9.12 aborted the process when repairing it on an infeasible model (see [CLAUDE_EXCHANGE_E2E.md](CLAUDE_EXCHANGE_E2E.md)).
3. **Local search.** A seeded simulated annealing moves blocks of 1–7 days between two people. Each move keeps coverage counts and re-checks the per-person rules. It runs a fixed iteration budget, which makes it deterministic.
4. **CP-SAT polish.** CP-SAT starts from the local-search schedule. It may improve the schedule, and it computes a **proven lower bound**. Whether this phase runs is decided from the problem size and the time limit only: it is skipped when the estimated model build (about 7.5 s for 200 × 84) plus 1 s exceeds half the limit. When it runs, it is bounded by the remaining wall-clock limit. CP-SAT's deterministic time does not track wall time at a fixed rate on these models (3–6 s per unit, depending on size), so a deterministic budget could not also respect the limit.

The objective is linear and the same in every phase. In units of 0.1 weighted hour × weight it covers:

- each person's deviation from a capacity-proportional share of the workload;
- the same for weekend shifts and tagged shifts (night);
- the worst deviation;
- avoided-shift preferences.

## Quality labels

Each result carries an `OptimisationReport`:

- `proven_optimal`: only when CP-SAT proves optimality *and* the recomputed objective of the returned schedule equals its bound.
- `optimised`: the local search ran its full budget. The report gives the objective, the proven bound (if any) and the gap.
- `partially_optimised`: the improvement was stopped early, by the user or by the wall-clock guard. The report says so.
- `not_optimised`: a valid schedule, but no fairness improvement was applied.

**A large gap does not mean a poor schedule.** The CP-SAT relaxation bound for these models is weak. In the 20 × 28 case, a bound of about 1,770 against an objective of 3,728 still means the worst person is 1.15 weighted hours from their share over four weeks. The true optimum lies somewhere between the bound and the objective. WorkForge does not claim more than that.

## Results: current solver

Each row shows the first of two runs. Every row had 0 hard-rule violations and 0 coverage shortfalls. Both runs produced byte-identical schedules (`repeat_identical: true`), and every report says `deterministic: true`.

| Size | Limit | Wall s | Objective | Proven bound | Gap | Mean \|dev\| h | Max \|dev\| h | Night gap | Weekend gap |
|---|---|---|---|---|---|---|---|---|---|
| 20×28 | 10 | 10.1 | 3,728 | 1,752 | 53.0 % | 0.69 | 1.15 | 2.0 | 1.0 |
| 20×28 | 30 | 19.1 | 3,728 | 1,763 | 52.7 % | 0.69 | 1.15 | 2.0 | 1.0 |
| 20×28 | 60 | 38.6 | 3,728 | 1,776 | 52.4 % | 0.69 | 1.15 | 2.0 | 1.0 |
| 60×56 | 10 | 10.2 | 3,902 | none | unknown | 0.12 | 0.79 | 4.05 | 1.0 |
| 60×56 | 30 | 30.3 | 3,916 | 912 | 76.7 % | 0.12 | 0.79 | 4.0 | 1.6 |
| 60×56 | 60 | 60.3 | 3,916 | 1,154 | 70.5 % | 0.12 | 0.79 | 4.0 | 1.6 |
| 100×84 | 10 | 4.9 | 7,776 | none (polish skipped) | unknown | 0.35 | 0.84 | 3.05 | 2.55 |
| 100×84 | 30 | 30.6 | 7,312 | 946 | 87.1 % | 0.35 | 0.84 | 4.05 | 2.51 |
| 100×84 | 60 | 60.7 | 7,184 | 998 | 86.1 % | 0.29 | 0.84 | 3.05 | 2.0 |
| 200×84 | 10 | 5.8 | 14,738 | none (polish skipped) | unknown | 0.26 | 0.97 | 4.0 | 5.0 |
| 200×84 | 30 | 29.8 | 14,392 | none | unknown | 0.27 | 0.97 | 7.18 | 2.4 |
| 200×84 | 60 | 61.1 | 12,574 | 1,775 | 85.9 % | 0.27 | 0.97 | 5.0 | 2.49 |

Wall time stayed within 1.02× of the limit in every run. The laptop was kept awake for this run; an earlier run had been distorted by Windows modern standby.

The columns are:

- **Deviation**: weighted hours from each person's capacity-proportional share of the required workload.
- **Night gap**: the max−min number of night shifts among night-qualified staff, after adjusting for capacity.
- **Weekend gap**: the same measure for weekend shifts.

## Results: previous solver (commit `701ca70`), same problems

| Size | Limit | Wall s | Objective | Mean \|dev\| h | Max \|dev\| h | Night gap |
|---|---|---|---|---|---|---|
| 20×28 | 10 | 30.3 | 11,442 | 3.12 | 4.75 | 1.0 |
| 20×28 | 60 | 227.5 | 11,056 | 2.91 | 4.55 | 3.0 |
| 60×56 | 10 | 34.4 | 719,544 | 55.35 | 126.72 | 13.95 |
| 60×56 | 60 | 181.3 | 47,144 | 2.60 | 9.78 | 2.0 |
| 100×84 | 10 | 41.0 | 1,839,812 | 80.33 | 204.46 | 20.19 |
| 100×84 | 60 | 191.1 | 1,839,812 | 80.33 | 204.46 | 20.19 |
| 200×84 | 10 | 57.2 | 3,403,428 | 74.62 | 188.12 | 18.0 |
| 200×84 | 60 | 206.1 | 3,403,428 | 74.62 | 188.12 | 18.0 |

The previous solver was also valid on every run, with 0 violations. Its schedules were feasible but, from 60 people upwards, far from balanced. Its runs exceeded the requested limit by 3.0–5.7× (for example 57.2 s at a 10 s limit for 200 × 84).

## Honest limitations

- **Optimality is not proven at scale.** No benchmark above 20 × 28 was proven optimal, and the 20 × 28 case was not proven optimal either. The labels say `optimised`, with the measured gap.
- **No bound in some runs.** At 100 × 84 / 10 s and 200 × 84 / 10 s the polish was skipped, because the model build would not fit in half the limit. At 60 × 56 / 10 s and 200 × 84 / 30 s it ran but found no bound in the time left. The gap is then reported as unknown, never estimated.
- **Night balance trades off against workload balance.** For 60+ people the night gap is 3–5, and 7.18 at 200 × 84 / 30 s. The default policy weighs workload deviation (10) above night balance (4). Raising the night weight would narrow this gap at the cost of workload spread. That is a policy choice for the user, not a solver defect.
- **More time does not always mean a better schedule.** 60 × 56 scored 3,902 at 10 s and 3,916 at 30 s. The local-search budget depends on the time limit, and a different deterministic run can land in a slightly worse local optimum. Workload deviation was identical (max 0.79 h) in both.
- **CP-SAT polish never improved a schedule** in these benchmarks. Its value here is the lower bound, which may vary slightly between runs because it is wall-clock limited (compare the 20 × 28 bounds: 1,749–1,776 across runs).
- **What is deterministic.** Construction and local search use fixed iteration budgets and a seed, and whether polish runs depends only on size and limit. The returned schedule is therefore reproducible, unless CP-SAT improves it within its wall-clock limit or the local-search wall guard fires; in either case the report sets `deterministic: false` and adds a note. The **CP-SAT lower bound** comes from a wall-clock-limited search and may differ slightly between runs or machines, which the report also notes. A regression test solves 60 × 56 twice and requires identical schedules and reports, excluding seconds and the bound.
- **One estimate is calibrated to this laptop:** the CP-SAT model build, at about 7.5 s for 200 × 84 (`BUILD_SECONDS_PER_EMPLOYEE_DAY`). It is a constant, so it never changes behaviour between runs, but on a slower machine the build may overrun a short limit by a few seconds.
