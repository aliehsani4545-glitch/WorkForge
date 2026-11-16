# Ultimate WorkForge — Roadmap & Task Board

Status legend: ✅ done and verified · 🔄 in progress · ⏳ planned · ⚠️ blocked/risk

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundation: Electron, React, Vite, FastAPI, secure IPC, backend lifecycle, tests | ✅ |
| 1 | Core: projects, storage, logging, errors, jobs, module registry, settings, backup foundation | 🔄 |
| 2 | File Intelligence | ⏳ |
| 3 | Workbook X-Ray | ⏳ |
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
| P1-01 | Storage: catalog DB, per-project folders, migrations | worker-backend | 🔄 |
| P1-02 | Projects, file grants, settings, audit, backup APIs | worker-backend | 🔄 |
| P1-03 | Job manager + jobs API (progress, cancel) | worker-backend | 🔄 |
| P1-04 | Frontend shell: layout, 16-section navigation, theming, design system, Dashboard, Projects, Settings | worker-frontend | 🔄 |
| P1-05 | OpenAPI export + generated TS types + drift test | lead | ⏳ |
| P1-06 | Integration, e2e for projects flow | lead | ⏳ |

## Known risks
- ⚠️ Windows Smart App Control blocks new native wheels (ADR-004). Distribution needs code signing.
- Excel formula values are never recalculated by openpyxl. The UI must state this honestly (Phase 2/3).

## Next action
Integrate P1-01..P1-04, then generate API types (P1-05).
