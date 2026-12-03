# Optimization Lab

Engine id `optimization`, section `optimization-lab`, phase 9. Local solvers only (OR-Tools, now 9.14.6206; HiGHS from SciPy when OR-Tools cannot load, see docs/ORTOOLS_DIAGNOSTIC.md section 5); no
network, no AI. Code: `backend/app/engines/optimization/`, service `backend/app/storage/optimization_store.py`, API
`backend/app/api/optimization.py`, page `frontend/src/pages/optimization-lab/`.

## Model

A model is linear:

- **Variables.** These are continuous, integer or binary. They can be scalar or indexed by one or two sets (`x[a,b]`).
- **Linear constraints.** Each is `≤`, `≥` or `=`.
  - *Hard* constraints must hold.
  - *Soft* constraints carry a penalty weight, applied either `per_unit` of violation (slack variable) or `per_violation` (binary indicator with big-M taken from the variable bounds).
- **Optional `all_different` groups** (CP-SAT only).
- **One or more objectives.**

Several objectives are combined in one of two ways:

- **`weighted_sum`.** Senses are aligned to the first objective. Objectives are not normalised.
- **`lexicographic`.** Priority levels are solved in turn. Each level's optimum is fixed before the next level is solved. On CP-SAT the fix allows `lexicographic_tolerance × |z|`, which is exact when the tolerance is 0. On the other backends it allows `max(1e-6 × max(1, |z|), lexicographic_tolerance × |z|)`. A tolerance above 0 labels the result `approximate`. The time budget is split across levels.

The soft-constraint penalty is added to the objective, or forms its own lexicographic level (`penalty_priority`).

Limits are validated before solving:

- names and references;
- finite numbers within ±1e12;
- at most 200,000 expanded variables;
- index sets.

Imported content is never executed.

## Solvers and routing

| Model | Backend |
| --- | --- |
| contains `all_different` | CP-SAT; HiGHS (exact binary linearization) when OR-Tools cannot load or HiGHS is forced |
| only continuous variables | GLOP (PDLP on request) |
| integer or binary only, exactly scalable coefficients, finite domains | CP-SAT |
| all variables binary, 2,000 or more | SCIP (measured faster; see Benchmark) |
| mixed integer / continuous | SCIP, else CBC |

- **Forcing a backend.** You can force one; it is validated against the model, e.g. GLOP refuses integers.
- **Deterministic mode (default).**
  - It uses one worker and the user's seed.
  - CP-SAT gets `max_deterministic_time` equal to the limit. A watchdog stops it at 3× that limit in wall time, or on cancel.
  - LP is deterministic by nature.
  - SCIP/CBC use a wall-clock limit. If that limit ends the search, the result says a re-run may differ.
- **Exact integer coefficients on CP-SAT.**
  - Decimal coefficients are scaled by a power of ten, up to 10^6. If that is not exact, the model goes to SCIP.
  - The right-hand sides of integer rows are floored or ceiled.
- **Cancellation.**
  - CP-SAT and SCIP can be interrupted.
  - CBC cannot. A cancel takes effect at its time limit, and the result says so.

- **All-different under HiGHS.** Each variable `x` gets binaries `z[x,v]` for each value `v` of its finite integer domain. Then `Σ z = 1`, `x = Σ v·z` and `Σ_x z[x,v] ≤ 1`. This is exact, and brute-force tests confirm it gives the same optimum (n = 3, 5, 7). It is refused with the reason when a domain is unbounded or the linearization would need more than 20,000 binaries.
- **First-feasible under HiGHS.** The MIP gap is opened, so HiGHS stops at its first incumbent. The result is labelled `feasible`, never `optimal`, unless the bound proves it.

## Status labels (never overclaim)

Every result reports the objective, best bound and relative gap `|obj − bound| / |obj|`. The gap is `null` when the objective is 0 and the bound differs from it. Unknown values are `null`, never 0.

| Label | Meaning |
| --- | --- |
| `optimal` | The solver proved optimality *and* the bound matches the objective within 1e-6 relative *and* the independent evaluator accepted the solution. |
| `approximate` | Proven within the user's accepted gap (> 0), not optimal. |
| `feasible` | A solution was found and verified, but optimality was not proven (time limit, `first_feasible` mode). For pure constraint models (no objective) a solution is labelled `feasible`. |
| `heuristic` | A solution exists, but no meaningful bound is available. |
| `infeasible` | Proven infeasible. |
| `unbounded` | Proven unbounded. |
| `no_solution` | Nothing found within the limit. Status `unknown`. |

