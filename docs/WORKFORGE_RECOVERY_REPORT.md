# WorkForge recovery report

Date: 2026-11-29. Branch: `phase6-review-import-and-scheduling`, cut from `main` at `ca20588`.
Only facts that were checked in this session are recorded here. Planned work is labelled as planned.

## 1. What the repository contained

WorkForge is a local-first Windows desktop app built as three processes. ARCHITECTURE.md describes them:

- **Renderer.** React 19, TypeScript and Vite, running sandboxed with no Node access.
- **Electron 45 main process.** Owns the session token, native dialogs and the validated IPC proxy.
- **Python 3.12 FastAPI backend.** Binds only to `127.0.0.1` on a dynamic port, checks a bearer token and rejects any request with an `Origin` header.

Each project is a folder with its own SQLite database. The global catalog is a separate SQLite database.

The historical notes said "X-Ray API implemented, Data Intelligence, Rule Engine, X-Ray UI and WRP in development". The code had moved well past that. This was implemented and tested at `ca20588`:

| Area | State found |
|---|---|
| Phase 0–1: foundation, storage, jobs, settings, audit, backups (create) | Implemented and tested. Backup *restore* is not implemented. |
| Phase 2: File Intelligence (XLSX/XLSM/CSV/TSV/JSON/Parquet inspection) | Engine, API and UI implemented and tested (e2e included). |
| Phase 3: Workbook X-Ray (formulas, R1C1 patterns, dependencies, cycles, broken refs, diff) | Engine, API and UI implemented and tested. |
| Phase 4: Data Intelligence (profiling, missing values, duplicates, outliers, correlations, drift) | Engine, API and UI (Data Studio) implemented and tested. |
| Phase 5: Rule Engine (typed AST, hard/soft rules, templates, runs) | Engine, API and UI (Rule Builder) implemented and tested. |
| Phase 6: WRP export, review package, Cross-Validation Engine, Review Center UI | Export side committed. Review Center UI committed, including import, findings, verification and decisions. |

## 2. Where development had stopped

The **backend half of the Phase 6 import side was written and tested but never committed.** The pieces were:

- `review_loop.py` and `verification_context.py`
- the import, findings, verify, decisions, verification-response, history and internal-findings routes
- the service wiring and the registry update
- two test files
- the regenerated `openapi.json`

The UI committed in `ca20588` already called these endpoints. So HEAD alone had a UI whose backend existed only in the working tree.

ROADMAP.md and CHANGELOG.md were stale. ROADMAP still showed phases 3–6 as planned, and CHANGELOG only described Phase 0.

## 3. Baseline, measured before any change

| Check | Result |
|---|---|
| Backend `pytest` (with the uncommitted work) | **725 passed, 1 skipped** (160 s) |
| `npm run typecheck` | clean |
| `npm run test:frontend` | **155 passed** (15 files) |
| `npm run test:desktop` | **47 passed** |
| `npm run test:e2e` (builds, launches real Electron) | **3 passed**: lifecycle with no orphan backend, renderer isolation, attach and inspect a workbook |
| `scripts/check-native-imports.py` | **19/19** native modules load, including `ortools.sat.python.cp_model` (Smart App Control OK) |

Known flaky test: `tests/engines/review_protocol/test_importer.py::test_large_document_parses_quickly` has a 5 s wall-clock bound. It failed once while the whole suite ran with `-x`, then passed in isolation and in the full run. The bound was left unchanged; the test is timing-sensitive under load.

## 4. Requirements: no AI, local only

These were checked, not assumed:

- **No AI provider SDK or API.** There are no OpenAI, Anthropic, Gemini, LangChain or similar packages in `backend/requirements.lock` or `package.json`, and no such calls in the code. "anthropic" appears only as a reviewer-name label in test fixtures for manually imported review files.
- **No outbound network code in the backend.** `socket` is used only in `server.py` to bind the loopback listener. The renderer's CSP allows no remote origins, and the Electron session cancels every non-`file:` request.
- **Offline.** The e2e suite runs the whole app against the local backend. A separate run with the network adapter disabled was **not** done, so "offline" rests on the code scan above.
- **Claude collaboration stays manual.** It is file-based through WRP export and import packages. No API is involved.

