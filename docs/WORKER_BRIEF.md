# Brief for module workers (parallel development)

You are building one WorkForge module in your own git worktree, in parallel with other workers. Read `docs/MODULE_GUIDE.md`, `ARCHITECTURE.md` and `docs/decisions.md` first. Then study one existing module end to end, for example Data Intelligence: `backend/app/engines/data_intelligence/`, `app/models/data_quality.py`, `app/storage/quality_store.py`, `app/api/data_quality.py`, `frontend/src/pages/data-studio/`, and its tests.

## 1. Environment (do this first and report the result)

Your worktree has no virtual environment and no `node_modules`. Create junctions to the main checkout's (no admin rights needed):

```
cmd /c mklink /J node_modules C:\Users\Brukare\Desktop\Workforge\node_modules
cmd /c mklink /J backend\.venv C:\Users\Brukare\Desktop\Workforge\backend\.venv
```

Then:
- run `backend\.venv\Scripts\python.exe -c "import app; print(app.__file__)"` from your worktree's `backend` folder, and confirm the path is inside **your worktree**;
- run `git log --oneline -1`. It must be `09025f3` (shared results index) or later. If it is older, run `git merge 09025f3`.

**Before you finish**, remove both junctions with `cmd /c rmdir node_modules` and `cmd /c rmdir backend\.venv`. `rmdir` on a junction removes only the link. Never delete anything inside them with a recursive delete: they point at the main checkout's real folders.

## 2. Hard rules

- **No AI, no network.** No AI/LLM/API keys, and no network calls in code, tests or tooling.
- **No new dependencies.** Do not `pip install` or `npm install` anything. If you truly need a dependency, stop and report.
- **Never touch the user's real workbook** or its copies, for example the `.xlsm` files in `Downloads`, on the Desktop or in temp folders. Use synthetic data only.
- **No placeholders.** No placeholder or mocked results, dummy charts or disconnected buttons. Unknown is `None`, never 0. Seeded, reproducible results. Honest statuses. No invented probabilities.
- **Never execute imported content** (macros, formulas, scripts). Never modify source files.
- **No pushing.** Commit on your worktree branch; never push.

## 3. Shared files: what you may change

- **Yours:**
  - your engine package, models, store, API router;
  - your page folder, `frontend/src/api/<module>Types.ts` and `<module>Api.ts`;
  - your tests and `e2e/<module>.e2e.ts`;
  - small sample files in `sample_data/` (synthetic).
- **One-line or few-line appends only:**
  - `backend/app/core/services.py`;
  - `backend/app/app_factory.py`;
  - `backend/app/engines/registry.py` (your engine's entry: status and real capabilities);
  - `frontend/src/app/sections.ts` (your section's `implemented`, `summary` and `planned` text);
  - `frontend/src/app/Workspace.tsx`.
- **Migrations:** append at most one step to `PROJECT_MIGRATIONS`, as the next version, with a comment. Never refer to its version number anywhere else: the lead renumbers it at merge. Prefer the shared results index (`services.results`) for analysis results, and add a table only for things like saved, editable definitions.
- **`shared/contracts/openapi.json`:** regenerate it (`backend\.venv\Scripts\python.exe scripts\export_openapi.py`, run from the worktree root) so the drift test passes, but expect the lead to regenerate it at merge.
- **Tests that expect your section to be a Planned page** (`frontend/src/app/App.test.tsx`, `sections.test.tsx`): change them to use another section that is still planned, `model-studio` or `report-studio`. Never delete them.
- **Do not edit any other shared file:** `endpoints.ts`, `types.ts`, `review_loop.py`, `package_builder.py`, the Electron files, other modules. If you need a change there, report it.

## 4. Quality bar: a module is done when

1. the backend functionality exists;
2. contracts are defined and validated;
3. the frontend is fully integrated;
4. data is persisted where needed;
5. errors are handled;
6. results are traceable (results index with provenance) and reproducible;
7. it has automated tests (engine, API, frontend component, and one Electron e2e test);
8. it works with the rest of WorkForge (read inputs from existing modules where the brief says so);
9. it works offline with no AI.

## 5. Testing

- Run only your own tests while developing. The laptop is shared with other workers, and timing-sensitive tests flake under load.
- At the end, run once:
  - your backend tests plus `tests/test_contract_drift.py`, `tests/test_storage.py` and `tests/test_results_api.py`;
  - `npm run typecheck`;
  - `npm run test:frontend`;
  - your e2e test, with `npx playwright test -c e2e/playwright.config.ts <yourfile>` after `npm run build`.

## 6. Finish

1. Commit everything in your worktree branch with a descriptive message, ending with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
2. Remove the junctions.
3. Reply with a **short** report (at most about 40 lines):
   - branch name and commit hash;
   - the environment check result;
   - files added and shared files touched;
   - your migration (if any, with its table);
   - tests run with exact counts;
   - capabilities implemented;
   - capabilities **not** done or limited, and why;
   - anything the lead must do at merge.
