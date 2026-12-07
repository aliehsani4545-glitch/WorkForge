# WorkForge

A local-first Windows desktop application for analysing Excel workbooks, CSV files and other structured data with
**deterministic, explainable methods**: workbook inspection, data profiling, rules, statistics, simulation,
optimization, staff scheduling, graph analysis, comparison and reporting.

WorkForge runs entirely on your own computer. It does **not** call any AI service, needs no API key or account, has
no telemetry, and its core features work without an internet connection. External reviewers (for example Claude,
another language model, or a colleague) can take part only through **files you export and import yourself**, using
the WorkForge Review Protocol (WRP). WorkForge never executes anything contained in such a file.

> **Status (version 1.0.0, private development release).** All 16 sections are implemented, and every engine
> reports itself as `available`. Each requirement is listed with its test in
> [docs/MODULE_COMPLETION.md](docs/MODULE_COMPLETION.md).
> - **Tested on one Windows 11 machine only**, online and with networking switched off.
> - **Builds are not code-signed.** This is deliberate for a private build. Windows Smart App Control or SmartScreen
>   may warn about, or block, unsigned files.
> - **Not a production product.** Read the known limitations before relying on a result.

## What problems it solves

- **Understanding a complicated workbook** without running its macros. Workbook X-Ray maps sheets, formulas,
  names, dependencies and risks (for example inconsistent formulas, hard-coded values and hidden sheets), on a
  read-only basis.
- **Turning an Excel staff schedule into a solvable model.** A schedule grid and a separate absence register are
  imported only after you confirm every uncertain meaning. WorkForge then solves the schedule with fairness rules,
  checks the result independently, analyses what a change affects, and exports to a **new** workbook. The original
  is never overwritten.
- **Checking data and claims reproducibly.** Data Studio profiles the data, Rule Builder checks rules, and the
  Statistics, Simulation and Optimization labs record every input, setting and result, labelled honestly. For
  example, a solve that hit its time limit is never called optimal, and a value that cannot be computed is never
  shown as 0.
- **Working with an external reviewer safely.** You export a review package (optionally anonymised). The reviewer's
  response becomes a set of claims, which WorkForge checks with its own deterministic methods. Nothing from the
  response is applied without an explicit action from you.

## Sections

| Area | Sections |
|---|---|
| Data and files | Dashboard, Projects (risk register, analytical cases, backups and restore), File Explorer (CSV/TSV, XLSX/XLSM, Parquet, JSON, TXT/MD/XML/DOCX/PDF), Data Studio |
| Workbooks | Workbook X-Ray: formulas, dependency graph, defined names, INDIRECT/OFFSET from literal arguments, structured references, multiple regions per sheet, macro inventory (never run) |
| Analysis | Rule Builder, Statistics Lab, Graph Studio (workbook, process, entity and edge-list graphs) |
| Planning | Scheduling Lab (import, solve, validate, impact, export), Simulation Lab (seeded Monte Carlo), Optimization Lab (LP/MIP/CP with OR-Tools, HiGHS fallback) |
| Review and output | Comparison Studio, Review Center (multi-round, file-based reviews), Report Studio (PDF, DOCX, XLSX, HTML, Markdown, JSON, CSV), Model Studio (multi-engine workflows), Settings |

## Architecture

```
Electron main process  ──IPC (validated, allow-listed)──  Sandboxed React renderer (no Node, strict CSP)
      │ starts and supervises
      ▼
Python backend (FastAPI) on 127.0.0.1, random port, bearer token, Origin header rejected
      │
      ├── engines: file intelligence, X-Ray, data, rules, statistics, graph, simulation,
      │            optimization (OR-Tools / HiGHS), scheduling, comparison, reporting, review protocol
      └── storage: one SQLite database per project + a catalog, in the user's data folder
```

- **Renderer:** sandboxed, with context isolation. It can reach the backend only through the main process.
  Navigation, pop-ups, webviews and permission requests are denied.
- **Backend:** bound to `127.0.0.1` only. Every request needs a per-launch token.
- **Long-running work:** runs as cancellable jobs.
- **Details:** [ARCHITECTURE.md](ARCHITECTURE.md). Architecture decisions: [docs/decisions.md](docs/decisions.md).
  Module guide: [docs/MODULE_GUIDE.md](docs/MODULE_GUIDE.md).

## Data and privacy

- **Storage:** projects, results and settings are kept in `%APPDATA%\ultimate-workforge\data` (catalog, one folder
  and SQLite database per project, backups and logs). Set `WORKFORGE_DATA_DIR` to use another folder.
  - The data is **not encrypted** at rest. Protect it the way you protect your other documents (Windows account,
    BitLocker).
  - The local logs may contain file paths and project names. They never leave the machine.
