# WorkForge 2.0: final completion report

Date: 2026-12-03. Branch `milestone-excel-fairness`. **Nothing has been pushed**, no release was published,
and the original user workbook was never modified.

## Summary

All 16 sections are implemented and merged. Every suite was run. Everything that does not solve passes. The
exceptions are the OR-Tools solves (Scheduling, Optimization, and features that depend on them): on this
machine, Windows Smart App Control began refusing four of OR-Tools' DLLs on 2026-12-03 (WinError 4551; files
unchanged since 2026-11-16). The backend now starts anyway and refuses those solves with
`503 solver_unavailable` and the reason. The solver tests are reported below as failing, not hidden.

Not complete:
- **No installer and no code signing.** A portable unsigned build exists.
- **OR-Tools solves cannot run on this machine** until Smart App Control allows the DLLs again.

## What was delivered (commits)

| Area | Commit(s) | Notes |
|---|---|---|
| Shared results index | `09025f3` | One envelope for every analytical module: provenance, metrics with unit and basis, classed findings |
| Backup restore | `ee30ac4` | Never overwrites: restores as a copy, or under the original id when deleted |
| Generated API types | `e6df97f` | `gen:api-types`, `check:api-types`, 298 compile-time contract checks |
| Document importers | `9f1f099` | TXT, MD, XML, DOCX, PDF (best effort); DTDs refused; size caps |
| Portable build | `04c4d97` | Electron + bundled Python; smoke test (docs/PACKAGING.md) |
| Review comparison | `0980853` | Pairs findings of alternative analyses; verdicts only from verification |
| Graph Studio | `685f070`, `41381b9` | |
| Statistics Lab | `ec2a776` | |
| Workbook intelligence | `504fa2f`, `4918580` | INDIRECT/OFFSET/defined names resolved from literals only, kept apart from formula edges |
| Simulation Lab | `ad57c11` | Migration v13 |
| Optimization Lab | `a12ab94` | Migration v14 |
| Risk register (Part 11) | `cd74685`, `c3a418d` | Source severity and basis, evidence, coverage, stale flags; no probabilities |
| Case model (Part 15) | `c3a418d` | Pinned references, server fingerprints, append-only versions; migration v15 |
| Production CSP (Part 14) | `44651cf` | Dev-server origin removed from builds; packaging refuses otherwise |
| Report Studio | `8dec26b`, `71f39ab` | 7 formats from one resolved model; migration v16 |
| Comparison Studio | `94d0886` | Results, datasets, workbooks (cell level), schedules, reviews |
| e2e specs | `8a66cc0` | X-Ray, Data Studio, Rule Builder, Review Center, Projects, Settings/Dashboard |
| Model Studio | `4048489` | Multi-engine workflows, runs as jobs, 5 templates; migration v17 |
| Optional OR-Tools | `7dbce7e` | Backend starts without OR-Tools; solves refused with the reason |

Claude collaboration (Part 12): file-based, multi-round reviews (WRP). Imported findings are independently
verified. Two alternative reviews can be compared. Reviewer-proposed scenarios can be added to a model only by
an explicit user action. No AI API, key or model is used anywhere, and recommendations are never executed
automatically.

## Final test campaign (HEAD `7dbce7e`, 2026-12-03)

| Suite | Result |
|---|---|
| Backend (pytest) | 1090 passed, 1 skipped, 63 failed (all OR-Tools solves: 47 raise `SolverUnavailable`; the rest are solve jobs failing with `solver_unavailable`, a reviewer scenario honestly marked NOT_VERIFIABLE, and an empty linear-backend list) |
| Frontend (vitest) | 236 / 236 |
| Desktop | 54 / 54 |
| Typecheck, API types | clean; 298 contract checks; generated files up to date |
| Production build | OK; CSP `connect-src 'self'` |
| e2e, 18 specs | 15 passed; 3 failed at a refused solve (offline workflow, Scheduling Lab, Optimization Lab), with the reason shown in the UI |
| Portable package + smoke | OK; 13,720 files, 1,046 MB; bundled backend ready; project created through IPC |
| Native imports | 17/19; `ortools.sat` and `ortools.linear_solver` blocked (WinError 4551) |
| Real workbook, temp copy | inspection 9.8 s, X-Ray 24 sheets, structure analysis 43 s (9 risks, 63 sheet edges, 0 dynamic refs); SHA-256 of original (`1ec4c162…8911139`) and copy unchanged |
| Real offline run, final build | 2026-12-03 16:29, networking off (DNS and TCP probes failed). Same results as online: backend 1090/1/63, frontend 236, desktop 54, e2e 15/3. Monitor: **0 non-loopback TCP connections, 0 UDP endpoints** |
| Graph tests' 61-minute run earlier | not a defect: 24 tests take 17 s alone; the earlier time came from machine load |

Before this block appeared, the solver suites passed in their merge runs (Simulation, Optimization and
Scheduling workers, and `47efc4c`).

## Security and offline (Part 14)

- No code-execution sinks in the backend (no subprocess, eval/exec, pickle, COM automation). Macros and VBA
  are never executed. Imported reviews and documents are data.
- The backend binds 127.0.0.1 only, requires a bearer token, rejects any Origin and checks Host. The renderer
  is sandboxed with context isolation and denies navigation, popups, webviews and permission requests.
- Fixed: the production CSP still allowed `ws://localhost:5173` (`44651cf`).
- Residual: `defusedxml` is not installed. Workbook XML is parsed by the stdlib (expat 2.6.4 limits entity
  expansion; external entities are never fetched). Document importers refuse DTDs.
- Offline: verified with networking actually off on the final code (2026-12-03, harness
  `scripts/offline/run-offline-check.ps1`). Every suite ran, and no process made a non-loopback connection.
  The failures are the OR-Tools solves, the same as online.

## Known limitations reported by the module work

- Report Studio:
  - Downloading a report records it before the Save dialog opens, so a cancelled save is still recorded.
  - DOCX output was checked for structure only, not opened in Word.
  - The PDF supports WinAnsi characters only; any others are counted and reported.
- Comparison Studio:
  - Schedule comparisons have no monetary cost, because runs record none.
  - Moved rows and columns in workbooks are not detected.
  - Date columns are compared by counts only.
- Model Studio:
  - It has no workbook-structure step.
  - Simulation and optimization models are copied into the workflow, not referenced.
  - Deleting a workflow keeps its results-index entries.
- Graph Studio: X-Ray staleness is not checked, and table references are unresolved.
- Scheduling runs do not record an engine version.

## Open items for the user

1. Smart App Control and OR-Tools: wait for Windows to allow the DLLs again (retest with
   `scripts/check-native-imports.py`), or decide yourself whether to turn Smart App Control off. On some
   Windows versions it cannot be turned back on without reinstalling.
2. Installer and code signing: needs a certificate and an installer toolchain (docs/PACKAGING.md).
3. Review and merge `milestone-excel-fairness` into `main`, and push, when you decide to.

## Repository state

Working tree clean after the documentation commit, except the untracked `.claude/` folder (agent worktrees,
not part of the project). Worker worktrees under `.claude/worktrees/` remain on disk and were not deleted.
Nothing was pushed.
