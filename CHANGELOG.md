# Changelog

## [Unreleased]

### Offline verification (2026-12-01, uncommitted)
- `e2e/offline.e2e.ts`: the whole desktop workflow through the real app (attach, inspect, X-Ray, schedule
  import, solve, impact, Excel export analysed by Data Intelligence and the Rule Engine, review package,
  response import, verification, scenario, UI, shutdown); fails on any renderer request outside the app.
- `scripts/offline/run-offline-check.ps1` + `monitor.ps1`: run every suite only once outbound networking is
  unavailable, and record every connection of the processes involved.
- Measured offline: backend 856 passed / 1 skipped, frontend 180, desktop 50, e2e 5; 0 non-loopback
  connections (docs/OFFLINE_VERIFICATION.md). Final report: docs/MILESTONE_REPORT.md.
- Fixed: `sample_data/__pycache__` left by executing `ward_roster.py` broke the sample-files test.

### Claude exchange end to end (2026-12-01, uncommitted)
- Verification method `schedule_scenario`: solves a reviewer-proposed scenario and the current model with the
  same deterministic options and re-validates both; CONTRADICTED only on proven infeasibility.
- Import checks the references a response cites (WorkForge finding ids, scheduling models, fingerprints,
  employee and shift ids) against the package's recorded ids (migration v11).
- Review Center "Add to model as scenario" (`POST .../reviews/findings/{key}/schedule-scenario`).
- Reviewer instructions explain scheduling proposals; packages with scheduling models replace employee names
  by ids in every string (a name leaked through file metadata before).
- Fixed: CP-SAT 9.12 process abort on infeasible problems whose construction failed (interleaved portfolio
  with an infeasible hint); also reachable from Lab solves and resilience checks.
- End-to-end test with a synthetic ward roster (`sample_data/ward_roster.py`), docs/CLAUDE_EXCHANGE_E2E.md.

### Scheduling milestone: scale, Excel, integration (2026-11-30, uncommitted)
- Change impact (`backend/app/engines/schedule_impact/`): before/after group composition,
  staffing capacity, rotation frequency (derived from demand), fairness targets and run deviations,
  and source-workbook formula dependents (direct kinds plus indirect levels 2-3). No solving; every
  figure carries its basis. API `POST .../scheduling/models/{m}/impact`, migration v10
  (`schedule_impacts`), Scheduling Lab "Change impact" panel.
- Review Center: scheduling findings (validator violations, shortfalls, conflicts, risks, impact
  risks) in internal findings and WRP packages; optional `scheduling` package section (WRP 1.0
  schema); employees by id, whole-name scrubbing.
- File Explorer: "Used by scheduling" panel (`GET .../files/{f}/scheduling-links`).
- Export: new Assignments sheet (long table for Data Intelligence and the Rule Engine).
- Earlier in this milestone: large-roster fairness, Excel import (docs/SCHEDULE_IMPORT.md),
  Excel export and write-back to a copy (docs/SCHEDULE_EXPORT.md).

### Phase 10: Scheduling (2026-11-29)
- Scheduling engine (`backend/app/engines/scheduling/`): OR-Tools CP-SAT model with hard rules
  (absences, qualifications, one shift per day, minimum rest across midnight, consecutive-day and
  shift-count limits, staffing min/max, protected assignments) and a configurable fairness policy
  (load shared by FTE x available days, weekend and tag balance, history, preferences, stability,
  overstaffing). Honest status (optimal only when proven), deterministic single-worker solves,
  readable pre-checks plus a solver core for infeasibility, independent re-validation of every
  result, scenarios, resilience (key-person) analysis and a risk register.
- Fixed: OR-Tools 9.12 `add_abs_equality` offset defect corrupted balance terms; explicit
  difference variable plus regression test (ADR-008).
- Scheduling API: example, precheck, evaluate, project models (CRUD, optimistic versioning),
  solve jobs with cancellation; project migration v6 (`schedule_models`, append-only `schedule_runs`).
- Scheduling Lab UI: form editor, pre-check, solve with progress/cancel, run history and results.

### Phase 6: Review Protocol import side
- Review import (.json/.zip/.md), findings with derived status, verification jobs, user decisions,
  verification-response export, review history, internal findings (backend; UI shipped earlier).

### Phases 2-6 (previously unrecorded here)
- File Intelligence, Workbook X-Ray, Data Intelligence, Rule Engine, WRP export, Cross-Validation
  Engine and Review Center, see git history (`af1776f` .. `ca20588`) and ROADMAP.md.

### Phase 0: Foundation
- Electron 45 main process: sandboxed renderer, session hardening, single-instance lock.
- Backend lifecycle manager: dynamic port via ready line, 256-bit session token passed
  by environment variable, three-layer shutdown.
- Validated IPC proxy (`window.workforge`), with main-only routes and sender-frame checks.
- FastAPI backend: health, info, engine registry and shutdown endpoints; bearer auth;
  Origin and Host checks; uniform error envelope.
- Fixed: CPython finalization abort (0xC0000005) on API-initiated shutdown (ADR-003).
- Dependency pins for Smart App Control compatibility (ADR-004).
- Tests: backend pytest (security, system, real-process lifecycle); Playwright-Electron e2e.
