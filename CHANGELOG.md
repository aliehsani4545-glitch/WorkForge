# Changelog

## [Unreleased] - X-Ray consistency, classifier review and focused analysis (branch `xray-consistency`)

Prompted by a review of a real export (the workbook itself is private and is not part of the repository).

- **One definition of a missing cached value** (`37109dd`):
  - A formula's cached value is *missing* only when the file stores no result. A cached empty text result is a known
    value.
  - File inspection, X-Ray and Workbook Structure used to disagree: two engines also counted empty text as missing.
    On the reviewed workbook, about a third of the "missing" cells were empty text.
  - All three engines and the verification context now use one function, and the empty-text count is shown beside
    the missing count.
  - Records analysed before this change keep their old counts until the file is inspected or analysed again.
    Structure's "affected downstream" count is lower, because empty-text cells are no longer treated as unknown.
- **Export completeness** (`8d3fc83`):
  - With the stored dependency index, the X-Ray XLSX lists every formula (with its cached-value state) and every
    formula without a cached value, not only the capped list in the record. Without an index, the titles say
    "first N of M".
  - New table of formula cells that depend on an unknown value.
  - PNG and SVG charts of an incomplete analysis or a filtered view are stamped as such.
- **Sheet roles with evidence** (`8f85ee6`):
  - Every role has a confidence (high, medium or low), alternatives and the name hint used. Hidden support is a flag
    beside the role, not a role.
  - The method is described in the app and in the export. Roles are structural guesses, never business meaning.
  - A workbook with macros gets "values written by macros" as an alternative where it applies.
- **Classifier** (`07c258d`, `243d322`):
  - Six structural patterns behind formula deviations are recognised as likely intentional: the anchor of a run, a
    label formula, a category total, a reference that skips a whole empty column, a transposed run, and a totals
    line with its own formula.
  - Each pattern is tested together with a near miss that must keep its class.
  - Configuration confidence is capped when a sheet also reads other sheets.
  - The medium and low findings of the reviewed workbook were checked one by one in a private review. None was a
    real error; one is a harmless redundant condition.
- **Focused analysis** (`b82a45a`):
  - Cell-level upstream and downstream analysis of chosen sheets or ranges, answered from the stored index. It also
    shows unknown-value dependence and the direct inputs.
  - Runs as a job with progress and cancel. Finished units are saved, so a cancelled run resumes with the rest.
  - The file's SHA-256 is checked first, and a changed file is refused. Results of an older X-Ray are marked stale.
  - Coverage counts analysed, approximate (because of a dynamic reference) and not analysed cells separately.
  - New tab in the X-Ray viewer, and a section of its own in the export that never changes the X-Ray's completeness.
  - A whole-column priority range now reserves expansion budget only for its used rows.
- **Regression script:** `scripts/real_workbook_regression.py` now also checks:
  - that the engines agree on missing, empty-text, hidden-sheet and sheet counts;
  - reproducible digests of findings, sheet dependencies and roles (`--repeat`);
  - focused coverage over every sheet;
  - the written XLSX and PDF: unique tab names, every formula and missing-cache row, incompleteness and warnings
    carried, PDF row caps labelled, and chart stamps.

## [Unreleased] - Workbook X-Ray 2.0 and universal analysis export (branch `xray-advanced-export`)

- **Workbook X-Ray 2.0, backend** (`427c75e`):
  - **Formula anomaly classes:** Critical, High, Medium, Low, Informational and Likely intentional. Each finding
    states why it was flagged and why it got its class (R1C1 form, offsets, its own run in the other direction,
    run position, summary formulas and periodic patterns).
  - **Run breaks:** constants and empty cells inside formula runs are reported.
  - **Every finding is listed.** Approved exceptions are stored per project; they mark findings, never hide them,
    and go stale when the formula changes.
  - **Cached-value states:** zero, empty text, missing cache and unknown are kept apart, read from the file's XML.
    An unknown is never shown as 0, and dependence on unknowns is propagated in Deep mode.
  - **Fast and Deep modes**, priority ranges, an expansion budget, real progress and cancel.
  - **Graph coverage report** and a persisted dependency index: search, upstream and downstream to a chosen depth,
    paged range detail. The whole graph is never rendered.
  - **Architecture view:** sheet roles with evidence, layers, bottlenecks and cut points, with a disclaimer.
  - Migration v18.
- **Universal analysis export, backend:**
  - **Document model and seven formats** (`17eaf06`, `9b822e4`, `e4a4b07`), for all 12 modules:
    - PDF with contents, page numbers, charts and warnings.
    - XLSX with exact floats.
    - CSV in a ZIP with `metadata.json` and `README.txt`.
    - JSON, compact, with the complete engine result.
    - Self-contained HTML.
    - PNG and SVG charts.
  - **Modes:** full report, and current view. A current-view export states its filters in the file, and its
    rules match the screen's (shared parity fixture).
  - Export jobs report progress and can be cancelled inside rendering.
  - **Local export history and audit:** records are checked for tampering by SHA-256, with no telemetry.
