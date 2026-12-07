# WorkForge: final completion report (development release)

> **Historical record (2026-12-04).** Kept unchanged as evidence. The hashes cited here are from before the
> 2026-12-07 history rewrite (see [HISTORY_REWRITE.md](HISTORY_REWRITE.md)). The current state, version 1.0.0,
> published on GitHub, is in [FINAL_RELEASE_REPORT.md](FINAL_RELEASE_REPORT.md).

Date: 2026-12-04. Branch `milestone-excel-fairness`, fast-forwarded into local `main`.
- **Not pushed:** the repository has no remote, and no release was published.
- **Original workbook:** the user's workbook was never modified.
- **Windows security:** never weakened. Smart App Control stayed on, and no policy or registry key was edited.

## Summary

- **Every module is complete.** All 16 sections are real modules: engine, API, UI and tests. Every engine in the
  registry is `available`, and none is `partial` or `planned`.
- **The four formerly partial modules were closed with evidence, not relabelled.** These are Optimization Lab,
  Graph Studio, Comparison Studio and Review Protocol. Each requirement, its status and its test is listed in
  [MODULE_COMPLETION.md](MODULE_COMPLETION.md), sections 1–4. The workbook-intelligence and testing-breadth
  items are in section 5.
- **Final campaign (below):** every suite was run in full after the last code change (`5fa8ac0`). Backend 1263
  passed and 1 skipped; frontend 246; desktop 54; e2e 22/22. The packaged build starts, and two builds are
  byte-identical.
- **Not ready for public distribution.** Code signing, a built and signed installer, and a second-machine test
  are still missing. See *Remaining release prerequisites*.
- **Offline:** the same suites passed again with networking actually off, with 0 connections outside the
  machine ([OFFLINE_EVIDENCE_2026-12-04.md](evidence/OFFLINE_EVIDENCE_2026-12-04.md)).

## Final test campaign (2026-12-04, code commit `5fa8ac0`)

Every result below comes from a **complete** run of that suite on `5fa8ac0` or later. Commits after `5fa8ac0`
change documentation only.

| Suite | Command | Result |
|---|---|---|
| Backend (pytest) | full suite | **1263 passed, 1 skipped, 0 failed** (877 s) |
| Frontend (vitest) | `npx vitest run --config frontend/vite.config.ts` | **246 passed** (34 files). One run of 14 had one failure, which did not recur in 13 further runs (2 of them under parallel CPU load). The failing test's name was not captured; see *Intermittent tests*. |
| Desktop | `npm run test:desktop` | **54 passed** (3 files) |
| Typecheck | `npm run typecheck` | clean |
| API contract | `export_openapi.py` + `check:api-types` | `openapi.json` and the generated types up to date |
| Production build | `npm run build` | OK; CSP `connect-src 'self'` |
| End-to-end (real Electron + backend) | all specs | **22 passed** (17 spec files, 5.1 min); 0 skipped, 0 flaky |
| Native imports | `check-native-imports.py` | 19/19 |
| Portable package | `package:portable` (with the start-up check) | 13,754 files, 1,055 MB. The bundled backend started offline with a temporary data folder. |
| Portable smoke | `smoke:portable` | `WorkForge.exe` opened its window, the backend was ready, and a project was created and listed |
| Reproducible build | `npm run check:reproducible` | **identical**: 13,756 files compared across two builds, `BUILD-INFO.json` excluded. The first attempt, made while two source files were being edited, reported exactly those two files, which shows the check catches differences. |
| Licence inventory | `npm run licences` | 61 components, 0 unknown licences ([THIRD_PARTY_LICENCES.md](THIRD_PARTY_LICENCES.md)) |
| Real XLSM regression | `real_workbook_regression.py` on a temp copy | every step OK; the **original's SHA-256 is unchanged** (`1ec4c162…8911139`). 24 sheets, 136,957 formulas, 225 regions, 63 sheet edges; best schedule candidate 22 people × 250 days. Timings: structure took 920 s in the full run but 37 s when rerun alone straight after; no commit touched that engine, so the slow run is attributed to the machine (evidence file notes both) |
| Offline run | `run-offline-check.ps1` | **passed** on `0dd44a8` (16:57–17:12, Wi-Fi disconnected, DNS/TCP probes failed): backend 1263 passed / 1 skipped, frontend 246, desktop 54, e2e 22/22. **0 non-loopback TCP connections, 0 UDP endpoints**; 0 Code Integrity blocks ([evidence](evidence/OFFLINE_EVIDENCE_2026-12-04.md)) |
| Independent Windows machine | — | **not verified**: no second machine, CI runner, Sandbox or Hyper-V |

### Skipped tests

| Test | Reason |
|---|---|
| `backend/tests/test_grants_settings_api.py:94` (symlink case) | `symlinks not permitted on this machine`: creating a symlink needs a Windows privilege (Developer Mode or admin) that this account lacks. Granting it would change a security setting, so it was not done. |

No frontend, desktop or e2e test is skipped (no `.skip`, `todo` or `fixme` in the test sources).

