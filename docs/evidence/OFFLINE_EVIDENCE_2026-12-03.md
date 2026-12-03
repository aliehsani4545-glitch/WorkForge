# Offline test evidence, 2026-12-03

**Where the raw files are.** They stay **outside git** in `out/` (git-ignored), because they contain local
paths and the Windows user name. They are also packed into one archive:

| File | Size | SHA-256 |
|---|---|---|
| `out/evidence/offline-evidence-2026-12-03.zip` (both runs below) | 75,580 bytes | `5FEF2317A95B44F7CACC8EF94805C7F22CDC2A9FCE522226BF98AE3CC37CD9D7` |

Keep that zip somewhere durable before cleaning `out/`. Each run was produced by
`scripts/offline/run-offline-check.ps1`, which records the network state and starts a connection monitor on
every process the suites start. It then runs all suites and writes `summary.json`.

## Run 2: final code (`3a69696`), the run that counts

The run started at 18:09 local time. The network was detected as unavailable at 18:18, and the run finished at
18:30.

| Check | Result |
|---|---|
| Network before and after | Wi-Fi `Disconnected`. DNS `example.com` failed. TCP `1.1.1.1:443` and `8.8.8.8:53` failed. |
| Backend (pytest) | exit 0, 440 s: **1169 passed, 1 skipped** (symlink privilege) |
| Frontend (vitest) | exit 0: **236 passed** (33 files) |
| Desktop (vitest) | exit 0: **54 passed** (3 files) |
| e2e (Playwright, real Electron) | exit 0, 263 s: **18 passed** |
| Whole-workflow e2e (`offline_e2e_report.json`) | Results: <ul><li>backend health `ok` after 10.1 s</li><li>3 tables inspected and X-Ray stored</li><li>schedule solved `feasible`/`optimised`, 240 assignments, max deviation 1.83 h</li><li>impact risks `RSK-IMP-FAIR`, `RSK-IMP-WB-FAMILY`, `RSK-IMP-WB-RANGE`</li><li>Excel export 22,875 bytes, analysed again</li><li>review package of 4 findings</li><li>imported response verified (CONFIRMED / CONTRADICTED / NOT_VERIFIABLE)</li><li>scenario `feasible`</li><li>2 renderer requests, **0 outside the app**</li></ul> |
| Connection monitor | 343 processes watched. 2,473 TCP entries: 1,585 to `127.0.0.1`, and 888 unconnected sockets (listening or bound, `0.0.0.0`). **0 non-loopback TCP connections, 0 UDP endpoints.** |
| Windows Code Integrity log | **0 events** (3033/3076/3077/3089) from the harness start to the end. OR-Tools 9.14 and SciPy loaded with no network connection. |

| File (`out/offline-final-2/`) | Bytes | SHA-256 |
|---|---|---|
| `summary.json` | 6,793 | `CAD1663F7ED42D7A1A7AB38EE4EB8F90FFDCB03A53DAD2A71AA793EC79A86A01` |
| `connections.jsonl` | 497,508 | `C2C4EC234B60D185CF68E01C5EF8713824E3468F9310AB47F6FBF929A0A95F3B` |
| `offline_e2e_report.json` | 1,209 | `7FCB2047637D1503B11BB98A41C92AA8DC14DFBF47330367D2F6BDF4B6B10C06` |
| `backend_tests.log` | 5,194 | `4A080CD7FF6B97B2B1E47697B453610136CB5AFEA3189F398FF770CBD290B20B` |
| `frontend_tests.log` | 615 | `C1C5E15A872E3E97AF76877B5FE72FEB8EC143F1E01B6489BFC967202AC1FA98` |
| `desktop_tests.log` | 303 | `57D0962D9E9A0F583386A539CA818245F8EA4FBF9B229B1A1B7060074013893D` |
| `e2e_tests.log` | 3,570 | `B8D4B68DD733D20F9795174E5CF36747510B235B42086A2D1B1B508DD3F44677` |

## Run 1: `7dbce7e`, OR-Tools 9.12 blocked by Smart App Control

The run started at 16:29 local time with networking off.
- Backend exit 1: 1090 passed, 1 skipped, 63 failed.
- Frontend exit 0: 236 passed.
- Desktop exit 0: 54 passed.
- e2e exit 1: 15 passed, 3 failed.

Every failure was a solve refused because OR-Tools could not load (docs/ORTOOLS_DIAGNOSTIC.md, section 3). The
monitor watched 205 processes and saw **0 non-loopback TCP connections and 0 UDP endpoints**.

| File (`out/offline-final/`) | Bytes | SHA-256 |
|---|---|---|
| `summary.json` | 6,618 | `AB4CCC8C257F7F0600624A728EE7C4338E275CC38B63F02808D68D06A7339943` |
| `connections.jsonl` | 267,945 | `33C166986ECB1EC12BE235FCD3DEBB2BBBA594DBD1CEE7E4A07936C5F007DE3F` |
| `backend_tests.log` | 114,376 | `9F70B308B5F4A5AC345A56B85A7213DC3B20E38BAF72CFAA8ED1E5694779D940` |
| `e2e_tests.log` | 7,238 | `2BECE3360BC862F32C8CBD8A1B55231744A6B96E3260EF886031AC024F9A3D99` |

## What these runs cannot show

- **One machine only.** Both runs were on the development laptop.
- **Loopback traffic is assumed to stay local.** The monitor samples the TCP and UDP tables of the processes
  it watches. It cannot see traffic from a process outside that tree, or a connection that opens and closes
  between two samples. The suites never reached the network anyway, because the network was unavailable.
- **This is not a firewall-enforced test.** It shows that WorkForge works with no network and made no outside
  connections in these runs.
