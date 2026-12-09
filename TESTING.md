# Testing

| Suite | Command | What it proves |
|---|---|---|
| Backend unit and integration | `cd backend && .venv/Scripts/python.exe -m pytest` | API behaviour, auth, error envelope, real process handshake and shutdown |
| Typecheck | `npm run typecheck` | Renderer and main/preload compile under `strict` |
| Frontend unit | `npm run test:frontend` | Components and IPC validation (vitest) |
| End-to-end | `npm run test:e2e` | Builds, launches real Electron, backend round trip, renderer isolation, no orphan backend after quit |
| Native imports | `backend/.venv/Scripts/python.exe scripts/check-native-imports.py` | Native wheels load under Smart App Control |
| Desktop unit | `npm run test:desktop` | IPC validation, launch command, bridge contracts |
| API types | `npm run check:api-types` | Generated TypeScript types match `openapi.json` |
| Portable build | `npm run package:portable` then `npm run smoke:portable` | Bundled backend starts; `WorkForge.exe` reaches ready and creates a project |
| Offline | `scripts/offline/run-offline-check.ps1 -WaitForOfflineMinutes 10` | All suites with networking actually off (needs the user to disable networking) |
| Real-workbook regression | `backend/.venv/Scripts/python.exe scripts/real_workbook_regression.py <workbook> --out report.json` | The workbook engines run on a **temporary copy**. The report holds counts and timings only, and the original's SHA-256 must be unchanged. Never commit the workbook |
| Reproducible build | `npm run check:reproducible` | Two builds on this machine give byte-identical packages (every file, `BUILD-INFO.json` excluded) |
| Licence inventory | `npm run licences` | Every shipped component has a declared licence (exit 1 if any is unknown) |

## Breadth: what the tests do and do not establish

- **Cross-domain synthetic scenarios** (`backend/tests/test_cross_domain_scenarios.py`): hospital patient flow,
  a manufacturing production plan, retail year over year and project task dependencies. Each answer is checked
  against a value the test computes independently (brute force, direct counting, plain BFS), never against
  WorkForge's own output.
- **Generated fixtures** in the engine tests cover each workbook feature on its own: dynamic references, names,
  structured references, multiple regions, absence registers and macros (never run).
