# Offline verification (milestone P6)

WorkForge was run with outbound networking unavailable: the whole desktop application and every test suite. Nothing failed, and nothing tried to reach the network. This document records exactly what was tested, how, and what the test cannot show.

## Result

**Latest run:** 2026-12-03 on the final code (`3a69696`). Every suite passed (backend 1169, frontend 236,
desktop 54, e2e 18/18), with 0 non-loopback connections and no Code Integrity blocks. Evidence and hashes:
[evidence/OFFLINE_EVIDENCE_2026-12-03.md](evidence/OFFLINE_EVIDENCE_2026-12-03.md). The first run is recorded below.


| Run | 2026-12-01, 10:47–10:56 local time, development laptop (Windows 11 Home, AMD Ryzen 7 7730U, 16 logical processors) |
|---|---|
| Network state before and after | Wi-Fi **Disconnected**. The only other adapter is the WSL Hyper-V virtual switch (host-internal). DNS lookup of `example.com` failed. TCP connects to `1.1.1.1:443` and `8.8.8.8:53` failed. The routing table still listed the default route via the Wi-Fi gateway, because Windows keeps routes of a disconnected adapter. |
| Backend tests (pytest) | **856 passed, 1 skipped**, 335.5 s. The harness passed `-q` on top of the project's `addopts = "-q"`, which suppresses pytest's summary line. The count was taken from the progress characters (856 `.`, 1 `s`) and matches the 857 tests collected. The skip is `test_grants_settings_api` symlink case: Windows does not allow this user to create symlinks. |
| Frontend tests (Vitest) | **180 passed** (21 files), 17.5 s |
| Desktop tests (Vitest) | **50 passed** (2 files), 2.4 s |
| Electron end-to-end tests (Playwright) | **5 passed**, 85.8 s, including the production build of the frontend and desktop bundles |
| Connection monitor | 96 processes watched (20 Electron, 22 Python, 32 Node), 651 samples, 574 TCP entries: all `127.0.0.1` (372) or unconnected listening/bound sockets `0.0.0.0` (202). **0 non-loopback TCP connections, 0 UDP endpoints.** |

## What was tested

### The desktop application: `e2e/offline.e2e.ts`

One test drives a complete workflow through the real application. The path is the sandboxed renderer → validated IPC bridge → Electron main → the backend process → SQLite. Native file dialogs are stubbed to "select" files, as a user would. Measured offline:

| Requirement | Step | Offline result |
|---|---|---|
| Desktop starts | Electron launches and loads the app over its own protocol | window ready, backend status `ready` |
| Backend starts | Electron starts the Python backend on a dynamic localhost port | health `ok` 8.4 s after the test started (this includes generating the roster) |
| SQLite works | Create a project, attach files (grants through the native dialog), store every result below | all reads and writes succeed |
| Analyses run | Inspection and Workbook X-Ray of the synthetic ward roster (`sample_data/ward_roster.py`) | 3 tables, X-Ray stored |
| Scheduling works | Import the roster as a scheduling model (14 nurses, 28 days); solve it with CP-SAT (3 s, deterministic) | `feasible`, quality `optimised`, 240 assignments, 0 violations, 0 shortfalls, largest deviation 1.83 h |
| Analyses run | Change impact of a new hire, including the workbook's formulas | risks `RSK-IMP-FAIR`, `RSK-IMP-WB-FAMILY`, `RSK-IMP-WB-RANGE` |
| Export works | Excel export (new workbook), saved through the desktop save dialog | 22.9 kB `.xlsx` |
| Import works, analyses run | Attach the saved export; Data Intelligence quality analysis and a Rule Engine rule (Hours ≤ 8) on its Assignments table | 240 rows; rule violated on all 240 (8.5 h shifts), as expected |
| Export works | Review package (JSON) saved through the desktop | 4 WorkForge findings; no employee name in the file |
| Import works | Hand-written reviewer response imported through the open dialog | 1 reference warning (employee `e099` not in the model), as expected |
| Analyses run | Verify all three recommendations | C002 `CONFIRMED`, C004 `CONTRADICTED`, C005 `NOT_VERIFIABLE` |
| Scheduling works | Add C002 as a scenario and solve it | `feasible`, largest deviation 1.77 h |
| UI | Scheduling Lab shows the model; Review Center shows the findings | visible |
| No mandatory network calls | The renderer's requests after the first window had loaded were recorded. The startup load (`index.html`, bundle, styles) happens before the listener is attached; it is covered by `hardenSession`, the CSP and the process monitor | 2 requests, both to the app's own protocol; 0 elsewhere |
| Clean shutdown | Close the app | backend process gone; the source workbook's SHA-256 unchanged |

The whole test took 34.5 s offline.

### Everything else

