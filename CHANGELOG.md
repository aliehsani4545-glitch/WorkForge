# Changelog

## [Unreleased]

### Phase 0: Foundation
- Electron 45 main process: sandboxed renderer, session hardening, single-instance lock.
- Backend lifecycle manager: dynamic port via ready line, 256-bit session token passed
  by environment variable, three-layer shutdown.
- Validated IPC proxy (`window.workforge`), with main-only routes and sender-frame checks.
- FastAPI backend: health, info, engine registry and shutdown endpoints; bearer auth;
  Origin and Host checks; uniform error envelope.
- Fixed: CPython finalization abort (0xC0000005) on API-initiated shutdown (ADR-003).
- Dependency pins for Smart App Control compatibility (ADR-004).
- Tests: backend pytest (security, system, real-process lifecycle); Playwright-Electron e2e.