- **One real workbook** (the user's schedule `.xlsm`) is run as a regression fixture on a temporary copy
  (`docs/evidence/real_workbook_regression_2026-12-04.json`).
- **Not established:** compatibility with workbooks in general. One real workbook and synthetic data passing does
  not show that other real workbooks work; each new kind of workbook needs its own regression run.

## X-Ray consistency, classifier review and focused analysis (2026-12-09, branch `xray-consistency`, code at `3094991`)

Every row is a complete run after the last code change.

| Suite | Result |
|---|---|
| Backend | **1348 passed, 1 skipped, 0 failed**. The skipped test needs symlinks, which this machine does not permit. The first attempt stopped at collection: Windows application control blocked one compiled module of `statsmodels` once (`DLL load failed … programkontrollprincip`). The same unchanged file imported normally right after, and the complete rerun is the result shown. No security setting was changed |
| Frontend (vitest) | **302 passed** (40 files) |
| Desktop | **56 passed** |
| Typecheck, `check:api-types`, `export_openapi.py --check` | clean |
| Native imports (`check-native-imports.py`) | 19/19; no new dependencies |
| e2e, dev build | **23 passed** (5.4 min) |
| Real-workbook regression (`docs/evidence/real_workbook_regression_2026-12-09_consistency.json`) | two runs on a temporary copy in separate processes, one of them with `--repeat`; every step and every check passed |

What the regression checks on the real workbook:
- **Cross-engine consistency:** file inspection, X-Ray and Structure agree on formulas (136,957), missing cached
  values, empty-text results, hidden sheets and sheets. Before this branch, the missing counts were 30,620, 20,257
  and 30,620.
- **Reproducible results:** digests of findings with their class, sheet dependencies and sheet roles are equal across
  the two processes and within the repeat. All deep counts except time are equal.
- **Focused coverage:** every sheet with formulas, in 46 units. 136,957 cells analysed, 0 approximate and 0 not
  analysed, so the coverage adds up. Missing-cache cells and possibly stale cached values are equal to the record.
- **The written export:**
  - XLSX: 25 unique tab names, all 136,957 formula rows and every missing-cache row, and sheet names with å/ä/ö
    unchanged.
  - The incompleteness reason and every warning are in the Report tab.
  - PDF: the 4 tables longer than 1,500 rows are labelled as cut, and the pages show the INCOMPLETE banner.
  - All SVG charts are stamped INCOMPLETE ANALYSIS.
- **The original file:** its SHA-256 was the same before and after, and so was the copy's. The hash itself is not
  published.

New tests:
- `test_focus.py`: closures, unknown dependence (both measures), inputs, dynamic references giving approximate
  cells, cancel and resume, overlapping targets, invalid targets.
- `test_xray_focus_api.py`: run, list, already complete, cancel then resume keeping finished units, a changed file
  refused, stale after re-analysis, invalid target, no X-Ray, the v18 to v19 migration, and the export section.
- `test_classifier_rules.py`: the six patterns, each with a near miss.
- `test_cached_value_definition.py`: one definition across the engines.
- Architecture confidence tests, the whole-column priority reservation, `FocusPanel.test.tsx` and
  `xray2Panels.test.tsx`.

Not established:
- **Installed build and offline:** neither was rerun for this branch.
- **One workbook:** the real-workbook checks cover one workbook. The classifier rules were written after reviewing
  its findings, so they are tested on synthetic near misses as well, not only on that workbook.

## Workbook X-Ray 2.0 and universal analysis export (2026-12-07, branch `xray-advanced-export`, code at `02b99bb`)

Every row below is a complete run on this branch, after the last change to that suite's code.

| Suite | Result |
|---|---|
| Backend | **1305 passed, 1 skipped, 0 failed** (582 s); the skipped test needs symlinks, which this machine does not permit |
| Frontend (vitest) | **296 passed** (39 files) |
| Desktop | **55 passed** |
| Typecheck, `check:api-types`, `export_openapi.py --check` | clean; contract and generated types up to date |
| Native imports (`check-native-imports.py`) | 19/19; no new dependencies |
| e2e, dev build | **23 passed** (5.3 min): the 22 earlier specs, with `rule-builder` extended by an XLSX export, plus the new `xray-export` |
| Real-workbook regression (`docs/evidence/real_workbook_regression_2026-12-07_xray2.json`) | 6/6 steps OK, including X-Ray Deep and Fast and every export format. Counts only; a separate check found none of the workbook's sheet or defined names in the report. The SHA-256 was taken with `sha256sum` before and after the run and is unchanged (`1ec4c162…1139`) |

What the new tests cover:
- **Anomaly classes:** classes and reasons, run breaks, and exceptions that go stale.
- **Values and modes:** cached-value states (unknown is never 0), Fast/Deep, and priority ranges.
- **Dependency graph:** the expansion budget, the persisted index (search, upstream and downstream, range
  detail), and the architecture view.
- **Large workbooks:** a 100,001-formula workbook in Fast and Deep mode, exported to every format.
- **Export renderers:**
  - PDF contents with exact page numbers.
  - XLSX exact floats, CSV ZIP and JSON round trips.
  - Self-contained HTML, and valid PNG/SVG.
  - Cancel inside rendering.
- **View rules:**
  - The view parity fixture, shared by Python and TypeScript.
  - Pinned view columns for the X-Ray anomalies and Review Center findings.
  - The Review Center view selects exactly the findings the server-side filter returns.
- **Every module:** all 12 modules in all 7 formats, incomplete labels, local history with audit, and a tamper check.
- **UI flow:** the Export dialog (mode, then format, then job with progress and cancel, then Save, then
  confirmation), the anomaly filters, approval and paging, the dependency explorer, and the coverage and
  architecture panels.

Defects found and fixed during this work, each with a regression test:
- **Ticking an anomaly row collapsed the "Show more" rows** (`23259f7`).
- **A late "analysis finished" event remounted the X-Ray viewer.** This closed an open dialog. It was seen once in
  a full e2e run, and the X-Ray spec then passed 4/4 when repeated alone. The cause is inferred, not reproduced: job
  polling pauses while the backend's health check reports it not ready, but the viewer could already load the new
  record. The record is now reloaded in place (`02b99bb`), and the next full e2e run passed 23/23.

Not established:
- **Performance:** Fast mode on the real workbook took 52 s against 58 s for Deep, because reading and parsing the
  file dominates.
- **Only two screens offer "Current view":** the others have no on-screen filter (see docs/MODULE_COMPLETION.md §7).
- **Offline:** the full offline rerun was not repeated.
- **Installed build:** e2e was not run against an installed build for this branch.

## 1.0.0 private release (2026-12-07)

The full campaign after the last code change, plus tests of the **installed** build (details in
[docs/PRIVATE_RELEASE_HANDOFF.md](docs/PRIVATE_RELEASE_HANDOFF.md)).

| Suite | Result |
|---|---|
| Backend | **1263 passed, 1 skipped, 0 failed** (594 s). Skipped: symlinks not permitted on this machine |
| Frontend (vitest) | 246 passed (34 files) |
| Desktop | 54 passed |
| Typecheck, `check:api-types` | clean; generated API types up to date |
| e2e, dev build | **22 passed** (4.4 min) |
| e2e, **installed** `WorkForge.exe` (`WF_APP_EXE`) | **22 passed** (5.4 min) |
| `scripts/verify-installed.mjs` (copy of the real data folder) | 7/7 checks OK |
| Release zip extracted and verified by the installer's SHA256SUMS check | OK |
| Real workbook SHA-256 before and after | unchanged |
| Full offline rerun (networking disconnected) | **not repeated for 1.0.0** (last: `bae5632` (formerly `0dd44a8`, see docs/HISTORY_REWRITE.md), 2026-12-04) |

Final release audit, the same day, with no code change in between: backend 1263 passed / 1 skipped, frontend 246, desktop 54,
e2e 22/22 on the installed build and 22/22 on the dev build, verify-installed 7/7, real-workbook regression 5/5 steps
(`docs/evidence/real_workbook_regression_2026-12-07.json`). A fresh package built from `main` matched the release zip's
`SHA256SUMS.txt` exactly ([docs/FINAL_RELEASE_REPORT.md](docs/FINAL_RELEASE_REPORT.md)).

Two defects were found only by running the e2e suite against the installed build, and both are fixed:

- the Review Protocol schemas were missing from the package;
- a selection race in Comparison Studio.

Run the e2e suite against an installed build like this:

```powershell
$env:WF_APP_EXE = "$env:LOCALAPPDATA\Programs\WorkForge\WorkForge.exe"; npx playwright test -c e2e/playwright.config.ts
```

Installed-build check: `node scripts/verify-installed.mjs [--existing-data <data folder>]`. It works on temporary
copies only.

## Final campaign (2026-12-04, code commit `5fa8ac0`)

Every row is a complete run of the suite after the last code change.

| Suite | Result |
|---|---|
| Backend | **1263 passed, 1 skipped, 0 failed** (877 s). Skipped: `test_grants_settings_api.py:94`, "symlinks not permitted on this machine". |
| Frontend (vitest) | 246 passed (34 files). One run of 14 had one failure that did not recur in 13 further runs (2 under parallel load); the test name was not captured. |
| Desktop | 54 passed |
| Typecheck, `check:api-types` | clean; `openapi.json` re-exported, no change |
| Production build | OK; production CSP is `connect-src 'self'` |
| e2e (17 spec files) | **22 passed** (5.1 min), 0 skipped, 0 flaky |
| Native imports | 19/19 |
| Portable build + smoke | OK (13,754 files, 1,055 MB). The bundled backend starts; the window opens; a project is created. |
| Reproducible build | identical: 13,756 files, two builds, `BUILD-INFO.json` excluded |
| Real workbook regression | every step OK, original SHA-256 unchanged (`docs/evidence/real_workbook_regression_2026-12-04_final.json`) |
| Offline rerun | **passed** on `0dd44a8` (16:57–17:12, Wi-Fi disconnected, DNS/TCP probes failed): backend 1263 passed / 1 skipped, frontend 246, desktop 54, e2e 22/22. **0 non-loopback TCP connections, 0 UDP endpoints**; 0 Code Integrity blocks ([evidence](docs/evidence/OFFLINE_EVIDENCE_2026-12-04.md)) |
| Independent Windows environment | **not verified** |

Previous campaign (2026-12-03, `d76d964` online and `3a69696` offline): backend 1169 passed and 1 skipped,
frontend 236, desktop 54, e2e 18/18. The real offline run then showed **0 non-loopback TCP connections and
0 UDP endpoints**, and no Code Integrity blocks.

Earlier campaign (HEAD `7dbce7e`, OR-Tools 9.12 blocked by Smart App Control): backend 1090 / 1 skipped /
63 failed, e2e 15 / 3 failed. Every failure was a refused solve. Each one is listed in
docs/ORTOOLS_DIAGNOSTIC.md, and all of them pass now. Real offline run on that HEAD (16:29, networking off):
same results as online, and **0 non-loopback TCP connections, 0 UDP endpoints**.

Rules: a test is reported as passing only after it has been executed. Never
hide a failing test. Every fixed defect gets a regression test.

## Known timing-sensitive tests
- `backend/tests/engines/review_protocol/test_importer.py::test_large_document_parses_quickly`
  has a 5 s wall-clock bound and can fail under heavy machine load; it passes in isolation.
- Scheduling tests use short solver time limits; status assertions accept `optimal` or `feasible`,
  never assume optimality, and check hard rules through the independent validator.
