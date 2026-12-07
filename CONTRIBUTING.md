# Contributing

WorkForge is a personal project published for reading and review. No open-source licence is granted (see
[LICENSE](LICENSE)), so please **open an issue before preparing a change**; code contributions can only be accepted
with the author's agreement.

## Ground rules

- **Local-first.** No feature may require an AI service, an API key, an account, a cloud service or an internet
  connection. No telemetry.
- **Deterministic and honest.** Results must be reproducible (fixed seeds, recorded settings) and labelled
  honestly: unknown values stay unknown (never 0), time-limited solves are never called optimal, and unsupported
  cases are refused or reported, never approximated silently.
- **Never touch source files.** Engines read user files; exports go to new files. Macros are never executed.
- **No real personal data** in the repository: tests and samples use synthetic data generated in code
  (`sample_data/generate_samples.py`, test fixtures). Never commit real workbooks, databases or logs.

## Development setup

See [README.md](README.md#development). Run before proposing a change:

```powershell
cd backend; .venv/Scripts/python.exe -m pytest; cd ..
npm run typecheck
npm run test:frontend
npm run test:desktop
npm run check:api-types        # after API changes: scripts/export_openapi.py, then npm run gen:api-types
npm run test:e2e
```

Every fixed defect gets a regression test. Do not delete, skip or weaken tests to make a suite pass.

## Conventions

- Backend: Python 3.12, FastAPI, Pydantic models with `extra="forbid"`; database changes are new, append-only
  migration steps (never edit a released step).
- Frontend: React + TypeScript (strict), generated API types (`shared/contracts/openapi.json`).
- A module's registry status may be `available` only when every listed capability is implemented and tested
  ([docs/MODULE_GUIDE.md](docs/MODULE_GUIDE.md)).
- Commit messages describe the actual technical change.
