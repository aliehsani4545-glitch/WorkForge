# WorkForge 2.0: final completion report

Date: 2026-12-03. Branch `milestone-excel-fairness`, also fast-forwarded into local `main`. **Nothing has been
pushed** (the repository has no remote), no release was published, and the original user workbook was never
modified.

## Summary

All 16 sections are implemented. On this machine **every automated suite passes, online and with networking off**: backend 1169 (1 skipped,
environment), frontend 236, desktop 54, e2e 18/18, typecheck and API contracts. The portable package builds
and starts.

The OR-Tools blocker is resolved for this machine:
- **Cause:** Smart App Control refused OR-Tools 9.12's unsigned `abseil_dll.dll`, which the other OR-Tools DLLs depend on (Code Integrity evidence in
  [ORTOOLS_DIAGNOSTIC.md](ORTOOLS_DIAGNOSTIC.md)). It was not Defender, another policy, a missing dependency
  or a WorkForge defect.
- **Fix:** OR-Tools 9.14.6206 loads.
- **Fallback:** if Windows refuses OR-Tools again, Optimization falls back to HiGHS from SciPy.

No Windows security setting was changed.

Release audit: [RELEASE_AUDIT.md](RELEASE_AUDIT.md). **Functionally complete, but not ready for public distribution.** These items are open:

| Open item | Status |
|---|---|
| Code signing | **Not done.** 335 of 387 binaries are unsigned, including `WorkForge.exe`. This needs the publisher's identity (Microsoft Artifact Signing or an OV certificate on a hardware token); see diagnostic section 4. |
| Durability of OR-Tools under Smart App Control | **Risk.** 9.14 is unsigned too and runs on Windows' current reputation verdict. Scheduling has no fallback. |
| Independent Windows environment | **Not verified.** No remote, CI runner, Windows Sandbox or Hyper-V is available. A Linux run was not used as a substitute. |
| MSI/MSIX installer | Not done. A per-user PowerShell install script exists and was tested. |

## What was delivered (commits)

| Area | Commit(s) | Notes |
|---|---|---|
| Shared results index | `09025f3` | One envelope for every analytical module: provenance, metrics with unit and basis, classed findings |
| Backup restore | `ee30ac4` | Never overwrites: restores as a copy, or under the original id when deleted |
| Generated API types | `e6df97f` | `gen:api-types`, `check:api-types`, now 299 compile-time contract checks |
| Document importers | `9f1f099` | TXT, MD, XML, DOCX, PDF (best effort); DTDs refused; size caps |
| Portable build | `04c4d97` | Electron + bundled Python; smoke test (docs/PACKAGING.md) |
| Review comparison | `0980853` | Pairs findings of alternative analyses; verdicts only from verification |
| Graph Studio | `685f070`, `41381b9` | |
| Statistics Lab | `ec2a776` | |
| Workbook intelligence | `504fa2f`, `4918580` | INDIRECT/OFFSET/defined names resolved from literals only |
| Simulation Lab | `ad57c11` | Migration v13 |
| Optimization Lab | `a12ab94` | Migration v14 |
| Risk register (Part 11) | `cd74685`, `c3a418d` | Source severity and basis, evidence, coverage, stale flags; no probabilities |
| Case model (Part 15) | `c3a418d` | Pinned references, server fingerprints, append-only versions; migration v15 |
| Production CSP (Part 14) | `44651cf` | Dev-server origin removed from builds; packaging refuses otherwise |
| Report Studio | `8dec26b`, `71f39ab` | 7 formats from one resolved model; migration v16 |
| Comparison Studio | `94d0886` | Results, datasets, workbooks (cell level), schedules, reviews |
| e2e specs | `8a66cc0` | X-Ray, Data Studio, Rule Builder, Review Center, Projects, Settings/Dashboard |
| Model Studio | `4048489` | Multi-engine workflows, runs as jobs, 5 templates; migration v17 |
| Optional OR-Tools | `7dbce7e` | Backend starts without OR-Tools; refusals carry the reason |
| OR-Tools 9.14.6206 + solver status | `3a305e8` | Loads under Smart App Control; `/system/info` and the Dashboard list each solver and the reason |
| Product audit (Part 13) | `5604e64` | All 16 sections screenshotted; header titles never truncate |
| Per-user installer | `6391dab` | Verifies SHA256SUMS; `%LOCALAPPDATA%\Programs`; Start Menu; exact uninstall; data kept |
| HiGHS fallback | `699d5d3` | LP/MIP when OR-Tools cannot load; same verification; cross-checked against OR-Tools |
| Diagnostic and docs | `4384616`, `d76d964`, `72801c7` | docs/ORTOOLS_DIAGNOSTIC.md; packaging corrections |
| Offline harness fix | `3a69696` | A relative `-OutDir` no longer breaks the run |
| Release audit | this commit | [RELEASE_AUDIT.md](RELEASE_AUDIT.md), [RELEASE_PREREQUISITES.md](RELEASE_PREREQUISITES.md), offline evidence manifest |

