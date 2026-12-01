# Milestone report: large-scale fairness, Excel, integration, Claude exchange, offline

Branch `milestone-excel-fairness`. **All work is uncommitted**, on top of commit `701ca70`. Date 2026-12-01.

WorkForge works with no AI, no LLM, no API keys and no external AI service. Claude is used manually, outside WorkForge, through file exchange.

## Status

| # | Item | Status | Detail |
|---|---|---|---|
| P1 | Large-scale fairness | done | [SCHEDULING_BENCHMARKS.md](SCHEDULING_BENCHMARKS.md), ADR-008 in [decisions.md](decisions.md) |
| P2 | Excel import | done | [SCHEDULE_IMPORT.md](SCHEDULE_IMPORT.md), [WORKBOOK_STRUCTURE.md](WORKBOOK_STRUCTURE.md) |
| P3 | Excel export (new workbook, write-back to a copy) | done | [SCHEDULE_EXPORT.md](SCHEDULE_EXPORT.md), [EXCEL_FEATURE_PRESERVATION.md](EXCEL_FEATURE_PRESERVATION.md) |
| P4 | Integration with File Intelligence, X-Ray, Data Intelligence, Rule Engine, Review Center, scenarios and risk | done | [SCHEDULE_INTEGRATION.md](SCHEDULE_INTEGRATION.md) |
| P5 | Claude exchange end to end | done | [CLAUDE_EXCHANGE_E2E.md](CLAUDE_EXCHANGE_E2E.md) |
| P6 | Offline verification | done | [OFFLINE_VERIFICATION.md](OFFLINE_VERIFICATION.md) |

## Test results

All suites were run on 2026-12-01 with **outbound networking unavailable** (Wi-Fi disconnected; DNS and TCP probes failed before and after). A connection monitor watched every process the suites started.

| Suite | Command | Result | Time |
|---|---|---|---|
| Backend | `backend\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q` | 856 passed, 1 skipped (symlinks not permitted for this user). Counted from the progress output; 857 collected | 335.5 s |
| Frontend | `npm run test:frontend` | 180 passed, 21 files | 17.5 s |
| Desktop | `npm run test:desktop` | 50 passed, 2 files | 2.4 s |
| Electron e2e | `npm run test:e2e` (production build + Playwright) | 5 passed | 85.8 s |
| Monitor | `scripts/offline/run-offline-check.ps1` | 0 non-loopback TCP connections, 0 UDP endpoints (96 processes, 574 TCP entries) | — |

`npm run typecheck` (frontend and desktop projects) also passes after P6. The new e2e test is outside those projects, so it was checked separately with `tsc --strict`: no errors.

**End-to-end tests:**
- launch → backend round trip → graceful shutdown;
- renderer isolation;
- attach and inspect a workbook;
- Scheduling Lab example → solve;
- the full offline workflow (`e2e/offline.e2e.ts`): attach, inspect, X-Ray, schedule import, solve, impact, Excel export, Data Intelligence and rule run on the export, review package export, response import, verification, scenario, UI, shutdown.

## Benchmarks

### Scheduling at scale

Full table: [SCHEDULING_BENCHMARKS.md](SCHEDULING_BENCHMARKS.md); raw JSON in `docs/benchmarks/`. Measured 2026-11-30 on this laptop. Every run had 0 hard-rule violations and 0 shortfalls, and repeated runs gave identical schedules.

| Size | Limit | Wall s | Max \|dev\| h (current) | Max \|dev\| h (previous solver, same limit) | Previous wall s |
|---|---|---|---|---|---|
| 20×28 | 10 s | 10.1 | 1.15 | 4.75 | 30.3 |
| 60×56 | 10 s | 10.2 | 0.79 | 126.72 | 34.4 |
| 100×84 | 60 s | 60.7 | 0.84 | 204.46 | 191.1 |
| 200×84 | 60 s | 61.1 | 0.97 | 188.12 | 206.1 |

Wall time stays within 1.02× of the limit; the previous solver overran by 3.0–5.7×. Quality is reported as `optimised` with the measured gap to CP-SAT's proven bound (52–87 %). **No large case is proven optimal.** The bound is weak, so the gap does not measure distance to the optimum.

### Real workbook

Measured on a temporary copy of the user's real 24-sheet `.xlsm` (136,957 formulas). Only counts and hashes were read. The original is never modified and is not in the repository.

| Operation | Time | Result |
|---|---|---|
| Schedule import scan | 8.8 s | source grid found; formula copies ranked below it |
| Import apply | 1.0 s | 20 employees, 2,928 baseline shifts |
| Structure analysis | 39.1 s (was 59.6 s) | cycles verified at cell level |
| Save-preservation check | 21.5–27.8 s | only loss: 8 empty-text cells |
| Write-back to a copy | ≈31–40 s | 410 cells read back; 5,000 grid cells re-decoded with 0 mismatches; 0 formulas changed; VBA kept |
| Change impact (add one employee) | 20.4 s | ranges ending at the last person, per-person formula families, indirect dependents levels 2–3 |
| Name scrubbing in review packages | — | 0 name hits for 20 employees, and 0 for the 2 excluded lines (2 before the fix) |

