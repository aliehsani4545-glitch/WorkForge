# Architecture Decision Record

Each entry records the decision, the reasoning and the alternatives rejected.

## ADR-001: Proxy all backend traffic through the Electron main process
- **Decision:** The renderer calls `window.workforge.api.request()`. Main
  validates the call and forwards it with the bearer token.
- **Why:** The token never reaches the renderer. No CORS configuration is
  needed, and a single choke point enforces the allowlist.
- **Rejected:** The renderer calling `fetch` directly with the token. That
  exposes the token to any renderer compromise and requires CORS plus a dynamic
  CSP.

## ADR-002: The backend binds port 0 and reports it through a stdout ready line
- **Why:** Choosing a port in Electron and passing it to the backend is a
  check-then-use race.
- **Rejected:** A fixed port, which conflicts with other software and is
  predictable to other local processes.

## ADR-003: Three-layer shutdown and `os._exit` after graceful stop
- **Why:** On Windows, `child.kill()` is a hard terminate. The venv
  `python.exe` is also a launcher that spawns the real interpreter, so killing
  it can orphan the backend. The stdin-EOF watchdog covers a crash of main.
  `os._exit(0)` runs only *after* uvicorn's graceful shutdown. It avoids
  CPython's `_enter_buffered_busy` fatal error (0xC0000005), which a daemon
  thread blocked in `stdin.read` triggers during finalization.
- **Verified by:** `backend/tests/test_server_process.py` and
  `e2e/lifecycle.e2e.ts`. The e2e test asserts that the backend PID is gone
  after the app quits.

## ADR-004: Pin native dependencies to established releases (Smart App Control)
- **Context:** Windows Smart App Control is On. It blocked DLLs from
  numpy 2.5.5 (`numpy.random._bounded_integers`, which also broke statsmodels
  and scikit-learn), ortools 9.15 and hypothesis 6.170 (`_native`).
- **Decision:** Pin numpy 2.2.6, ortools 9.12.4544, hypothesis 6.131.0 and pyarrow 19.0.1 (26.x `_parquet` was blocked). All
  of these import successfully. Keep `scripts/check-native-imports.py` as a gate
  for dependency changes.
- **Rejected:** Disabling Smart App Control. That is a user security setting
  and not ours to change. Note too that the end users' machines may have the
  same policy, so the packaged app must ship binaries that pass it. Code
  signing is required for distribution (Phase 12).
- **Amendment (2026-12-03): ortools 9.12.4544 -> 9.14.6206, protobuf 5.29.6 -> 6.31.1.**
  Smart App Control began refusing four unchanged 9.12 DLLs (`abseil_dll`, `libprotobuf`, `ortools`, `re2`)
  on 2026-12-03 15:58:55. Code Integrity events 3077/3033 name policy `VerifiedAndReputableDesktop`
  (GUID {0283ac0f-fff1-49ae-ada1-8a933130cad6}), i.e. Smart App Control; all ortools DLLs are unsigned.
  The DLLs of 9.13.4784 and 9.14.6206 load under the same policy; with 9.14.6206 all 63 previously failing
  solver tests pass, including the ADR-008 regression test. 9.14 requires protobuf >=6.31.1,<6.32.
  Reputation-based allowing can change again, so the backend also starts without OR-Tools
  (`app/engines/ortools_loader.py`) and reports why. See docs/ORTOOLS_DIAGNOSTIC.md.

## ADR-005: Use stdlib sqlite3 with user_version migrations; no ORM
- **Why:** There are few tables and the queries are explicit. A dependency is
  avoided and the SQL stays transparent. Each project is a self-contained folder.
- **Rejected:** SQLAlchemy and Alembic, which are heavier than the needs here.

## ADR-006: Generate the API contract from the backend
- **Decision:** The Pydantic models are the source of truth. The OpenAPI
  document is exported to `shared/contracts/openapi.json` and TypeScript types
  are generated from it with `openapi-typescript`. A test fails if the exported
  file drifts from the live schema.
- **Rejected:** Hand-written TS and Python types, which drift silently.

## ADR-007: TypeScript 5.9, not 7.0
- **Why:** TypeScript 7 (the native port) is the registry's `latest`, but the
  surrounding tooling (openapi-typescript, vitest) declares TS 5 peer ranges.
  Revisit once the ecosystem catches up.