- **Your source files:** WorkForge reads the files you attach in place. It records their path and SHA-256 and never
  writes to them. Exports always go to a new file you choose.
- **Macros:** never executed. Workbooks are opened without VBA.
- **No outbound connections:** no telemetry, analytics, crash reporting or auto-update.
  - The backend contains no network client.
  - The renderer can load only the app's own resources.
  - The only way anything leaves the app is a file you export yourself.
  - Measured: during the offline test runs, the connection monitor saw **0** connections to any address other
    than the machine itself ([docs/evidence](docs/evidence)).
- **Security review and remaining risks:**
  [docs/PUBLIC_RELEASE_SECURITY_AUDIT.md](docs/PUBLIC_RELEASE_SECURITY_AUDIT.md) and [SECURITY.md](SECURITY.md).

## Install (Windows 11, per user, no administrator rights)

1. Build the package (see *Development*), or use a package you built yourself:
   `out/WorkForge-<version>-win-x64-portable/`.
2. Double-click **`Install WorkForge.cmd`** in that folder.
   - It checks every file against `SHA256SUMS.txt`, then installs to `%LOCALAPPDATA%\Programs\WorkForge`.
   - It adds Start Menu and desktop shortcuts and an entry under **Settings > Apps**.
   - No Python, Node or terminal is needed afterwards.
3. **Uninstall:** Settings > Apps > WorkForge > Uninstall. Your data folder is kept.
4. **Upgrade:** install the new version over the old one.
   - Your projects stay where they are.
   - Before a database schema changes, WorkForge keeps a copy of the database.

Details: [docs/INSTALL_AND_UPGRADE.md](docs/INSTALL_AND_UPGRADE.md) (English) and [docs/sv/](docs/sv/) (Swedish user
guides).

## Development

Requirements: Windows 10/11, Node.js 22+ (tested on 24.11), Python 3.12.

```powershell
npm install
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.lock
backend/.venv/Scripts/python.exe scripts/check-native-imports.py
npm start                      # build and launch the desktop app
npm run package:portable       # out/WorkForge-<version>-win-x64-portable/ (unsigned)
```

## Tests

| Suite | Command |
|---|---|
| Backend (pytest) | `cd backend; .venv/Scripts/python.exe -m pytest` |
| Frontend (vitest) | `npm run test:frontend` |
| Desktop (vitest) | `npm run test:desktop` |
| Typecheck, API contract | `npm run typecheck`, `npm run check:api-types` |
| End-to-end (real Electron and backend) | `npm run test:e2e`. Against an installed build: set `WF_APP_EXE` to its `WorkForge.exe` |
| Installed-build check | `node scripts/verify-installed.mjs` |
| Portable smoke test, reproducible build | `npm run smoke:portable`, `npm run check:reproducible` |
| Offline run (networking switched off) | `scripts/offline/run-offline-check.ps1` |

Latest measured results and evidence: [TESTING.md](TESTING.md).

## Known limitations (summary)

- **Formulas:** never recalculated. A formula without a cached value is "unknown", never 0.
- **References and macros:** INDIRECT/OFFSET with computed arguments and macro dependencies are reported as
  unresolved, never guessed.
- **Compatibility:** tested with synthetic fixtures and one real workbook. That does not show compatibility with
  workbooks in general.
- **Packaging and testing:** builds are unsigned and tested on one machine only. There is no accessibility or user
  testing.
- **Full list:** [docs/WORKFORGE_FINAL_COMPLETION_REPORT.md](docs/WORKFORGE_FINAL_COMPLETION_REPORT.md).

## Licence

**No open-source licence is granted.** See [LICENSE](LICENSE).
- The source code is public so that it can be read and reviewed.
- A public repository without an open-source licence does not give anyone the right to copy, modify or
  redistribute the code.
- Third-party components keep their own licences:
  [docs/THIRD_PARTY_LICENCES.md](docs/THIRD_PARTY_LICENCES.md).

## More documentation

[CHANGELOG.md](CHANGELOG.md) · [ROADMAP.md](ROADMAP.md) · [CONTRIBUTING.md](CONTRIBUTING.md) ·
[SECURITY.md](SECURITY.md) · [docs/RELEASE_AUDIT.md](docs/RELEASE_AUDIT.md) ·
[docs/PRIVATE_RELEASE_HANDOFF.md](docs/PRIVATE_RELEASE_HANDOFF.md) ·
[docs/FINAL_RELEASE_REPORT.md](docs/FINAL_RELEASE_REPORT.md) (Swedish)
