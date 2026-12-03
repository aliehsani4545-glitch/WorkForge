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

## Final campaign (2026-12-03, HEAD `7dbce7e`)

| Suite | Result |
|---|---|
| Backend | 1090 passed, 1 skipped, **63 failed**: every failure is an OR-Tools solve, refused with `solver_unavailable` because Smart App Control blocks OR-Tools' DLLs on this machine (WinError 4551) |
| Frontend (vitest) | 236 passed (33 files) |
| Desktop | 54 passed |
| Typecheck, `check:api-types` | clean, 298 contract checks |
| Production build | OK; production CSP is `connect-src 'self'` |
| e2e (18 specs) | 15 passed, **3 failed** (offline workflow, Scheduling Lab, Optimization Lab): all three stop at a solve refused with `solver_unavailable`; the UI shows the reason |
| Portable build + smoke | OK (13,720 files, 1,046 MB) |
| Real workbook (temp copy) | inspection, X-Ray (24 sheets), structure (9 risks, 63 sheet edges, 0 dynamic refs); original and copy unchanged (SHA-256 verified) |
| Real offline run of the final build (2026-12-03 16:29, networking off: DNS and TCP probes failed) | backend 1090 passed / 1 skipped / 63 failed (the same OR-Tools solves), frontend 236, desktop 54, e2e 15 passed / 3 failed (same refused solves); **0 non-loopback TCP connections, 0 UDP endpoints** |

Rules: a test is reported as passing only after it has been executed. Never
hide a failing test. Every fixed defect gets a regression test.

## Known timing-sensitive tests
- `backend/tests/engines/review_protocol/test_importer.py::test_large_document_parses_quickly`
  has a 5 s wall-clock bound and can fail under heavy machine load; it passes in isolation.
- Scheduling tests use short solver time limits; status assertions accept `optimal` or `feasible`,
  never assume optimality, and check hard rules through the independent validator.
