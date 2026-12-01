# Ultimate WorkForge — Roadmap & Task Board

Status legend: ✅ done and verified · 🔄 in progress · ⏳ planned · ⚠️ blocked/risk

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundation: Electron, React, Vite, FastAPI, secure IPC, backend lifecycle, tests | ✅ |
| 1 | Core: projects, storage, logging, errors, jobs, module registry, settings, backup foundation | ✅ (restore: ⏳) |
| 2 | File Intelligence | ✅ engine, API, UI, e2e |
| 3 | Workbook X-Ray | ✅ engine, API, UI |
| 4 | Data Intelligence | ✅ engine, API, Data Studio UI |
| 5 | Rule Engine | ✅ engine, API, Rule Builder UI |
| 6 | Review Protocol (WRP) + Cross-Validation + Review Center | ✅ export, import, findings, verification, decisions, verification response, history |
| 7 | Statistics + Graph Intelligence | ⏳ |
| 8 | Simulation Lab | ⏳ |
| 9 | Optimization Engine (generic) | ⏳ (CP-SAT is in use inside Scheduling) |
| 10 | Scheduling | ✅ engine, API, Scheduling Lab UI · Comparison Studio ⏳ |
| 11 | Model Studio + Report Studio | ⏳ |
| 12 | Stabilization, packaging, installer, code signing | ⏳ |

See [docs/WORKFORGE_RECOVERY_REPORT.md](docs/WORKFORGE_RECOVERY_REPORT.md) for the verified state as of 2026-11-29.

## Task board

| ID | Task | Owner | Status |
|---|---|---|---|
| P0-01 | Repo, git, toolchain, dependency pins | lead | ✅ |
| P0-02 | Backend core: settings, auth middleware, error envelope, ready-line server, stdin watchdog | lead | ✅ |
| P0-03 | Desktop: BackendManager, IPC validation, secure window, preload bridge | lead | ✅ |
| P0-04 | Minimal renderer proving round trip | lead | ✅ |
| P0-05 | Acceptance e2e (launch → health → quit → no backend PID; renderer isolation) | lead | ✅ |
| P1-01 | Storage: catalog DB, per-project folders, migrations | worker-backend | ✅ |
| P1-02 | Projects, file grants, settings, audit, backup APIs | worker-backend | ✅ |
| P1-03 | Job manager + jobs API (progress, cancel) | worker-backend | ✅ |
| P1-04 | Frontend shell, 16 sections, design system, Dashboard, Projects, Settings | worker-frontend | ✅ |
| P1-05 | OpenAPI export + drift test (TS type generation: ⏳) | lead | 🔄 |
| P1-07 | app:// renderer protocol, single-instance fix | lead | ✅ |
| P2-01 | File Intelligence engine | worker | ✅ |
| P2-02 | Project files API + inspection jobs | worker | 🔄 |
| P2-03 | File Explorer UI | worker | 🔄 |
| P3-01 | Workbook X-Ray engine | worker | 🔄 |
| P6-00 | WRP 1.0 schemas + review data contracts | lead | ✅ |
| P2-02/03, P3-01 | Project files API, File Explorer UI, X-Ray engine | worker | ✅ |
| P6-01 | WRP import, findings, verification jobs, decisions, verification response, history (backend) | lead | ✅ |
| P10-01 | Scheduling engine: CP-SAT, hard rules, fairness, infeasibility core, validation, scenarios, resilience | lead | ✅ |
| P10-02 | Scheduling API + storage (models, append-only runs) | lead | ✅ |
| P10-03 | Scheduling Lab UI | lead | ✅ |
| P10-04 | Import scheduling model from attached XLSX/CSV; export schedule to new XLSX or write back to a copy (docs/SCHEDULE_IMPORT.md, docs/SCHEDULE_EXPORT.md) | lead | ✅ |
| P10-05 | Scheduling runs and change-impact analyses in WRP packages and internal findings; verify reviewer-proposed scenarios and add them to the model (docs/SCHEDULE_INTEGRATION.md, docs/CLAUDE_EXCHANGE_E2E.md) | lead | ✅ |
| P10-07 | Change impact: composition, capacity, rotation, fairness, workbook formula dependents | lead | ✅ |
| P10-06 | Scheduling Lab e2e test (example → pre-check → solve → results) | lead | ✅ |
| P10-08 | Offline verification: whole desktop workflow and all suites with networking unavailable (docs/OFFLINE_VERIFICATION.md) | lead | ✅ |

## Known risks
- ⚠️ Windows Smart App Control blocks new native wheels (ADR-004). Distribution needs code signing.
- Excel formula values are never recalculated by openpyxl. The UI must state this honestly (Phase 2/3).
- OR-Tools 9.12 `add_abs_equality` mis-negates constant offsets; the scheduling engine works around it (ADR-008). Re-check on upgrade.

## Next action
Milestone complete (P1-P6, see docs/MILESTONE_REPORT.md), committed and audited on `milestone-excel-fairness`
(not pushed). Next: review and merge into `main`, or new work as directed.

## Known risks (added)
- Backup restore not implemented yet.
- Inspection records stored as full JSON (preview rows) in project SQLite.
