# Ultimate WorkForge

A local-first desktop laboratory for analysing Excel, CSV and structured data
with deterministic methods: profiling, workbook inspection, rules, statistics,
simulation, optimization and graph analysis.

WorkForge **never calls an external AI service** and works offline. External
reviewers (Claude, other LLMs, humans) take part through file-based review
packages using the **WorkForge Review Protocol (WRP)**. No API integration is
involved.

> Status: all 16 sections are implemented, and every engine reports itself as
> "available" (evidence per requirement in docs/MODULE_COMPLETION.md). See [ROADMAP.md](ROADMAP.md) for what is
> done and what is not, and [docs/WORKFORGE_FINAL_COMPLETION_REPORT.md](docs/WORKFORGE_FINAL_COMPLETION_REPORT.md)
> for the measured state. Builds are unsigned (see docs/ORTOOLS_DIAGNOSTIC.md); a per-user install script is included; the Inno Setup installer definition is written but not built.

## Sections
Dashboard, Projects (risk register, analytical cases, backups and restore), File Explorer (tabular files
and TXT/MD/XML/DOCX/PDF documents), Data Studio, Workbook X-Ray (incl. deep structure and
INDIRECT/OFFSET resolution from literals), Rule Builder, Statistics Lab, Simulation Lab, Optimization Lab,
Graph Studio, Scheduling Lab, Comparison Studio, Report Studio (PDF, DOCX, XLSX, HTML, Markdown, JSON, CSV),
Model Studio (multi-engine workflows), Review Center (file-based reviews by Claude or humans, multi-round,
comparison of alternative reviews) and Settings.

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

## Portable build
```bash
npm run package:portable   # out/WorkForge-<version>-win-x64-portable/ (unsigned)
npm run smoke:portable
```
See [docs/PACKAGING.md](docs/PACKAGING.md).

## Test
See [TESTING.md](TESTING.md).

## Documentation
- [ARCHITECTURE.md](ARCHITECTURE.md): processes, security model, storage
- [docs/decisions.md](docs/decisions.md): architecture decision record
- [ROADMAP.md](ROADMAP.md): phases and task board
- [docs/WORKFORGE_RECOVERY_REPORT.md](docs/WORKFORGE_RECOVERY_REPORT.md): verified project state and next priorities
- [CHANGELOG.md](CHANGELOG.md)
- [docs/WORKFORGE_FINAL_COMPLETION_REPORT.md](docs/WORKFORGE_FINAL_COMPLETION_REPORT.md): final state, evidence and open items
