# Release-readiness audit

> **Historical record (2026-12-04).** Kept unchanged as evidence. The hashes cited here are from before the
> 2026-12-07 history rewrite (see [HISTORY_REWRITE.md](HISTORY_REWRITE.md)). The current state, version 1.0.0,
> published on GitHub, is in [FINAL_RELEASE_REPORT.md](FINAL_RELEASE_REPORT.md).

Date: 2026-12-04. Branch `milestone-excel-fairness`, fast-forwarded into local `main`, never pushed.

- **Last full verification:** code commit `5fa8ac0`. Every suite was run in full on it: backend, frontend,
  desktop, typecheck, API types, build, all e2e, native imports, package, smoke, reproducible build and the
  real-workbook regression. Later commits change documentation only.
- **Last offline run:** `0dd44a8` (2026-12-04, 16:57–17:12). Every suite passed with networking off and 0
  non-loopback connections ([evidence](evidence/OFFLINE_EVIDENCE_2026-12-04.md)).

## Verdict

**WorkForge is functionally complete.** All 16 sections are real, integrated modules with engine, API, UI and
tests, and every engine in the registry is `available`. The four modules that were `partial` were closed
requirement by requirement ([MODULE_COMPLETION.md](MODULE_COMPLETION.md)). Phases P0–P11 are done and
verified. Phase 12 (packaging) is done except for the parts that need the publisher.

**It is not yet ready for public distribution.** These prerequisites remain:
- code signing;
- building and signing the installer (the definition is written);
- a test on a second Windows 11 machine.

They are described in [RELEASE_PREREQUISITES.md](RELEASE_PREREQUISITES.md).

## A. Fully implemented and tested (on the development machine, online and offline)

| Phase | Requirement | Evidence |
|---|---|---|
| P0 | Electron + React + FastAPI foundation; secure IPC; backend lifecycle | `lifecycle.e2e.ts`: launch, health, graceful quit, no orphan backend, renderer without Node. `test_server_process`, `test_security`, desktop tests (54). |
| P1 | Projects, per-project SQLite with final migrations (v17), logging, error envelope, jobs, registry, settings, backup **and restore** | `test_projects_api`, `test_storage`, `test_jobs*`, `test_backups`, `test_backup_restore`, `test_grants_settings_api`, `settings-dashboard.e2e.ts`. Generated API types: `check:api-types`, 299 contract checks. |
| P2 | File Intelligence: tabular files plus TXT/MD/XML/DOCX/PDF (DTDs refused) | `tests/engines/file_intelligence`, `test_project_files_api`, `file-explorer.e2e.ts` (original file untouched) |
| P3 | Workbook X-Ray, deep structure, INDIRECT/OFFSET from literals only | `tests/engines/workbook_xray`, `workbook_structure`, `test_xray_api`, `test_structure_api`, `workbook-xray.e2e.ts`. Real 24-sheet workbook analysed on a temp copy; the original's SHA-256 is unchanged. |
| P4 | Data Intelligence / Data Studio | `tests/engines/data_intelligence` (incl. property tests), `test_data_quality_api`, `data-studio.e2e.ts` |
| P5 | Rule Engine / Rule Builder | `tests/engines/rule_engine`, `test_rules_api`, `rule-builder.e2e.ts` |
| P6 | Review Protocol (WRP), Cross-Validation, Review Center, review comparison | `tests/engines/review_protocol`, `cross_validation`, `test_review_*`, `test_wrp_schemas`, `test_claude_exchange_e2e`, `review-center.e2e.ts` |
| P7 | Statistics Lab; Graph Studio | `tests/engines/statistics`, `graph_intelligence`, `test_statistics_api`, `test_graph_api`, `statistics-lab.e2e.ts`, `graph-studio.e2e.ts` |
| P8 | Simulation Lab | `tests/engines/simulation`, `test_simulation_api`, `simulation-lab.e2e.ts` |
| P9 | Optimization Lab (LP/MIP/CP); HiGHS fallback | `tests/engines/optimization` incl. `test_highs_fallback` (same optima as OR-Tools), `test_optimization_api`, `optimization-lab.e2e.ts` |
| P10 | Scheduling Lab (import, solve, independent validation, impact, export to a new file); Comparison Studio | `tests/engines/scheduling`, `schedule_import`, `schedule_export`, `schedule_impact`, `test_schedule_*_api`, `test_scheduling_api`, `test_comparison_api`, `scheduling-lab.e2e.ts`, `comparison-studio.e2e.ts`, `offline.e2e.ts` |
| P11 | Report Studio (7 formats); Model Studio; risk register; analytical cases | `tests/engines/reporting`, `model_studio`, `test_reports_api`, `test_model_studio_api`, `test_risk_register`, `test_cases`, `report-studio.e2e.ts`, `model-studio.e2e.ts`, `projects.e2e.ts` |
| P12 (part) | Portable package; per-user install script; production CSP; offline operation | `package:portable` + `smoke:portable`; install, start and uninstall tested; CSP `connect-src 'self'`; two offline runs with 0 non-loopback connections ([evidence](evidence/OFFLINE_EVIDENCE_2026-12-03.md)) |