### ADR-006 amendment (status as of Phase 6)
The backend side is in place: `shared/contracts/openapi.json` is exported, and
`test_contract_drift.py` fails on drift. The frontend side is **not yet**
generated. `frontend/src/api/types.ts` is hand-mirrored from the Pydantic
models, and each frontend worker reviews it against the models. Replacing it
with `openapi-typescript` output (`npm run gen:api-types`) is planned for
Phase 12 stabilization. Note that the rule expression models now emit
`-Input`/`-Output` schema pairs, which the generator must handle.

## ADR-008: Scheduling on CP-SAT with honest status, determinism and an abs workaround
- **Decision:** Scheduling uses OR-Tools CP-SAT (already pinned, ADR-004) in-process inside a job.
  One worker, a fixed seed and `max_deterministic_time` make time-limited runs reproducible on the
  same build; a wall-clock limit of 3x is only a safety net. Status maps directly from the solver,
  and a time-limited result is never called optimal.
- **Fairness:** the solver targets the *required* workload (minimum staffing) shared by
  FTE x available days; reported metrics share the load *actually assigned*. Tying the target to
  the variable total is exact but made CP-SAT unable to find a first solution in 10 s on the
  20-person example. The overstaffing penalty keeps both close.
- **Workaround:** OR-Tools 9.12 `add_abs_equality(target, expr)` with a compound expression that
  has a constant offset produced a `lin_max` whose negated branch kept the original offset
  (observed in the model proto), making feasible models infeasible. Balance terms use an explicit
  integer difference variable; `test_tag_balance_regression_ortools_abs_offset` guards it.
- **Rejected:** PuLP/HiGHS MIP (an extra dependency for no gain here); weakening hard rules to
  obtain a result (forbidden; infeasibility is explained instead).

### ADR-008 addendum: scale (measured 2026-11-30)
- Plain single-worker CP-SAT found **no schedule** (status `unknown`) for a generated 60-employee x
  56-day roster within 20 s, or a 200 x 84 roster within 60 s, even without the fairness objective.
- CP-SAT `interleave_search` (8 subsolvers, run deterministically) found a valid schedule for the
  feasibility model in about 1 s (60 x 56) and 10 s (200 x 84). Plain parallel search (8 workers)
  found scored schedules at both sizes in about 20 s but is not reproducible.
- **Decision:** keep the single-phase classic solve (best fairness at example size: worst
  deviation 9.3 weighted hours on the 20-person example). Only when it returns `unknown`, run the
  feasibility model with the interleaved portfolio and return a hard-rule-valid schedule labelled
  "fairness not optimised". Resilience checks use the portfolio too; assumption cores keep classic
  search.
- **Tried and reverted:** a two-phase solve (portfolio feasibility, then optimisation from a hint,
  including a complete hint). It regressed fairness (worst deviation 9 -> 71 on the example)
  because the optimisation phase did not improve on the hint within the budget.
- A watchdog thread now calls `stop_search()` at 3x the time limit (wall clock) per solver call,
  because the solver's own wall limit was overrun (137 s against a 30 s cap) on a large model.
- Measurement caveat: two runs reported about 20,400 s of elapsed time for jobs that take seconds.
  An unrelated test run in parallel reported the same span, so the machine was suspended. These
  figures are not solver timings.

### ADR-008 addendum: no hint for the interleaved feasibility search (2026-12-01)
- Found by the Claude-exchange end-to-end test: an infeasible ward scenario (seven of fourteen nurses on
  leave in one week) whose construction failed made CP-SAT 9.12 abort the Python process
  (`Check failed: heuristics.fixed_search != nullptr`) in the interleaved portfolio. Reproduced in isolation:
  plain search, hint alone, interleave alone and the assumption core all return INFEASIBLE; only
  interleave + an infeasible hint aborts. `repair_hint` on or off, and dropping the `fs_random_no_lp`
  subsolver, did not avoid it.
- **Decision:** the deterministic feasibility search runs without the construction hint (the hint is
  infeasible by definition there); parallel solves keep it; the polish keeps its hint (a valid schedule).
  Regression test `test_infeasible_scenario_with_failed_construction_does_not_abort`. Re-check on upgrade.