- **Desktop** (`51eed9a`): exports are saved through the native Save dialog by the main process. The content route
  is main-only.
- **Frontend:**
  - API clients and types (`2655384`).
  - One Export button in every module: mode, then format, then a job with progress and cancel, then Save, then a
    confirmation with the incomplete label, rows of the view and rendering notes (`ff31284`).
  - **X-Ray UI** (`12e8dfe`):
    - Anomalies tab with class filters, sorting, selection and approving exceptions.
    - Dependency explorer.
    - Coverage and values.
    - Architecture.
    - Fast/Deep and priority ranges in the analysis options.
  - **Current view** on the X-Ray anomalies table and the Review Center findings tab (`eeecb09`).
  - **Fixed:** ticking a row collapsed the anomaly rows shown by "Show more"; covered by a regression test
    (`23259f7`).
- **Fixed after the branch review:**
  - Deep mode is no longer labelled "complete" in the app or in the Swedish guide; it can still run out of
    expansion budget on very large workbooks, and the result then says so.
  - An error code that only appears inside a string literal (for example `"#N/A"` as display text) is no longer
    classed Critical as a hard-coded error.
  - The scan for constants and gaps in formula runs gives each direction its own limit. When a limit is reached, the
    analysis is marked incomplete with a warning, instead of stopping silently and skipping the row direction.
  - CSV exports put an apostrophe before text that starts with `=`, `+`, `-`, `@`, tab or carriage return, as the
    Report Studio CSV already does, so opening the file cannot run formulas or DDE commands from imported text. The
    README says so; JSON and XLSX keep the exact text.
  - The Save dialog's fallback name takes its extension from the export's content type instead of always `.pdf`.
  - **Fixed:** a late "analysis finished" event remounted the X-Ray viewer, which closed an open dialog and reset the
    tab. The record is now reloaded in place (`02b99bb`).
- **Tests and evidence:**
  - Engine, API, renderer and round-trip tests, and a 100,001-formula workbook in Fast and Deep mode exported to
    every format.
  - e2e specs for the X-Ray flow and for PDF, current-view and XLSX exports (`e5df245`).
  - The real-workbook regression covers X-Ray 2.0 and every export format. It records counts only and leaves the
    original's SHA-256 unchanged.

## [1.0.0] - 2026-12-07 (private release, unsigned)

- **Installer:** `Install WorkForge.cmd` / `Install-WorkForge.ps1`, per user and without admin rights. It adds
  desktop and Start Menu shortcuts and an entry under Settings > Apps, and refuses to run while WorkForge runs from
  the target. Uninstalling from Settings removes the program and keeps the user data (`add153f`).
- **Fixed, found by testing the installed build:**
  - The Review Protocol schemas were missing from the package, so review export and import failed in the installed
    app. The schemas are now packaged, and the build fails if they are absent (`add153f`).
  - Comparison Studio could compare a file with itself when a choice was made right after the form appeared: a
    passive effect overwrote it. Fixed with layout effects (`8fc53c8`).
- **New tools:**
  - `scripts/verify-installed.mjs` checks an installed build.
  - `WF_APP_EXE` runs the e2e suite against an installed build.
  - `scripts/scan_history.py` scans the history for secrets and personal data.
  - A CycloneDX SBOM (`docs/sbom/workforge.cdx.json`).
- **Publication:** LICENSE (all rights reserved, no open-source licence), SECURITY.md, CONTRIBUTING.md, Swedish
  user guides (`docs/sv/`), docs/PRIVATE_RELEASE_HANDOFF.md and docs/PUBLIC_RELEASE_SECURITY_AUDIT.md.
- **Deliberately not done:** code signing, a built Inno Setup installer, a public binary download.

## [Unreleased before 1.0.0]

### Final functional completion (2026-12-04)
- Optimization Lab, Graph Studio, Comparison Studio and Review Protocol moved from `partial` to `available`;
  each closed gap is listed with its test in docs/MODULE_COMPLETION.md.
  - Optimization: HiGHS all-different and first-feasible, capacity planning, trade-off curve, exact aggregate
    rule mapping (`fbea748`).
  - Graph: resolved dynamic references, structured references, staleness, process and entity graphs (`9eedbb3`).
  - Comparison: findings diff, graphs and models kinds, date ranges, row alignment (`28ef0bd`).
  - Review Protocol: results and pinned case versions in packages, pseudonymised result text, the
    `result_metric_check` and `optimization_scenario` methods, and proposals saved only as new models (`2de9de1`).
