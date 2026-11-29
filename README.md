# Ultimate WorkForge

A local-first desktop laboratory for analysing Excel, CSV and structured data
with deterministic methods: profiling, workbook inspection, rules, statistics,
simulation, optimization and graph analysis.

WorkForge **never calls an external AI service** and works offline. External
reviewers (Claude, other LLMs, humans) take part through file-based review
packages using the **WorkForge Review Protocol (WRP)**. No API integration is
involved.

> Status: early development. See [ROADMAP.md](ROADMAP.md) for exactly what is
> implemented. Features not yet built are labelled "Planned" in the app.

## Requirements (development)
- Windows 10/11
- Node.js 22+ (tested on 24.11)
- Python 3.12 (`py -3.12`)

## Setup
```bash
npm install
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.lock
backend/.venv/Scripts/python.exe scripts/check-native-imports.py
```

## Run
```bash
npm start            # builds the renderer and main process, then launches Electron
```
The app stores data in `%APPDATA%/ultimate-workforge/data`. To use another
location, set `WORKFORGE_DATA_DIR`.

## Test
See [TESTING.md](TESTING.md).

## Documentation
- [ARCHITECTURE.md](ARCHITECTURE.md): processes, security model, storage
- [docs/decisions.md](docs/decisions.md): architecture decision record
- [ROADMAP.md](ROADMAP.md): phases and task board
- [docs/WORKFORGE_RECOVERY_REPORT.md](docs/WORKFORGE_RECOVERY_REPORT.md): verified project state and next priorities
- [CHANGELOG.md](CHANGELOG.md)