Claude collaboration (Part 12) is file-based, with multi-round reviews (WRP):
- Imported findings are verified independently.
- Two alternative reviews can be compared.
- A reviewer's scenario is added to a model only by an explicit user action.
- No AI API, key or model is used anywhere, and recommendations are never executed automatically.

## Final test campaign (2026-12-03: online on `d76d964`, offline on `3a69696`)

| Suite | Class | Result |
|---|---|---|
| Backend (pytest) | passed | 1169 passed, 0 failed, in 410 s |
| | skipped (environment) | 1: a symlink test that needs a privilege this machine lacks |
| Frontend (vitest) | passed | 236 / 236 |
| Desktop | passed | 54 / 54 |
| Typecheck, API types | passed | clean; 299 contract checks; generated files up to date |
| Production build | passed | CSP `connect-src 'self'` |
| e2e, 18 specs (real Electron) | passed | 18 / 18, including the offline workflow, Scheduling Lab and Optimization Lab |
| Native imports | passed | 19 / 19 |
| Portable package + smoke | passed | 13,746 files, 1,055 MB. The bundled backend is ready, and a project is created through IPC. The bundled OR-Tools 9.14 and HiGHS both solve. |
| HiGHS fallback vs OR-Tools | passed | Same optima on 4 examples and 4 larger models; timings in the diagnostic, section 5 |
| Code Integrity log | passed | No block since OR-Tools 9.14 was installed |
| Real workbook | passed | The original's SHA-256 is unchanged (`1ec4c162…8911139`). An earlier temp-copy run: inspection 9.8 s, X-Ray 24 sheets, structure 43 s (9 risks, 63 sheet edges). |
| Real offline run (`3a69696`, 18:18 local) | passed | networking off (Wi-Fi disconnected; DNS and TCP probes failed). Backend 1169 passed / 1 skipped, frontend 236, desktop 54, e2e 18/18. Monitor: **0 non-loopback TCP connections, 0 UDP endpoints**. Code Integrity: **no block events during the run**, so OR-Tools 9.14 loaded offline too. |
| Real offline run on `7dbce7e` | passed (network) / failed (solver) | Networking off at 16:29. **0 non-loopback TCP, 0 UDP.** Results matched online: backend 1090/1/63, e2e 15/3. The 66 failures were solves refused while OR-Tools was blocked. |
| Independent Windows environment | **not verified** | No environment available |

The 66 earlier failures are listed test by test, with exception, cause and resolution, in
[ORTOOLS_DIAGNOSTIC.md](ORTOOLS_DIAGNOSTIC.md), section 3. No test was deleted, skipped or weakened. Regression
tests were added in `test_ortools_optional.py` and `test_highs_fallback.py`.

## Security and offline (Part 14)

- **No code execution from input.** The backend has no code-execution sinks (no subprocess, eval/exec, pickle
  or COM automation). Macros and VBA are never executed, and imported reviews and documents are treated as
  data.
- **Local-only backend.** It binds 127.0.0.1 only, requires a bearer token, rejects any Origin and checks Host.
- **Locked-down renderer.** It is sandboxed with context isolation. It denies navigation, popups, webviews and
  permission requests.
- **Fixed:** the production CSP allowed `ws://localhost:5173` (`44651cf`).
- **Residual:** `defusedxml` is not installed. The stdlib's expat 2.6.4 limits entity expansion, external
  entities are never fetched, and the document importers refuse DTDs.
- **Windows security** was never weakened. Smart App Control stayed on, and no policy or registry key was
  edited.

## Known limitations reported by the module work

- Report Studio:
  - A download is recorded before the Save dialog opens, so a cancelled save is still recorded.
  - DOCX output was checked for structure, not opened in Word.
  - The PDF supports WinAnsi characters only.
- Comparison Studio:
  - Schedule comparisons show no monetary cost.
  - Moved rows and columns are not detected.
  - Date columns are compared by counts only.
- Model Studio:
  - It has no workbook-structure step.
  - Models are copied into the workflow, not referenced.
  - Deleting a workflow keeps its results-index entries.
- Graph Studio: X-Ray staleness is not checked, and table references are unresolved.
- Scheduling runs do not record an engine version. Optimization now records the solver version.
- HiGHS fallback:
  - No all-different constraints.
  - No first-feasible stop.
  - It cannot be interrupted mid-solve.

## Open items for the user

1. **Code signing and an MSI, if WorkForge is to be distributed:** choose a publisher identity (diagnostic
   section 4).
2. **Independent Windows check:** run `scripts/check-native-imports.py` and the solver tests on a clean
   Windows 11 machine with Smart App Control on.
3. **Push:** add a remote and push `main` when you decide to.
4. Project databases migrate to v17 (cases, reports, workflows) the next time your WorkForge starts. The
   migrations are append-only.

## Repository state

The working tree is clean. `.claude/` (local agent worktrees) is excluded locally via `.git/info/exclude`, not committed.
- Merged worker worktrees were removed after checking for uncommitted changes and junctions. Their branches
  are kept.
- One locked worktree (`agent-a2de9fa…`) was left in place.