**Placeholder check.**
- All 16 sections have a page backed by real API calls, and every one is exercised by an e2e spec. No e2e spec
  mocks routes or the IPC bridge.
- A scan of pages and backend code found no "coming soon", `NotImplementedError` stubs, mock data or TODO
  placeholders.
- **Every engine in the registry is `available`; none is `partial` or `planned`.** The former `partial`
  engines and the gaps closed for each:
  - Optimization (`fbea748`): HiGHS all-different and first-feasible; aggregates mapped exactly or refused.
  - Graph (`9eedbb3`): staleness; structured and resolved dynamic references; process and entity graphs.
  - Comparison (`28ef0bd`): findings, graphs and models; date ranges; row alignment. Schedule cost is
    documented as unsupported (no cost data).
  - Review Protocol (`2de9de1`): results and pinned cases in packages; pseudonymised result text; two new
    verification methods; proposals saved as new models.

  Evidence for each is in MODULE_COMPLETION §1–4; each module's remaining limitations are listed there and in the
  completion report.

**Non-negotiable constraints, checked.**
- No AI, LLM, API keys or cloud services. No such dependency is in `requirements.lock` or `package.json`.
- The backend has no outbound network client. Its only socket is the server's own listener on 127.0.0.1.
- Data is stored locally. Solves are deterministic by default. Results are independently verified.
- Macros and VBA are never executed. Original workbooks are never overwritten.
- Recommendations are never executed automatically.

**Final numbers (`5fa8ac0` online; `0dd44a8` offline, same results, 0 non-loopback connections):**

| Suite | Result |
|---|---|
| Backend | 1263 passed, 1 skipped (`test_grants_settings_api.py:94`: symlink privilege) |
| Frontend | 246 passed. One unidentified intermittent failure in 14 runs (completion report, *Intermittent tests*) |
| Desktop | 54 |
| e2e (17 spec files) | 22 / 22 |
| Typecheck, API types, production build | clean |
| Native imports | 19/19 |
| Portable package + smoke | OK |
| Reproducible build | identical (13,756 files) |
| Real workbook (temp copy) | all steps OK; original unchanged |

The previous offline run (`3a69696`): backend 1169 passed and 1 skipped, frontend 236, desktop 54, e2e 18/18,
**0 non-loopback connections**.

## B. Implemented, but not independently verified

These items exist and pass their automated tests on the development machine. They have not been checked by a
second machine, a person, or the external application concerned.

| Item | What is missing |
|---|---|
| Whole application on another Windows 11 machine | Never run anywhere but the development laptop. No remote, CI, Windows Sandbox or Hyper-V is available. |
| Smart App Control behaviour of OR-Tools 9.14 elsewhere | It loads here, online and offline, on Windows' current reputation verdict. The files are unsigned. |
| Per-user installer | The PowerShell script was tested on this machine only. Unsigned. The Inno Setup definition is not built. |
| Reproducible build on another machine | Identical twice on this machine only. |
| HiGHS fallback in a real block | Tested with a simulated OR-Tools load failure, not under an actual Code Integrity block. |
| Report outputs in their target applications | DOCX checked for structure only, not opened in Word. PDF limited to WinAnsi characters. |
| Excel export in Excel | Checked by re-reading the file and comparing counts and contents. Chart, shape and style fidelity are not compared (docs/EXCEL_FEATURE_PRESERVATION.md). |
| Real-world data coverage | One real workbook (temp copy) plus synthetic fixtures. Scale checked with generated rosters (docs/SCHEDULING_BENCHMARKS.md). |
| Accessibility and usability | No assistive-technology or user test. The UI was checked through screenshots of all 16 sections (docs/PRODUCT_AUDIT.md). |
| Offline guarantee | Two runs with networking actually off, monitored by sampling. Not firewall-enforced, and a single machine. |

## C. Remaining release prerequisites

Details and acceptance criteria are in [RELEASE_PREREQUISITES.md](RELEASE_PREREQUISITES.md).

1. **Code signing of every binary.** 335 of 387 binaries are unsigned. This needs the publisher's identity:
   Microsoft Artifact Signing, or an OV certificate on a hardware token. `signtool verify` must pass on all
   files.
2. **Build and sign the installer** from `scripts/installer/WorkForge.iss` (written, not built: Inno Setup is
   not installed here). It needs the same signing identity. Then test install, upgrade and uninstall.
3. **A test on a second, clean Windows 11 machine with Smart App Control on**, online and offline, with the
   signed build.
4. **Publishing:** add a git remote and push when you decide to. Nothing has been pushed.

## Documentation and repository state

- **Consistent docs.** README, ROADMAP, ARCHITECTURE, CHANGELOG, TESTING, PACKAGING, ORTOOLS_DIAGNOSTIC and
  the completion report agree on the numbers above. Superseded "in progress" rows in ROADMAP were closed
  during this audit.
- **Offline evidence** is kept in `out/` and in an archive with SHA-256 values
  (docs/evidence/OFFLINE_EVIDENCE_2026-12-03.md). The raw logs are not committed, because they contain local
  paths and the user name.
- **Working tree:** clean. The only untracked folder is `.claude/` (local agent worktrees, excluded locally
  via `.git/info/exclude`).