### Intermittent tests

- **Frontend: one failure in 14 full vitest runs, test not identified.** The output was filtered and the test
  name was lost. 13 later runs passed, including two under parallel CPU load. It is reported here rather than
  hidden. If it appears again, record the name and fix the timing.
- `test_large_document_parses_quickly` has a 5 s wall-clock limit and can fail under heavy load. It passed in
  this campaign.

## The four formerly partial modules (requirements 1–4)

| Module | Evidence of completion | Key guarantees checked |
|---|---|---|
| Optimization Lab (`fbea748`) | MODULE_COMPLETION §1 | **Proven optimal is kept apart from heuristic and time-limited results.** Each solve reports `proven_optimal`, `heuristic` and `time_limited` flags and a quality label (`optimal`, `approximate`, `feasible`, `heuristic`, …). Tests: `test_time_limited_result_is_never_called_optimal`, `test_first_feasible_mode_is_heuristic`, `test_time_limited_fallback_is_never_called_optimal`, `test_first_feasible_under_highs_is_never_called_optimal_unless_proven`. An infeasible model is reported with its conflict, never as a zero plan (`test_cross_domain_scenarios`). |
| Graph Studio (`9eedbb3`) | §2 | Built from real files: X-Ray records, event logs and edge lists. The scenario test checks impact sets against an independent BFS and rework cycles against direct counting. The e2e spec runs the real backend, and no e2e spec mocks routes or the bridge. Computed dynamic references are listed as unresolved and the graph is marked incomplete. |
| Comparison Studio (`28ef0bd`) | §3 | Compares stored results, datasets, workbooks, schedules, reviews, findings, graphs and models from project data. Means and row counts were checked against direct calculation; a renamed column is reported as removed and added. The e2e spec compares two real files (date-range metric `+31`). |
| Review Protocol (`2de9de1`) | §4 | **Case integrity:** a pinned case version carries its content hash and each reference's fingerprint; a changed file refuses the export (`case_reference_changed`). **Evidence references:** result ids, optimization models and the case are recorded in the reference index and checked on import. **Anonymisation in every format:** `test_anonymized_values_never_leak_through_result_text` exports JSON, Markdown and ZIP (every member) and finds no original value. Reviewer proposals are verified by deterministic re-solves and saved only as new models, on explicit user action. |

## Requirements 5–9

- **5. Real XLSM.** The regression script copies the workbook to a temporary folder. Every engine reads the copy.
  The script checks the original's SHA-256 before and after the run. It records counts only: no cell values or
  names. Result: unchanged. Macros are never loaded or run.
- **6. No AI, API keys or cloud.**
  - No AI SDK or network client in the backend (`openai`, `anthropic`, `genai`, `langchain`, `requests`,
    `httpx`, `urllib.request`, `aiohttp`). Its only socket is its own listener on 127.0.0.1.
  - The renderer makes no outbound requests, and the production CSP is `connect-src 'self'`.
  - Claude collaboration is file-based. Exchanged files are treated as claims to verify and are never executed.
  - The word "anthropic" appears only as a reviewer-provider label in frontend test fixtures.
- **7. Complete runs after the latest change.** Every row in the campaign table is a complete suite run on
  `5fa8ac0` (the backend suite was rerun in full after the last code fix). The earlier full backend run on
  `7ff92c4` found 2 failures: stale expectations in `test_review_verification_api.py`.
  - The first expected `review_protocol` to be `partial`. The test now expects `available`, with a reason.
  - The second showed that `result_metric_check` was being suggested for every `risk` finding. That was too
    broad, so the catalogue was narrowed. The test was not changed for it.
- **8. Installer.** **Not built.** No installer toolchain is installed (`iscc`, `makensis`, WiX), and none was
  downloaded. Smart App Control blocks new unsigned tools here, and downloading one was not authorised.
  - The Inno Setup definition is written: [scripts/installer/WorkForge.iss](../scripts/installer/WorkForge.iss).
    It installs per user, uses a fixed AppId for upgrades and never touches the data folder.
  - The tested install path is the per-user PowerShell script.
  - No code signing is claimed: there is no certificate and no `signtool`.
- **9. Reproducible build.** Identical across two builds on this machine (above). Another machine has not been
  checked.

## Upgrade and data preservation

- Database migrations only append. Before an existing database is migrated, WorkForge keeps a consistent copy of
  it (`*.pre-migration-v<N>.bak`). The copy is never overwritten, and concurrent first opens are safe.
- An older WorkForge refuses a newer schema and does not change it.
- Details: [INSTALL_AND_UPGRADE.md](INSTALL_AND_UPGRADE.md).
- Your WorkForge (DB v17) migrates when it next starts with the new code, and keeps the copy.

## Phase-by-phase status

