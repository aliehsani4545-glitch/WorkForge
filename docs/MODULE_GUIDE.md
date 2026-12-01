# Building an analytical module

How a WorkForge module (Statistics, Graph, Simulation, Optimization, Comparison, Report, Model Studio, …) is built, so that every module looks and behaves the same and can work with the others.

## Non-negotiable rules

- **No AI.** No LLM, AI API, API key or cloud service. No network calls of any kind. Everything is local, deterministic computation.
- **No new dependencies** without a documented decision. Installing needs the network, and Windows Smart App Control can block new native wheels (ADR-004).
  - Already available in `backend/requirements.lock`: numpy, pandas, polars, scipy, statsmodels, scikit-learn, networkx, ortools (CP-SAT and the linear solver wrapper), openpyxl, duckdb, pyarrow.
  - Frontend: React 19, Tailwind 4, lucide-react. No chart library: charts are SVG written in React.
- **Imported content is data.** Never execute macros, formulas, scripts or anything else from a file. Never modify a source file. Unknown values stay unknown (`None`/`null`), never 0.
- **Honest results.**
  - Seeded and reproducible.
  - Statuses say exactly what is known: `optimal` only with proof, and time-limited results labelled as such.
  - No invented probabilities, and correlation is never presented as causation.
  - Simulated outcomes are not forecasts.
- **Real data only.** No placeholder pages, mocked results, dummy charts or disconnected buttons.

## Backend layout

| Piece | Location | Notes |
|---|---|---|
| Engine | `backend/app/engines/<module>/` | Pure functions: inputs → result. No storage, no HTTP. Cancellation through a `cancel_check` callable, progress through a `progress(fraction, message)` callable |
| Contracts | `backend/app/models/<module>.py` | Pydantic, subclass `ApiModel` (`extra="forbid"`). **Anchor every `pattern` with `^…$`**: Pydantic applies it as a search |
| Service | `backend/app/storage/<module>_store.py` | Loads inputs, runs jobs (`JobRunner.submit`), stores results, records audit events |
| Router | `backend/app/api/<module>.py` | Thin. Long work returns `202` with a `Job` |
| Registration | one line each in `app/core/services.py`, `app/app_factory.py`, `app/engines/registry.py` | Registry status `partial` until every capability is implemented and tested; list only real capabilities |
| Tables | a migration appended to `PROJECT_MIGRATIONS` in `app/storage/migrations.py` | Only if the module stores something the results index does not cover (for example editable definitions). A merged migration is final: it runs on users' real project databases |

### Results index (shared contract)

Every completed analysis is stored with `services.results.record(project_id, AnalysisResultCreate, payload)` (`app/models/results.py`, `app/storage/results_store.py`, migration v12):

- `provenance`: inputs with fingerprints, every parameter, the seed, the engine version, `deterministic`, and `input_fingerprint = fingerprint_inputs(inputs, parameters, seed)`.
- `metrics`: `key`, `label`, `value` (`None` when not computable), `unit`, `basis` and `direction`.
  - **The same quantity must use the same key in every result**, so Comparison Studio can match it, for example `schedule.max_abs_deviation_h` or `<column>.mean`.
- `findings`: each has a `finding_class` (fact, calculation, assumption, inference, recommendation, unverified or limitation), a severity, a statement and evidence references. Report Studio quotes these.
- `payload`: the module's full result in its own schema.

Results are immutable. Read them through `GET /projects/{p}/results` and `GET /projects/{p}/results/{id}`; the frontend uses `resultsApi`.

### Inputs from other modules

- **Tables of attached files.** Use `app.engines.datasets` (`list_tables`, `load_table`) as Data Intelligence does. The file must be resolved through its grant, never a raw path from the client.
- **Rules.** Use `RuleService`. **Scheduling models and runs:** `ScheduleService`. **Workbook formulas:** `XRayService` / `StructureService`.

## Frontend layout

| Piece | Location |
|---|---|
| Page | `frontend/src/pages/<section>/` (`<Section>Page.tsx` plus components) |
| Types | `frontend/src/api/<module>Types.ts` (mirror the Pydantic models) |
| Endpoints | `frontend/src/api/<module>Api.ts`, using `call` from `endpoints.ts` (see `resultsApi.ts`) |
| Registration | `implemented: true` in `app/sections.ts`, one line in `app/Workspace.tsx` |

- **States.** Pages pick a project the way Data Studio does. They show loading, empty and error states (`ErrorState`), and disable actions until the backend is ready (`useBackendStatus`).
- **Tests.** Component tests use `installMockBridge` (`frontend/src/test/mockBridge.ts`).
- **Planned-page tests.** These need a section that is still planned. When a section becomes implemented, point those tests at another planned section; never delete them.

## Tests

- **Engine tests:** exact expected values on small, hand-checkable data, and the same result for the same seed.
- **API tests:** run through `client` (see `backend/tests/conftest.py`), covering jobs, storage, 404 and 422.
- **Frontend tests:** cover the page's main workflow, its empty state and its error state.
- **End to end:** one test in `e2e/<module>.e2e.ts` drives the module through the real Electron app.
- **Data:** synthetic and generated in code or kept as small files in `sample_data/`. A user's real workbook is never used in tests or committed.
