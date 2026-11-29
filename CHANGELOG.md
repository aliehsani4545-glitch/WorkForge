# Changelog

## [Unreleased]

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