## 5. Work done in this session

1. **Committed the recovered Phase 6 backend** (`06c7f7d`) unchanged, as its own commit.
2. **Phase 10: Scheduling engine** (`472c51d`), in `backend/app/engines/scheduling/`:
   - **Model.** Typed, validated contracts (`backend/app/models/scheduling.py`) for shifts (overnight shifts included), employees (FTE, qualifications, absences, limits, avoided shifts, historical load), demand by weekday or day, rules, protected assignments, baseline and fairness policy. Structural errors are rejected with a 422.
   - **Hard rules** in OR-Tools CP-SAT: absences, qualifications, one shift per day, minimum rest across midnight, maximum consecutive days, minimum and maximum shifts, staffing minimum and maximum, and locks.
   - **Fairness.** Load is hours × intensity. Each person's target is a share proportional to FTE × available days, with history optionally counted. Weekend counts and tagged-shift counts (for example nights) are balanced too. Tag shares are computed only among staff qualified for those shifts. Preferences, stability against a baseline and an overstaffing penalty are configurable weights. Equal shift counts are explicitly *not* treated as fair.
   - **Honest status.** `optimal` is reported only when proven. A time-limited result is `feasible`. `unknown` and `cancelled` are reported as such.
   - **Deterministic** with one worker and a fixed seed, using a deterministic time limit.
   - **Infeasibility explanation.** Readable pre-checks run first. Then enforcement literals and `SufficientAssumptionsForInfeasibility` give a sufficient (not necessarily minimal) set of conflicting rules. Hard rules are never relaxed automatically.
   - **Independent validation.** Every solver result is re-checked by separate code. The same validator checks manual, imported or reviewer-proposed schedules (`/scheduling/evaluate`).
   - **Scenarios** (absence, add or remove an employee, demand change, FTE change), compared against the baseline with the same metrics.
   - **Resilience.** The plan is re-solved with each person removed, to find key-person dependencies.
   - **Risk register.** Each risk has a severity, distinguishes existing defects from potential risks, and lists evidence and a mitigation. No invented probabilities.
   - **Found and worked around an OR-Tools 9.12 defect.** `add_abs_equality` on an expression with a constant offset negated the coefficients but not the offset, which silently corrupted the fairness terms. The engine now uses an explicit difference variable, and a regression test covers it.
3. **Scheduling API and storage** (`c28370a`):
   - Local routes: `/scheduling/example`, `/scheduling/precheck`, `/scheduling/evaluate`, `/projects/{id}/scheduling/models` (CRUD with optimistic versioning) and `/projects/{id}/scheduling/runs` (solve jobs with cancellation).
   - Project DB migration v6 adds `schedule_models` and an append-only `schedule_runs` table. Each run stores a SHA-256 fingerprint of the problem.
   - Audit events, registry status `available`, and regenerated `openapi.json`.
4. **Scheduling Lab UI** (`b863de7`):
   - A form-based editor with no JSON editing: staff, shifts, demand, rules and fairness, scenarios.
   - Pre-check, solve with progress and cancel, run history.
   - The run view shows status and explanation, conflicts, risk register, fairness metrics, a per-person table, the schedule grid, a scenario comparison and resilience.
5. **Scheduling Lab e2e** (`e2e/scheduling-lab.e2e.ts`): in the real Electron app it loads the example, pre-checks, solves through a backend job and checks the validated schedule, fairness table and persisted run.

### Defects found and fixed after the first implementation

- **Ready-line handshake broke.** `tests/test_server_process.py` failed (2 tests) after the scheduling router started importing OR-Tools at backend startup. On Windows, `ortools/__init__.py` prints `load <dll>...` to stdout, which polluted the single JSON ready line (ADR-002). The desktop parser skips non-JSON lines, so the e2e tests still passed. Fixed in `backend/app/__main__.py`: all app imports run with stdout redirected to stderr.
- **Large rosters got no schedule.** Single-worker search returned `unknown` for 60 people × 8 weeks and 200 × 12 weeks. Fixed with a deterministic fallback, and the solver's wall-clock limit is now enforced by a watchdog (ADR-008 addendum).