- Schedule import: separate absence registers (person, from, to, kind), mapped and confirmed explicitly. Every
  skipped row is reported (`4ad3e60`).
- Cross-domain synthetic scenarios checked against independent calculations. The real-workbook regression script
  runs on a temporary copy and writes counts-only evidence (`ab63f9e`).
- Upgrades keep a copy of each database before migrating it (`*.pre-migration-v<N>.bak`, never overwritten, left
  out of backups).
- Release preparation: licence inventory (`npm run licences`, docs/THIRD_PARTY_LICENCES.md), reproducible-build
  check (`npm run check:reproducible`), Inno Setup definition (written, not built), and
  docs/INSTALL_AND_UPGRADE.md (`d471b86`). Code signing and the second-machine test are still not done.

### WorkForge 2.0 completion (2026-12-01 to 2026-12-03, `09025f3`..HEAD)
- Shared results index for all analytical modules (`09025f3`): one envelope with provenance, metrics with unit
  and basis (`None` = not computable), findings classed as fact/calculation/assumption/inference/
  recommendation/unverified/limitation.
- New sections: Statistics Lab (`ec2a776`), Graph Studio (`685f070`), Simulation Lab (`ad57c11`, migration v13),
  Optimization Lab (`a12ab94`, v14), Report Studio (`8dec26b`, v16; PDF, DOCX, XLSX, HTML, Markdown, JSON, CSV),
  Comparison Studio (`94d0886`), Model Studio (`4048489`, v17). All 16 sections are implemented.
- Project risk register (`cd74685`) and analytical case model with pinned fingerprints and append-only versions
  (`c3a418d`, v15); risk entries from an older file version are flagged stale.
- Backup restore (`ee30ac4`); generated API types with compile-time contract checks (`e6df97f`); document
  importers TXT/MD/XML/DOCX/PDF with DTDs refused (`9f1f099`); review comparison of alternative analyses
  (`0980853`); INDIRECT/OFFSET/defined names resolved from literals only (`504fa2f`, `4918580`).
- Portable, unsigned Windows build with bundled Python and a smoke test (`04c4d97`, docs/PACKAGING.md).
- e2e specs for X-Ray, Data Studio, Rule Builder, Review Center, Projects (risks, cases), Settings/Dashboard
  (`8a66cc0`), in addition to the module specs.
- Security: the production CSP no longer allows the dev server (`44651cf`); the backend starts without OR-Tools
  and refuses solves with `503 solver_unavailable` (`7dbce7e`) after Smart App Control began blocking its DLLs.
- OR-Tools 9.14.6206 (`3a305e8`): Smart App Control blocked 9.12's DLLs. 9.14 loads (also unsigned).
  `GET /system/info` and the Dashboard report each solver's availability and the reason.
- HiGHS (SciPy) fallback for Optimization LP/MIP when OR-Tools cannot load (`699d5d3`), cross-checked against
  OR-Tools. All-different constraints and Scheduling still need OR-Tools.
- Per-user install script with SHA256SUMS verification and exact uninstall (`6391dab`). Header titles never
  truncate (`5604e64`).
- docs/ORTOOLS_DIAGNOSTIC.md: Code Integrity evidence, the 66 failures by test, signing requirements and costs.
  Corrected: `WorkForge.exe` is unsigned (Electron's npm binary is not signed upstream).
- Offline harness: a relative `-OutDir` is resolved before the suites change directory (`3a69696`). Final offline
  run passed. Release audit and prerequisites: docs/RELEASE_AUDIT.md, docs/RELEASE_PREREQUISITES.md.
- Fixed: Report Studio no longer claims byte-determinism (`71f39ab`); Report editor lost typing on a late
  refetch (found by its e2e, fixed in the worker branch).

### Offline verification (2026-12-01, `47efc4c`)
- `e2e/offline.e2e.ts`: the whole desktop workflow through the real app (attach, inspect, X-Ray, schedule
  import, solve, impact, Excel export analysed by Data Intelligence and the Rule Engine, review package,
  response import, verification, scenario, UI, shutdown); fails on any renderer request outside the app.
- `scripts/offline/run-offline-check.ps1` + `monitor.ps1`: run every suite only once outbound networking is
  unavailable, and record every connection of the processes involved.
- Measured offline: backend 856 passed / 1 skipped, frontend 180, desktop 50, e2e 5; 0 non-loopback
  connections (docs/OFFLINE_VERIFICATION.md). Final report: docs/MILESTONE_REPORT.md.
- Fixed: `sample_data/__pycache__` left by executing `ward_roster.py` broke the sample-files test.

### Claude exchange end to end (2026-12-01, `47efc4c`)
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

### Scheduling milestone: scale, Excel, integration (2026-11-30, `47efc4c`)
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
