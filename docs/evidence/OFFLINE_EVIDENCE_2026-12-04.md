# Offline test evidence, 2026-12-04 (final commit `0dd44a8`, code `5fa8ac0`)

The raw files stay **outside git** in `out/offline-2026-12-04/` (git-ignored), because they contain local paths and the
Windows user name. They are also packed into one archive:

| File | Size | SHA-256 |
|---|---|---|
| `out/evidence/offline-evidence-2026-12-04.zip` | 28621 bytes | `bb13e25c7c0436960989e36f32526255d91dbc414075f83480051e56a5cd72d5` |

Keep that zip somewhere durable before cleaning `out/`. The run was produced by
`scripts/offline/run-offline-check.ps1 -OutDir out/offline-2026-12-04 -WaitForOfflineMinutes 30`.

The run started at 16:56 local time, the network was detected as unavailable at 16:57, and the run finished at 17:12.

| Check | Result |
|---|---|
| Network before and after | Wi-Fi `Disconnected`. DNS `example.com` failed. TCP `1.1.1.1:443` and `8.8.8.8:53` failed. |
| Backend (pytest) | exit 0, 512 s: **1263 passed, 1 skipped** (`test_grants_settings_api.py:94`, symlink privilege) |
| Frontend (vitest) | exit 0: **246 passed** (34 files) |
| Desktop (vitest) | exit 0: **54 passed** (3 files) |
| e2e (Playwright, real Electron) | exit 0, 311 s: **22 passed** |
| Whole-workflow e2e (`offline_e2e_report.json`) | Results: <ul><li>backend health `ok` after 9.95 s</li><li>3 tables inspected and X-Ray stored</li><li>schedule solved `feasible`/`optimised` (240 assignments)</li><li>impact risks found</li><li>Excel export analysed again</li><li>review package of 4 findings</li><li>imported response verified (CONFIRMED / CONTRADICTED / NOT_VERIFIABLE)</li><li>reviewer scenario `feasible`</li></ul> |
| Connection monitor | 241 processes watched, 1,546 samples. 1,560 TCP entries: 990 to `127.0.0.1`, and 570 unconnected sockets (`0.0.0.0`, listening or bound). **0 non-loopback TCP connections, 0 UDP endpoints.** |
| Windows Code Integrity log | **0 block events** (3033/3077) in the hour covering the run. OR-Tools 9.14 and SciPy loaded with no network connection. |

| File (`out/offline-2026-12-04/`) | SHA-256 |
|---|---|
| `summary.json` | `dc5940ae525314c2d628b1f304cfdede0e12cb4df0b46394dae6ae895285e5d7` |
| `connections.jsonl` | `2a3c733fd7f9a1d64e6276eddffbed6ec5457c6f5e9b549dc542d5fd00c47ae7` |
| `backend_tests.log` | `5f6018f1338b4dbc7ed4a2f18a673e54b381b237e171f240674b6f83e800b92b` |
| `frontend_tests.log` | `5ab4655735a968584f8c54e8015108db08f46894e67c89c0f292f9520b810ed6` |
| `desktop_tests.log` | `619c9aca45cdb044368bedcce97bbedb47f34da3032201231541d00b420fc9a0` |
| `e2e_tests.log` | `ed44793a5ded082fdddd2b56ffa8ba7831fd8e5af7ddaeb7753a6a7eaa9c2e96` |
| `offline_e2e_report.json` | `af0574025e46dbdd97957159d0d3b20e47f60b74991f6fa249720d6fb0aa410e` |

Scope: one machine, networking off by disconnecting Wi-Fi, connections observed by sampling (not firewall-enforced).
