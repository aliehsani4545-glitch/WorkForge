# Ultimate WorkForge — Architecture

WorkForge is a local-first Windows desktop application. It has three processes
and one strict rule: **no external AI service is ever called**. All analysis is
deterministic computation.

```
┌──────────────────────────┐  IPC (validated)  ┌─────────────────────────┐  HTTP 127.0.0.1:<dyn>  ┌──────────────────────────┐
│ Renderer (React, sandbox)│ ────────────────▶ │ Electron main (Node)    │ ─────────────────────▶ │ Python backend (FastAPI) │
│ no Node, no token,       │ window.workforge  │ owns token, dialogs,    │ Bearer token, no Origin│ engines, storage, jobs   │
│ no raw paths             │ ◀──────────────── │ backend lifecycle       │ ◀───────────────────── │                          │
└──────────────────────────┘   status events   └─────────────────────────┘   one JSON "ready" line └──────────────────────────┘
```

## Repository layout

| Path | Purpose | Owner |
|---|---|---|
| `desktop/electron/` | Main process: window, session hardening, backend manager, IPC proxy | lead |
| `desktop/preload/` | Sandboxed preload exposing `window.workforge` (bundled to CJS by esbuild) | lead |
| `frontend/` | React 19 + TypeScript + Vite + Tailwind 4 renderer | frontend |
| `backend/app/` | FastAPI app, core, storage, jobs, engines | backend |
| `shared/contracts/` | `bridge.ts` (IPC contract), `openapi.json` (generated API contract) | lead only |
| `shared/schemas/` | Versioned WRP JSON Schemas | lead only |
| `e2e/` | Playwright-Electron acceptance tests | QA |
| `scripts/` | Build and contract-generation scripts | lead |

## Process lifecycle and handshake

1. Main generates a 256-bit token (`crypto.randomBytes(32)`) and spawns
   `backend/.venv/Scripts/python.exe -m app --data-dir <userData>/data`. The token
   goes in the `WORKFORGE_TOKEN` environment variable. It is never passed in argv
   and never logged. The backend pops it from its environment on startup.
2. The backend binds `127.0.0.1:0` itself. The OS picks the port, so there is
   no race between choosing and binding. Once uvicorn is serving, the backend
   prints one stdout line: `{"event":"ready","port":N,"pid":P,"version":V}`.
3. Main verifies `GET /api/v1/system/health` and emits `BackendStatus` events.
4. Shutdown has three layers: `POST /system/shutdown` (authenticated), then
   closing stdin (a backend watchdog thread exits on EOF, which also covers a
   crash of main), then `taskkill /T /F` on the launcher and interpreter PIDs.
   After uvicorn has shut down cleanly, the backend leaves with `os._exit(0)`.
   This avoids a CPython finalization abort caused by the watchdog thread
   holding the stdin lock.
5. `resolveLaunchCommand()` (in `desktop/electron/backend.ts`) is the only place
   that knows how the backend is launched, whether from the dev venv or a future
   packaged executable.

## Security model

- **Renderer:** `contextIsolation`, `sandbox`, no `nodeIntegration`, and a strict
  CSP with no remote origins. Navigation, `window.open`, webviews and all
  permission requests are denied, and the session cancels every non-`file:`
  request.
- **IPC:** one generic API channel. The method is allowlisted and the path must
  match `^/api/v1/[A-Za-z0-9_\-./]*$`. `.`, `..` and `//` are rejected. The body
  is capped at 10 MB, and the sender frame must be the app's main frame. Some
  routes are main-only: `/system/shutdown`, and `POST /files/grants`.
- **Backend:** a constant-time bearer token check on every route, health
  included. Any `Origin` header is rejected, which blocks browser CSRF from
  local web pages. The Host header must be loopback, which guards against
  DNS rebinding.
