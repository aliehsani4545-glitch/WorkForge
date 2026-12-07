# Ultimate WorkForge — Roadmap & Task Board

Status legend: ✅ done and verified · 🔄 in progress · ⏳ planned · ⚠️ blocked/risk

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundation: Electron, React, Vite, FastAPI, secure IPC, backend lifecycle, tests | ✅ |
| 1 | Core: projects, storage, logging, errors, jobs, module registry, settings, backup and restore | ✅ |
| 2 | File Intelligence (tabular + TXT/MD/XML/DOCX/PDF documents) | ✅ engine, API, UI, e2e |
| 3 | Workbook X-Ray + deep structure + INDIRECT/OFFSET from literals | ✅ engine, API, UI, e2e |
| 4 | Data Intelligence | ✅ engine, API, Data Studio UI, e2e |
| 5 | Rule Engine | ✅ engine, API, Rule Builder UI, e2e |
| 6 | Review Protocol (WRP) + Cross-Validation + Review Center, review comparison | ✅ incl. e2e |
| 7 | Statistics Lab + Graph Studio | ✅ engine, API, UI, e2e |
| 8 | Simulation Lab | ✅ engine, API, UI, e2e |
| 9 | Optimization Lab (LP/MIP/CP) | ✅ engine, API, UI, e2e; HiGHS fallback when OR-Tools cannot load |
| 10 | Scheduling Lab + Comparison Studio | ✅ engine, API, UI, e2e (Comparison `available` since 2026-12-04: findings, graphs, models, date ranges, row alignment) |
| 11 | Report Studio + Model Studio | ✅ engine, API, UI, e2e |
| 11+ | Risk register, analytical case model (Parts 11 and 15) | ✅ API, UI, e2e |
| 12 | Stabilization, packaging, installer | ✅ 1.0.0 private release (2026-12-07): portable unsigned build, per-user installer with shortcuts and Settings > Apps entry, upgrade and uninstall with data kept, installed-build e2e and verification · pre-migration DB copies ✅ · licence inventory and SBOM ✅ · reproducible-build check ✅ · code signing: deliberately not done · Inno Setup definition not built · second Windows 11 machine ⏳ |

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
| P1-05 | OpenAPI export + drift test (TS type generation done in P1-05b) | lead | ✅ |
| P1-07 | app:// renderer protocol, single-instance fix | lead | ✅ |
| P2-01 | File Intelligence engine | worker | ✅ |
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
| P1-05b | Generated API types + contract checks (`gen:api-types`, `check:api-types`) | lead | ✅ |
| P1-08 | Backup restore (never overwrites; copies or re-creates deleted projects) | lead | ✅ |
| P2-04 | Document importers TXT/MD/XML/DOCX/PDF (DTD refused, size caps) | lead | ✅ |
| P3-02 | INDIRECT/OFFSET/defined names resolved from literals only, kept apart from formula edges | lead | ✅ |
| P6-02 | Review comparison (alternative analyses), verdicts only from verification | lead | ✅ |
| P7-01 | Statistics Lab; P7-02 Graph Studio | workers | ✅ |
| P8-01 | Simulation Lab | worker | ✅ |
| P9-01 | Optimization Lab | worker | ✅ |
| P10-09 | Comparison Studio | worker | ✅ |
| P11-01 | Report Studio; P11-02 Model Studio | workers | ✅ |
| P11-03 | Project risk register; P15-01 analytical case model | lead | ✅ |
| P12-01 | Portable unsigned Windows build + smoke test (docs/PACKAGING.md) | lead | ✅ |
| P12-02 | Per-user install script (verified SHA256SUMS, Start Menu, exact uninstall) | lead | ✅ |
| P16-01 | Optimization, Graph, Comparison and Review Protocol from `partial` to `available` (docs/MODULE_COMPLETION.md) | lead | ✅ |
| P16-02 | Absence registers, cross-domain scenarios, real-workbook regression script | lead | ✅ |
| P16-03 | Upgrade data preservation (pre-migration copies), licence inventory, reproducible-build check, installer definition (docs/INSTALL_AND_UPGRADE.md) | lead | ✅ (installer not built) |
| P12-03 | Code signing of every binary; build the installer | publisher | ⏳ needs the publisher's signing identity (docs/RELEASE_PREREQUISITES.md) |
| P12-04 | Test on a second, clean Windows 11 machine with Smart App Control on | publisher | ⏳ |
| P13-02 | OR-Tools diagnostic; HiGHS fallback for Optimization | lead | ✅ |
| P14-01 | Security review: production CSP without dev origins; backend starts without OR-Tools | lead | ✅ |

## Known risks
- ⚠️ Windows Smart App Control decides on unsigned native binaries by reputation. On 2026-12-03 it began
  blocking OR-Tools 9.12. 9.14.6206 loads now, but it is unsigned too, so this can recur. Optimization then
  falls back to HiGHS (SciPy); Scheduling has no fallback (docs/ORTOOLS_DIAGNOSTIC.md).
- ⚠️ Builds are unsigned: 335 of 387 binaries, including `WorkForge.exe`. The tested install path is a per-user
  PowerShell script; the Inno Setup definition is not built. Signing needs the publisher's identity.
- ⚠️ Workbook compatibility is established for one real workbook and synthetic fixtures only.
  INDIRECT/OFFSET with computed arguments and macro dependencies are not resolved (docs/MODULE_COMPLETION.md §5).
- ⚠️ Not verified on an independent Windows machine (no remote, CI, Sandbox or Hyper-V available).
- Excel formula values are never recalculated; formulas without cached values are "unknown", never 0.
- OR-Tools 9.12 `add_abs_equality` mis-negates constant offsets; the scheduling engine works around it (ADR-008).
- `defusedxml` is not installed; workbook XML is parsed by the stdlib (expat 2.6.4 limits entity expansion,
  external entities are never fetched). Documents refuse DTDs.

## Next action
1.0.0 is released privately (docs/PRIVATE_RELEASE_HANDOFF.md) and the source is public on GitHub (once published)
(docs/PUBLIC_RELEASE_SECURITY_AUDIT.md). Code signing is deliberately not planned. Open items:
- a test on a second Windows 11 machine (docs/RELEASE_PREREQUISITES.md);
- the protobuf and pyarrow advisories, at the next dependency update (docs/PUBLIC_RELEASE_SECURITY_AUDIT.md section 6);
- a decision on an open-source licence (currently all rights reserved).