### Claude exchange and offline workflow (synthetic ward roster, 14 × 28)

| | Result |
|---|---|
| Baseline solve, 3 s | `feasible`, `optimised`, max deviation 1.83 h |
| Exchange e2e (pytest, P5) | 27.2 s |
| Desktop offline workflow (P6) | 34.5 s |

Verification statuses matched the evidence:
- feasible proposal → `CONFIRMED`;
- proven infeasible proposal → `CONTRADICTED` (17 capacity conflicts);
- unknown employee id → `NOT_VERIFIABLE`;
- no measured fairness gain, without proven optimality → `PARTIALLY_CONFIRMED`.

## Defects found and fixed during the milestone

1. **Name leak in review packages.** An employee name appeared in file metadata. Fixed with package-wide scrubbing, including excluded grid lines (P5).
2. **OR-Tools CP-SAT 9.12 process abort** on infeasible problems whose construction failed. This was reachable from Lab solves. The deterministic feasibility search no longer passes the hint; a regression test covers it (P5).
3. **Bytecode left in `sample_data`.** Executing `ward_roster.py` from tests left `sample_data/__pycache__`, which broke `test_sample_files_analyse_and_serialise`. Fixed in the test and in the e2e helper (P6).
4. **Earlier in the milestone:** the previous solver's balance defect and limit overruns (P1), and the real-workbook import ranking of formula copies (P2). See the linked docs.

## Limitations

- **Optimality.** Not proven at scale. Fairness verdicts compare the schedules found, unless both are proven optimal.
- **Rotation and fairness targets** in impact analyses are derived from demand, not from a solve.
- **Excel.**
  - Write-back uses openpyxl. Chart formatting that openpyxl does not model may change (the chart count is kept).
  - Empty-text cells are not written back (the check reports this and blocks until accepted).
  - Separate absence registers are not imported.
  - The formula analysis is static: names, INDIRECT/OFFSET, macros and external links are not followed.
  - Macros are never executed.
- **Name scrubbing** matches whole names only. Methods other than `schedule_scenario` do not scrub their verification records.
- **The Claude exchange was tested with a hand-written response.** No live Claude session took part, by design.
- **Offline check.** The polling monitor can miss sub-200 ms connections, and DNS lookups are not attributable per process. These are mitigated by passing tests, the renderer request log and the static audit. The renderer log covers requests after the first window loaded; the startup load is covered by session hardening, the CSP and the monitor. No packaged installer exists yet, and only this machine was tested.
- **One calibration constant** is specific to this laptop: the CP-SAT model build time per employee-day.

## Implementation references

| Area | Files |
|---|---|
| Solver (construction, feasibility search, local search, polish, quality report) | `backend/app/engines/scheduling/solver.py`, `heuristic.py`, `examples.py`; `scripts/benchmark_scheduling.py` |
| Excel import | `backend/app/engines/schedule_import/`, `backend/app/storage/schedule_import_store.py`, `frontend/src/pages/scheduling-lab/ImportPanel.tsx` |
| Workbook structure and preservation | `backend/app/engines/workbook_structure/`, `backend/app/storage/structure_store.py`, `frontend/src/pages/workbook-xray/StructureView.tsx` |
| Excel export and write-back | `backend/app/engines/schedule_export/`, `backend/app/storage/schedule_export_store.py`, `frontend/src/pages/scheduling-lab/ExportPanel.tsx` |
| Change impact | `backend/app/engines/schedule_impact/`, `backend/app/storage/schedule_impact_store.py`, `frontend/src/pages/scheduling-lab/ImpactPanel.tsx` |
| Review integration and scrubbing | `backend/app/engines/review_protocol/scheduling_findings.py`, `package_builder.py`, `reviewer_instructions.py`; `backend/app/storage/reviews_store.py`, `review_loop.py` |
| Verification method `schedule_scenario` | `backend/app/engines/cross_validation/methods/schedule.py`, `catalogue.py`, `providers.py`; `backend/app/storage/verification_context.py` |
| Add proposal as scenario | `backend/app/storage/schedule_store.py` (`add_review_scenario`), `backend/app/api/reviews.py`, `frontend/src/pages/review-center/ScheduleProposal.tsx` |
| File links | `frontend/src/pages/file-explorer/SchedulingLinks.tsx`, `GET .../files/{f}/scheduling-links` |
| Migrations | `backend/app/storage/migrations.py`: v10 `schedule_impacts`, v11 `review_exports.reference_index` |
| Datasets (synthetic) | `sample_data/ward_roster.py`; `examples.benchmark_problem` |
| Tests | `backend/tests/test_claude_exchange_e2e.py`, `test_schedule_*_api.py`, `tests/engines/schedule_*`, `tests/engines/cross_validation/test_schedule_scenario.py`, `e2e/offline.e2e.ts`, frontend `*.test.tsx` in scheduling-lab and review-center |
| Offline harness | `scripts/offline/run-offline-check.ps1`, `scripts/offline/monitor.ps1` |