- **File access:** the renderer never sends raw paths. A native dialog in main
  yields paths, main registers them with the backend (`POST /files/grants`),
  and the renderer receives opaque `grant_id`s only.
- **Untrusted inputs:** imported files and external reviews are data only.
  Macros are never executed, review content is never executed, and
  recommendations are never applied automatically.

## Backend structure

- `app/core/`: config (`Settings`), error envelope, auth middleware, logging.
- `app/models/`: Pydantic contracts. The OpenAPI document derived from them is
  the API source of truth and is exported to `shared/contracts/openapi.json`.
  `npm run gen:api-types` generates `frontend/src/api/schema.d.ts` from it, plus
  `contractCheck.generated.ts`, which makes `npm run typecheck` fail when a hand-written
  module type (listed in `contractCheck.files.txt`) drifts from the API. `npm run check:api-types`
  detects stale generated files.
- `app/storage/`: stdlib `sqlite3` with a `PRAGMA user_version` migration runner,
  WAL mode and foreign keys on. There is a global catalog DB, plus one
  self-contained folder per project holding its own SQLite, DuckDB and assets.
  Backing up a project means zipping its folder.
- `app/jobs/`: a job manager with cooperative cancellation tokens and progress.
  The interface does not assume in-process threads, so heavy solvers can later
  run in killable subprocesses.
- `app/engines/`: one package per engine. `registry.py` reports *real* status.
- Shared services (`app/core/services.py` builds one container):
  - **Results index** (`analysis_results`): every analytical module stores results with the same
    envelope: status, provenance (inputs with fingerprints, parameters, seed, engine version,
    determinism), metrics with unit and basis (`None` means not computable, never 0), and findings
    with a class (fact, calculation, assumption, inference, recommendation, unverified,
    limitation) and severity. Comparison, Report and Model Studio build on it.
  - **Risk register** (`GET /projects/{p}/risk-register`): aggregates the latest stored analysis of
    each input, keeps each source's own severity and basis, flags entries from an older file version
    as stale, reports coverage, and estimates no probabilities.
  - **Analytical cases** (`/projects/{p}/cases`): named sets of references pinned with
    server-computed fingerprints; append-only versions form the provenance chain; reading a case
    resolves each reference as present, changed or missing (`app/storage/fingerprints.py`).
- Project DB migrations are append-only and final once merged (they run on users' projects):
  v13 simulation models, v14 optimization models, v15 cases, v16 reports, v17 workflows.

## Optional native solver

OR-Tools (9.14.6206) is loaded once by `app/engines/ortools_loader.py`. If its DLLs cannot be loaded (for
example Smart App Control refuses them, WinError 4551), the backend still starts. Scheduling solves fail with
`503 solver_unavailable` and the load error. Optimization routes LP and MIP models to HiGHS from SciPy
(`backends.solve_highs`), says so in the result, and refuses all-different models with the reason.
`GET /system/info` lists both solvers, with their availability and reason. See docs/ORTOOLS_DIAGNOSTIC.md.

Error envelope (all non-2xx): `{"error": {"code", "message", "details"}}`.

## Known platform constraint: Smart App Control

The development machine has Windows Smart App Control enabled. It blocks
unsigned native binaries that have little reputation, which in practice means
very recent wheel builds. These were blocked: numpy 2.5.x `numpy.random`,
ortools 9.15, and hypothesis's native extension. On 2026-12-03 it also began refusing `abseil_dll.dll` of the
installed ortools 9.12, which it had allowed before. `ortools.dll`, `libprotobuf.dll` and `re2.dll`, which
depend on it, then failed to load. The files are unchanged since 2026-11-16. OR-Tools 9.14.6206 loads (also unsigned, so this rests on
Smart App Control's current verdict). Dependencies are therefore
pinned to established releases. See `docs/decisions.md` (ADR-004). Any
dependency upgrade must be followed by `scripts/check-native-imports.py`.

See `docs/decisions.md` for the decision record and rejected alternatives.