The same run executed the complete existing suites, which cover all engines and APIs. Among them:
- `test_server_process.py` starts the real backend process.
- The other e2e tests cover launch and shutdown, renderer isolation, file attach and inspection, and the Scheduling Lab UI.
- `test_claude_exchange_e2e.py` covers the full review exchange with a socket guard.

## How

`scripts/offline/run-offline-check.ps1 -WaitForOfflineMinutes 45` was started. The user then turned off Wi-Fi.

1. **Waiting for offline.** The harness probed every 10 s and started only once all three probes failed: DNS, plus TCP to two public addresses. Without `-AllowOnline` it refuses to run while any probe succeeds.
2. **Monitoring.** `scripts/offline/monitor.ps1` watched every descendant of the harness and every process whose executable lies inside the repository, including their children. The venv's `python.exe` launcher starts the real interpreter from outside the repository, so that interpreter is caught as a child. Every 200 ms the monitor records each new TCP connection (`Get-NetTCPConnection`) and UDP endpoint (`Get-NetUDPEndpoint`) owned by a watched process.
3. **Suites.** It ran backend, frontend, desktop and e2e suites, each through a generated batch file, logging to files.
4. **Summary.** It wrote `summary.json` with the network state before and after, exit codes, durations and every non-loopback connection.

**Positive controls** (network on):
- A Python process opened a TCP connection to `1.1.1.1:443` under the monitor. It was recorded: Established, with the remote address.
- An online run of the desktop and e2e suites recorded 204 TCP entries from Electron, Node and Python, all loopback. The monitor therefore sees these processes' connections.

Reproduce:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\offline\run-offline-check.ps1 -WaitForOfflineMinutes 30
```

Then disconnect the network. `-Only backend_tests,e2e_tests` selects suites; `-AllowOnline` is for checking the harness itself.

## Static audit

- **Backend.**
  - Binds `127.0.0.1` only (`--host` accepts nothing else) and needs a bearer token.
  - No HTTP client is imported in `backend/app`. `socket` is used only to bind the listening socket.
  - The only URLs in the code are XML namespace identifiers.
  - Dependencies (`backend/requirements.lock`) include no AI or cloud SDK. `httpx` is used by tests only. `opentelemetry-api` has no exporter installed. DuckDB is installed but not imported, so it cannot auto-install extensions.
- **Desktop.**
  - Electron main talks only to `http://127.0.0.1:<port>`.
  - `hardenSession()` cancels every renderer request that is not the app protocol, devtools, `data:`, `blob:` or the dev server.
  - All permission requests are denied, and navigation is blocked.
  - New windows: only `https://` links, opened in the system browser on a user click. No such link is needed for any function.
- **Frontend.**
  - CSP `default-src 'self'`; `connect-src 'self' ws://localhost:5173`. The second entry is the Vite dev-server socket; it is present in every build, but nothing listens on it in production, and it is loopback.
  - No external fonts, scripts or URLs.
- **No AI.** WorkForge has no AI API, key or cloud dependency. Reviews with Claude are file exchanges the user performs outside WorkForge.

## Defect found by the offline run

The first offline attempt failed one backend test, `test_sample_files_analyse_and_serialise`. The tests that execute `sample_data/ward_roster.py` had left a `sample_data/__pycache__` directory, which the test then tried to read as a data file. This was unrelated to networking.
- **Fix.** The test now skips anything that is not a file, and the offline e2e runs Python with `-B`, so it writes no bytecode.
- **Harness defects.** The same attempt exposed two problems in the harness itself, both fixed before the recorded run:
  - Windows PowerShell 5.1 turned the build's stderr warnings into a terminating error.
  - The monitor followed only the harness's process tree.
- **Results.** That attempt's end-to-end results are not counted. The recorded run is the second attempt.

## Limitations

- **The polling monitor can miss short events.** A connection that opens and closes within one 200 ms sample can go unseen. With the network down, a connection attempt fails at once, so the monitor alone could miss it.
  - **The other evidence.** Every end-to-end test passed offline. The renderer request log (after the first window had loaded) shows nothing outside the app. The static audit found no network code. A required network call would have made a step fail.
- **DNS lookups are not attributed.** Windows resolves names in the DNS Client service, not in the asking process. A lookup by WorkForge would not appear in the monitor. No resolver use exists in the code.
- **The network was down, not filtered.** Wi-Fi was disconnected. No firewall rule was used, and no system setting was changed by WorkForge or the harness. The WSL virtual adapter stayed up, but it reaches only the host.
- **Not covered:** a packaged installer build (WorkForge has none yet; the app ran from the repository with the bundled Electron), other machines, and other operating systems.
- **Chromium internals.** Electron's own background services (for example component updates) were not seen making any connection in the monitored runs, online or offline. WorkForge does not configure them explicitly.