**Independent check.** The independent evaluator (`evaluate.py`) recomputes every row activity, the bounds, integrality, `all_different`, the objectives and the penalties from the variable values alone. If it rejects a solver solution, the status becomes `unknown` and the reason is listed.

**Results index.** Results are recorded in the shared results index (module `optimization`, kind `solve`) with provenance: the model fingerprint, seed and engine version.

- **Metric keys:** `opt.objective`, `opt.best_bound`, `opt.gap`, `opt.proven_optimal`, `opt.soft_penalty`, `opt.solve_seconds`, `opt.variables`, `opt.hard_constraints`, `opt.soft_constraints`, `opt.binding_constraints`, `opt.violated_soft_constraints`, `opt.objective.<name>`, `opt.slack.<c>`, `opt.dual.<c>`, `opt.value.<v>`, `opt.baseline.*`, `opt.alternatives_found`. In these keys, `x[a,b]` becomes `x:a:b`.
- **Findings:** `OPT-STATUS`, `OPT-BINDING`, `OPT-SOFT-VIOLATED`, `OPT-SHADOW-PRICES`, `OPT-VERIFY`, `OPT-CONFLICT`, `OPT-ELASTIC`, `OPT-BASELINE`, `OPT-LIMIT-n`, `OPT-NOTE-n`.
- **Index status:**
  - `optimal` or `feasible` → `completed`
  - `infeasible` → `infeasible`
  - everything else → `not_computable`

## Analysis

- **Infeasibility.** Three steps:
  1. An elastic phase-1 finds the smallest total relaxation.
  2. For integer models, CP-SAT assumptions give a sufficient conflict set.
  3. A deletion filter shrinks that set. The set is called *irreducible* only when the filter completes within its time limit and size cap (300 constraints); otherwise it says "not proven minimal".
- **Sensitivity.** Shadow prices (duals) and reduced costs, for pure LPs solved by GLOP only.
  - **Convention:** change in the objective, in its own sense, per unit increase of the right-hand side.
  - **Why only LPs:** MIP duals are not meaningful. For MIPs the result says so instead of showing numbers.
- **Parametric.** Re-solves with a constraint limit, objective coefficient or variable bound set to each listed value (up to 50 values), each with its own honest label.
- **Alternatives.** Up to 20 distinct solutions within an objective tolerance.
  - CP-SAT uses no-good constraints over all integer variables.
  - SCIP/CBC use binary no-good cuts; they are unavailable for continuous-only models.
- **Trade-off curve** (two objectives, epsilon-constraint method). The method has three steps:
  1. Optimise each objective alone; these are the two anchors.
  2. Optimise the primary objective with the secondary held to 1–13 evenly spaced limits between the anchors.
  3. Re-evaluate each point's two objectives from the variable values, check it independently, and mark it
     `dominated` when another verified point is at least as good on both objectives.

  A point whose solve did not prove optimality is shown as unproven, because it may not lie on the true curve.
- **Baseline.** A user plan (`name = value`) is checked against every constraint and compared with the optimum. Missing values make feasibility `null` (unknown).

## Templates (from project data, read-only)

- **assignment.** Rows are agents, numeric columns are tasks, cells are costs. A blank cell forbids the pair.
- **allocation.** A demand table and a capacity table. Unmet demand is soft (per-unit penalty) or hard. Optional unit costs and capacity expansion costs.
  - **Capacity planning:** an optional fixed-cost column adds an open/close decision (binary `open[r]`) for each resource that has a fixed cost. An unopened resource has no capacity and no expansion. `max_open_resources` caps how many are opened.
  - A blank fixed cost means the resource is already available; the notes say so.
  - The template is checked against a brute-force enumeration of the open sets.
