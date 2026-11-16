# Testing

| Suite | Command | What it proves |
|---|---|---|
| Backend unit and integration | `cd backend && .venv/Scripts/python.exe -m pytest` | API behaviour, auth, error envelope, real process handshake and shutdown |
| Typecheck | `npm run typecheck` | Renderer and main/preload compile under `strict` |
| Frontend unit | `npm run test:frontend` | Components and IPC validation (vitest) |
| End-to-end | `npm run test:e2e` | Builds, launches real Electron, backend round trip, renderer isolation, no orphan backend after quit |
| Native imports | `backend/.venv/Scripts/python.exe scripts/check-native-imports.py` | Native wheels load under Smart App Control |

Rules: a test is reported as passing only after it has been executed. Never
hide a failing test. Every fixed defect gets a regression test.