| Phase | Scope | Status |
|---|---|---|
| P0 | Foundation: Electron, React, FastAPI, secure IPC, backend lifecycle | ✅ verified |
| P1 | Projects, storage, migrations, jobs, registry, settings, backup and restore, pre-migration copies | ✅ verified |
| P2 | File Intelligence (tabular files and documents) | ✅ verified |
| P3 | Workbook X-Ray, structure, dynamic references from literals, names, regions | ✅ verified (computed dynamic references and macro dependencies unsupported, documented) |
| P4 | Data Intelligence / Data Studio | ✅ verified |
| P5 | Rule Engine / Rule Builder | ✅ verified |
| P6 | Review Protocol, Cross-Validation (11 methods), Review Center | ✅ verified (`available`) |
| P7 | Statistics Lab; Graph Studio | ✅ verified (Graph `available`) |
| P8 | Simulation Lab | ✅ verified |
| P9 | Optimization Lab (LP/MIP/CP, HiGHS fallback) | ✅ verified (`available`) |
| P10 | Scheduling Lab (import incl. absence registers, solve, validation, impact, export); Comparison Studio | ✅ verified (Comparison `available`) |
| P11 | Report Studio, Model Studio, risk register, analytical cases | ✅ verified |
| P12 | Packaging and release | 🔄 Portable build, smoke test, per-user install, licence inventory and reproducible-build check: ✅. Installer: written, not built. Offline rerun: ✅. Code signing: ⏳. Second-machine test: ⏳. |

## Every remaining limitation

**Optimization:**
- MIP duals are not shown.
- Alternative solutions need integer variables.
- The trade-off curve covers two objectives only.
- HiGHS cannot be interrupted mid-solve.
- Scheduling has no fallback if Windows blocks OR-Tools again.

**Graph:**
- Dynamic references with computed arguments are listed as unresolved, never guessed. Graphs that contain them
  (including the real workbook's) are `complete: false`.
- Graphs built from X-Ray records made before `excel_tables` existed keep unresolved structured references until
  X-Ray is run again.
- Time zones inside one event-log column are not reconciled beyond converting to UTC.

**Comparison:**
- Schedule cost cannot be compared (unsupported: there is no cost data).
- Row alignment is skipped above 20,000 rows per sheet, and repeated identical rows are reported as ambiguous.
- Findings diff and row alignment have engine, API and component tests, but no e2e step.
- Graphs are compared by node id, so a renamed node shows as removed and added.

**Review Protocol:**
- Pseudonymisation is exact-text replacement. Variant spellings and values shorter than 2 characters are not
  replaced.
- Optimization models are refused in anonymized and findings_only packages.
- `result_metric_check` compares stored values; it does not re-run the analysis.
- A proposal is saved as a new model; models have no version history.

**Workbooks:**
- Macro dependencies are not analysed: VBA is never parsed or run.
- Pivot tables, external links and OLE objects are counted, but their contents are not analysed.
- Formula values are never recalculated. A formula without a cached value is "unknown", never 0.
- **One real workbook passing is not general compatibility.**

**Report Studio:**
- A cancelled Save dialog is still recorded as a download.
- DOCX output was checked for structure only, not opened in Word.
- The PDF supports WinAnsi characters only.

**Model Studio:**
- It has no workbook-structure step.
- Models are copied into a workflow, not referenced.
- Deleting a workflow keeps its results-index entries.

**Scheduling:** runs do not record an engine version.

**Security residual:** `defusedxml` is not installed. The stdlib's expat limits entity expansion, external
entities are never fetched, and the document importers refuse DTDs.

**Verification scope:**
- One development machine.
- Offline operation was checked by disconnecting Wi-Fi and sampling connections; no firewall enforced it.
- No accessibility or user test.
- Excel export fidelity was checked by re-reading the file, not by opening it in Excel.
- The licence inventory lists declared licences. Libraries vendored inside wheels, CPython and Electron are named
  but not itemised.

## Remaining release prerequisites

1. **Code signing of every binary** (335 of 387 are unsigned, including `WorkForge.exe`). This needs the
   publisher's identity: Microsoft Artifact Signing, or an OV certificate on a hardware token. Then
   `signtool verify /pa /all` must pass on every PE file, and `SHA256SUMS.txt` must be regenerated.
2. **Build and sign the installer** from `scripts/installer/WorkForge.iss`. This needs Inno Setup on the release
   machine and the same signing identity. Then test install, upgrade over an older version, and uninstall.
3. **Test on a second, clean Windows 11 machine** with Smart App Control on, online and offline, using the
   signed build (steps in [RELEASE_PREREQUISITES.md](RELEASE_PREREQUISITES.md) §3).
4. **Publishing:** add a git remote and push when you decide to. Nothing has been pushed.

## Repository state

- Local `main` is fast-forwarded to the branch head. The working tree is clean.
- `.claude/` (local agent worktrees) is excluded through `.git/info/exclude` and is not committed.
- Evidence committed without personal data:
  - `docs/evidence/real_workbook_regression_2026-12-04.json` (morning run);
  - `docs/evidence/real_workbook_regression_2026-12-04_final.json` (final run).
  - Each holds counts, timings and hashes only.