- **workload.** Lexicographic: first the peak load/capacity ratio, then the total deviation from each worker's fair share.
- **schedule_capacity.** Takes a saved Scheduling Lab model and finds the fewest staff on weekly cyclic patterns that cover its demand. The notes list what is honoured and what is not modelled (individual rest rules, absences).
- **selection.** Pick rows maximising a value column under budgets. Rule Builder rules on the table map to constraints only where the mapping is exact:
  - row and reference rules → fixing the offending rows to 0;
  - hard `unique` rules;
  - sum/count aggregates with group indicators; soft sum/count rules → `per_violation` penalties;
  - hard min/max (all comparisons), mean (`<=`, `>=`) and distinct_count (all comparisons). These follow the rule
    engine exactly:
    - blanks are ignored;
    - a min/max/mean with no value fails;
    - distinct_count ignores blanks and is 0 for no value;
    - without grouping, an empty choice is evaluated too;
    - with grouping, only groups that have a chosen row are evaluated.

    Each case is checked against `evaluate_rule` over every subset of random tables.

  **Not mapped (reported with a reason):**
  - `ne` aggregates;
  - mean with `<`, `>` or `=`, because these would need a tolerance;
  - soft min/max/mean/distinct_count rules;
  - soft `unique`.

## OR-Tools behaviour found while building (9.12)

- **MIP gap.** The default relative MIP gap is 1e-4, so it is always set explicitly (0 = prove optimal).
- **GLOP on an unbounded LP.** GLOP reports an unbounded LP as INFEASIBLE. Before a label is given, a phase-1 elastic check separates the two cases: zero total slack means unbounded.
- **GLOP bound.** GLOP returns `BestBound = -inf`. At LP optimality the bound is the objective (strong duality).
- **GLOP duals.** `dual_value`/`reduced_cost` are d(objective)/d(rhs) in the solver's own sense. Wyndor check: duals (0, 1.5, 1).
- **Interrupting.** SCIP `InterruptSolve` works; CBC's does not.

## Benchmark

Reproduce with:

```powershell
backend\.venv\Scripts\python.exe scripts\benchmark_optimization.py --limit 30
```

The raw data is in [benchmarks/optimization_current.json](benchmarks/optimization_current.json). Every run is deterministic (one worker, seed 0, 30 s limit), and every solution passed the independent evaluator.

**Measured.** 2026-12-01, Windows 11, Python 3.12.9, AMD64 Family 25 Model 80, OR-Tools 9.12.

| Problem | Class | Variables | Constraints | Backend | Label | Objective = bound | Solve s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| assignment-10 | IP | 100 | 20 | CP-SAT | optimal | 116 | 0.05 |
| assignment-30 | IP | 900 | 60 | CP-SAT | optimal | 155 | 0.32 |
| assignment-60 | IP | 3,600 | 120 | SCIP | optimal | 221 | 0.24 |
| assignment-100 | IP | 10,000 | 200 | SCIP | optimal | 244 | 0.68 |
| transport-10 | LP | 100 | 20 | GLOP | optimal | 6,539 | 0.003 |
| transport-50 | LP | 2,500 | 100 | GLOP | optimal | 10,892 | 0.03 |
| transport-100 | LP | 10,000 | 200 | GLOP | optimal | 14,701 | 0.14 |
| knapsack-50 (3 budgets) | IP | 50 | 3 | CP-SAT | optimal | 1,524 | 0.08 |
| knapsack-200 | IP | 200 | 3 | CP-SAT | optimal | 5,960 | 0.22 |
| knapsack-1000 | IP | 1,000 | 3 | CP-SAT | optimal | 29,925 | 7.7 |
| balance-20 (peak load) | MIP | 81 | 24 | SCIP | optimal | 54 | 0.02 |
| balance-50 | MIP | 501 | 60 | SCIP | optimal | 58 | 0.81 |
| balance-100 | MIP | 2,001 | 120 | SCIP | optimal | 53 | 4.1 |

**Why large integer models go to SCIP.** An earlier routing sent every pure-integer model to CP-SAT. With one deterministic worker, CP-SAT was much slower on the large assignments:

- **assignment-60:** proven optimal, but only after 69 s of wall time, against a 30 s limit.
- **assignment-100:** the 3× wall-time watchdog stopped it at 90 s, with objective 1,086 and bound 234 (gap 78.5 %).

Because the results were labelled honestly, the second one came out as `feasible (time limit)`, not optimal. SCIP proves both optima in under a second. Models whose variables are all binary, with 2,000 or more of them, now route to SCIP; you can still force CP-SAT. General-integer models stay on CP-SAT, whose alternatives enumeration covers every integer variable. The 69 s and 90 s figures come from the same script and the same machine, run before this routing change; the committed JSON holds the later run.

**Time limits are not exact in deterministic mode.** In deterministic mode CP-SAT's limit is in *deterministic* time units, which can run slower than wall time on this machine. A run can therefore take up to 3× the limit before the watchdog stops it.