### Scale check (generated rosters, 3 shift types, nights need a qualification; deterministic mode)

| Roster | Limit | Wall time | Status | Hard violations | Fairness (mean / worst deviation, w·h) |
|---|---|---|---|---|---|
| Example, 20 people × 28 days | 8 s | about 10 s* | feasible, optimised | 0 | 3.75 / 9.31; night gap 1 |
| 60 × 56 days | 20 s | 65 s | feasible, **fairness not optimised** (fallback) | 0 | 55.4 / 126.7 |
| 200 × 84 days | 60 s | 203 s | feasible, **fairness not optimised** (fallback) | 0 | 74.6 / 188.1 |

\*This run's own timer read 20,381 s because the machine was suspended during it; earlier runs of the same solve took about 10 s.

Model build and pre-check are not the bottleneck (0.02 s and 0.08 s). For rosters of 60+ people, fairness optimisation needs either much more time or the non-reproducible parallel mode (`workers > 1`, available in the API but not yet in the UI). That is the top next priority.

## 6. How the master directive maps onto the existing design

| Directive concept | Existing WorkForge element (not duplicated) |
|---|---|
| Case | Project (folder plus SQLite), with audit history and backups |
| Analysis round | WRP review round (export → import → verification response) |
| Claude analysis package export and response import | WRP export (preview, anonymisation, confirmation) and import (JSON, ZIP, Markdown) |
| Verification statuses | `VerificationStatus` and user decisions in the Review Center |
| Recommendation verification | Cross-Validation Engine (8 deterministic methods), plus `scheduling/evaluate` for proposed schedules |
| Risk register | Per-engine findings; scheduling `RiskItem` |

## 7. Remaining gaps and limitations (not implemented)

- Scheduling models are entered in the form editor. **Importing staff, absences or an existing rota from an attached XLSX or CSV is not implemented yet.** Neither is exporting a schedule back to Excel.
- The Cross-Validation Engine does not yet call `scheduling/evaluate` for reviewer-proposed schedules, and WRP packages do not yet include scheduling runs.
- Phases 7 (Statistics, Graph), 8 (Simulation Lab), 9 (generic Optimization Lab), 11 (Model and Report Studio) and 12 (packaging, signing) are still planned.
- Importers for PDF, DOCX, XML, TXT and Markdown sources are not implemented.
- There is no universal canonical model across engines yet. Each engine has its own typed contracts.
- Backup restore is not implemented.
- Frontend API types are still hand-mirrored (ADR-006 amendment).
- Single-worker CP-SAT on larger horizons usually returns `feasible` rather than `optimal` within the time limit. That is correct reporting, but the quality gap to the bound is visible in `objective` versus `best_bound`.

## 8. Recommended next steps

0. Fairness at scale: expose the parallel mode ("faster, not reproducible") in the UI and/or add large-neighbourhood search seeded by the fallback schedule; re-measure the 60/200-person rosters.
1. Import a scheduling model from an attached workbook or CSV: column mapping for staff, absences and demand, reusing the File Intelligence loaders.
2. Feed scheduling runs into WRP packages, and let Cross-Validation verify reviewer-proposed schedules or weights through `scheduling/evaluate`.
3. Export a schedule to a new XLSX, never overwriting the original, with X-Ray-style preservation warnings.
4. Generate frontend types from `openapi.json` (Phase 12 item, now more valuable).

## 9. Final verification (2026-11-30, branch head)

| Suite | Result |
|---|---|
| Backend `pytest` | **757 passed, 1 skipped** |
| `npm run typecheck` | clean |
| Frontend `vitest` | **160 passed** (16 files) |
| Desktop `vitest` | 47 passed (baseline; desktop code unchanged this session) |
| `npm run test:e2e` | **4 passed**, including the new Scheduling Lab test |

Claude exchange (WRP export, import, verification) is covered by backend API tests (`test_review_exports_api.py`, `test_review_import_api.py`, `test_review_verification_api.py`) and Review Center component tests. There is no e2e round-trip test for it.
