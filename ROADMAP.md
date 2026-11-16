# Ultimate WorkForge — Roadmap & Task Board

Status legend: ✅ done and verified · 🔄 in progress · ⏳ planned · ⚠️ blocked/risk

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundation: Electron, React, Vite, FastAPI, secure IPC, backend lifecycle, tests | ✅ |
| 1 | Core: projects, storage, logging, errors, jobs, module registry, settings, backup foundation | ✅ (restore: ⏳) |
| 2 | File Intelligence | 🔄 engine ✅, API + UI in progress |
| 3 | Workbook X-Ray | 🔄 engine in progress |
| 4 | Data Intelligence | ⏳ |
| 5 | Rule Engine | ⏳ |
| 6 | Review Protocol (WRP) + Cross-Validation + Review Center (**priority**) | ⏳ |
| 7 | Statistics + Graph Intelligence | ⏳ |
| 8 | Simulation Lab | ⏳ |
| 9 | Optimization Engine | ⏳ |
| 10 | Scheduling + Comparison | ⏳ |
| 11 | Model Studio + Report Studio | ⏳ |
| 12 | Stabilization, packaging, installer, code signing | ⏳ |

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

## Known risks
- ⚠️ Windows Smart App Control blocks new native wheels (ADR-004). Distribution needs code signing.
- Excel formula values are never recalculated by openpyxl. The UI must state this honestly (Phase 2/3).

## Next action
Integrate P2-02/P2-03/P3-01; then X-Ray API + UI, then Phase 4.

## Known risks (added)
- Backup restore not implemented yet.
- Inspection records stored as full JSON (preview rows) in project SQLite.
