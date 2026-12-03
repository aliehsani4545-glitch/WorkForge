# OR-Tools, Windows Smart App Control and the 66 failures: diagnostic report

Date: 2026-12-03. Machine: Windows 11 Home 10.0.26300, Smart App Control in enforcement mode. All times are UTC.
No security setting, policy or registry key was changed while investigating this. Smart App Control stayed on
throughout.

## 1. Verdict

| Candidate cause | Finding |
|---|---|
| **Smart App Control** | **Cause.** Code Integrity blocked OR-Tools 9.12's `abseil_dll.dll` under the Smart App Control policy; the OR-Tools DLLs that depend on it then failed to load (evidence below). |
| Windows Defender (antivirus) | Not involved. The Defender Operational log has no detection events (1006/1015/1116/1117) in the period, and nothing was quarantined. |
| Another application-control policy (WDAC/AppLocker) | Not involved. Every block names the Smart App Control policy, `VerifiedAndReputableDesktop`. |
| Missing runtime dependencies | No. Before the block the same files loaded and passed every solver test, unchanged since 2026-11-16. The error is `WinError 4551` ("an application control policy has blocked this file"), not `WinError 126` (module not found). |
| DLL loading errors of another kind | No. Only DLLs that Code Integrity refused failed to load. `highs.dll`, `libutf8_validity.dll` and `zlib1.dll` from the same package loaded. |
| A WorkForge defect | No for the block itself. One real defect was exposed: the backend could not start at all when OR-Tools failed to import. Fixed in `7dbce7e`: OR-Tools is now optional and solves are refused with the reason (HTTP 503 `solver_unavailable`). |

## 2. Evidence

### Code Integrity log (Microsoft-Windows-CodeIntegrity/Operational)

- Events 3077 (blocked) and 3033 (did not meet the signing level): 73 of each on 2026-12-03.
  - 70 of each, ending at 15:42:23, are for `backend\.venv\Lib\site-packages\ortools\.libs\abseil_dll.dll`,
    loaded by `backend\.venv\Scripts\python.exe`.
  - The other 3 of each (14:57) are unrelated: a Claude extension's own `python.exe`.
  - No event names any other OR-Tools file.
- Event fields: `Requested Signing Level = 2`, `Validated Signing Level = 1` (unsigned), `Status = 0xc0e90002`.
- Policy: `PolicyName = VerifiedAndReputableDesktop`, `PolicyID = 27555.1000.240208`,
  `PolicyGUID = {0283ac0f-fff1-49ae-ada1-8a933130cad6}` (the Smart App Control policy).
- **Code Integrity refused `abseil_dll.dll`.** Loading each DLL directly from Python showed what the table
  below lists. The other three that failed with WinError 4551 depend on `abseil_dll.dll`, and the log names
  only abseil. So they may have failed because of that dependency rather than through blocks of their own.
  This can no longer be separated, because 9.12 is uninstalled.

| OR-Tools 9.12 DLL | SHA-256 | Authenticode | Loads? |
|---|---|---|---|
| `abseil_dll.dll` | `9007BDA4D3E46617ED0055B9600167D2B3237BE3A732EBBE29EAB19A7D35F906` | NotSigned | **blocked by Code Integrity** (WinError 4551) |
| `libprotobuf.dll` | `BDE9961B4FF51B6746619D6BFA74DB15E72548AD6866A33B3B51CF6635D259BE` | NotSigned | failed, WinError 4551 (depends on abseil) |
| `ortools.dll` | `4817DEFFB240A393A9F593A3EFDACE92681FE079CB8A228CBE92479E7E11E57E` | NotSigned | failed, WinError 4551 (depends on abseil) |
| `re2.dll` | `0460B1B097D1B9CD3F36DE97DA3020FB734474E380017F8F981920486453B256` | NotSigned | failed, WinError 4551 (depends on abseil) |
| `highs.dll`, `libutf8_validity.dll`, `zlib1.dll` | (not recorded) | NotSigned | loaded |

No 9.12 binary has a publisher or a validity period, because none is signed. The files were unchanged since
2026-11-16, when they last passed every solver test.

### What changed

The files did not change, but Windows' verdict on them did. Smart App Control first asks Microsoft's cloud
reputation service about an unsigned file. It runs the file only if that service judges it safe. It had
allowed these DLLs until 2026-12-03.

### OR-Tools 9.14.6206 (installed 15:59:39)

There have been **no 3077/3033 events since 9.14 was installed**. All its DLLs load, and every solver test
passes. Its DLLs are **also unsigned**:

| OR-Tools 9.14.6206 DLL (`ortools\.libs\`) | SHA-256 | Authenticode |
|---|---|---|
| `abseil_dll.dll` | `6C9367E35C1795B3EA5C5CE69313AFEBE68818BC6B0D4423C4440EB5A9C249BC` | NotSigned |
| `bz2.dll` | `3582956EB2EC01EFB96AA77B2C1AA0FFCF80979E81D718B02644587A4FEE499D` | NotSigned |
| `highs.dll` | `2FE6C101C1DDDFAF5BE6B1C86F9CD84C1F61DDDAC00F5B4F42F0CB1EC4FD8ADA` | NotSigned |
| `libprotobuf.dll` | `720EFDE09DCFD3F8AB3E401D1B550A9E1014889D7B1D594122F9E74699D33882` | NotSigned |
| `libscip.dll` | `D11A3E8F88D66F52701E76DABB6726384DA250B9FD10B694A0E50B86377CA3EB` | NotSigned |
| `libutf8_validity.dll` | `A2FC942C8DA8BA6F2C42C6E1E7B1A3121BC484C0C53A4F1C76F7B8BC063E348B` | NotSigned |
| `ortools.dll` | `2EA92AED29BD04DEA0D8C1962AEA5961EBF3EFB680E2FF0720B6F7A8FC692E31` | NotSigned |
| `re2.dll` | `18E47C0B6FD1C0176863A09B78A15029237A90863C75AB613E9345249D9F1946` | NotSigned |
| `zlib1.dll` | `D9EB48575F2D0D4AB637C9604EDDFA8BE5B1BC44D66921F6BB20C4C40D6C15B2` | NotSigned |

**The upgrade does not fix this permanently.** 9.14 runs because Smart App Control currently accepts these
files. 9.12 was also accepted until 2026-12-03. The same can happen to 9.14 later, or on another machine. The
only durable fix is a trusted signature (section 4). The fallback in section 5 keeps Optimization working if
it happens. Versions tested: 9.10 and 9.11 installed no DLLs on this Python. 9.13 and 9.14 loaded.

## 3. The 66 failures, test by test

Measured at HEAD `7dbce7e` with 9.12 blocked (63 backend, 3 e2e). Every one of them was caused by the block.
**All 66 pass with 9.14.6206** (backend 63/63 in 123 s; e2e re-run in the final campaign, see
docs/WORKFORGE_FINAL_COMPLETION_REPORT.md). No test was deleted, skipped or weakened.

Exceptions:
- **SU**: `app.engines.ortools_loader.SolverUnavailable` (503 `solver_unavailable`, reason WinError 4551),
  raised by `require_ortools()`.
- **VF**: `ValidationFailed: No MIP solver is available for this model`. The router found no OR-Tools MIP
  backend.
- **JOB**: a background job ended `failed` with `solver_unavailable`, and the test's `status == succeeded`
  assertion failed.
- **NV**: the schedule verification honestly returned `NOT_VERIFIABLE`, because the solver could not run.
- **EMPTY**: `available_linear_backends()` returned `[]`.

| # | Test | Exc. |
|---|---|---|
| 1 | `tests/engines/cross_validation/test_schedule_scenario.py::test_feasible_proposal_is_confirmed_with_measured_evidence` | SU |
| 2 | `…test_schedule_scenario.py::test_provably_infeasible_proposal_is_contradicted` | SU |
| 3 | `…test_schedule_scenario.py::test_added_person_name_is_scrubbed` | NV |
| 4–21 | `tests/engines/optimization/test_engine.py`: `test_lp_optimum_duals_and_reduced_costs`, `test_dual_sign_matches_a_resolve`, `test_knapsack_matches_brute_force`, `test_assignment_unique_optimum_has_no_alternative`, `test_alternatives_with_ties_and_near_optimal_window`, `test_lexicographic_levels`, `test_weighted_sum_with_mixed_senses`, `test_soft_constraints_per_unit_and_per_violation`, `test_infeasible_lp_conflict_set_is_irreducible`, `test_infeasible_integer_model_uses_assumptions`, `test_unbounded_lp_is_not_called_infeasible`, `test_time_limited_result_is_never_called_optimal`, `test_first_feasible_mode_is_heuristic`, `test_large_pure_integer_model_routes_to_scip`, `test_deterministic_repeat`, `test_csp_with_all_different`, `test_baseline_comparison`, `test_cancel_raises` | SU |
| 22 | `test_engine.py::test_mip_with_fractional_coefficients_goes_to_scip` | VF |
| 23–27 | `tests/engines/optimization/test_templates.py`: `test_assignment_template_blank_cost_forbids_pair`, `test_allocation_template_soft_unmet_and_expansion`, `test_schedule_capacity_template_uses_scheduling_model`, `test_selection_template_maps_rules_soundly`, `test_selection_soft_aggregate_rule_penalty_per_group` | SU |
| 28 | `test_templates.py::test_workload_template_lexicographic` | VF |
| 29–52 | `tests/engines/scheduling/test_scheduling.py`: `test_small_problem_is_solved_and_independently_valid`, `test_example_problem_solves_with_balanced_nights`, `test_status_is_never_optimal_without_proof`, `test_short_time_limit_still_gives_valid_reported_schedule_deterministically`, `test_optimisation_report_never_claims_more_than_measured`, `test_small_problem_is_proven_optimal_with_matching_objective`, `test_large_roster_is_balanced_within_limit`, `test_large_roster_respects_time_limit_and_says_when_bound_is_missing`, `test_large_roster_report_is_reproducible_including_bound`, `test_single_worker_runs_are_reproducible`, `test_absences_are_never_scheduled`, `test_rest_rule_prevents_night_then_day`, `test_locks_are_respected`, `test_part_time_gets_proportional_load`, `test_history_reduces_future_load`, `test_stability_keeps_a_valid_baseline`, `test_precheck_names_impossible_cells`, `test_solver_core_explains_rest_conflict_between_locks`, `test_hard_rules_are_never_relaxed_silently`, `test_scenario_absence_and_warnings`, `test_resilience_and_qualification_risk`, `test_cancellation_stops_quickly`, `test_tag_balance_regression_ortools_abs_offset`, `test_infeasible_scenario_with_failed_construction_does_not_abort` | SU |
| 53 | `tests/test_claude_exchange_e2e.py::test_claude_exchange_end_to_end` | JOB (scheduling.solve) |
| 54 | `tests/test_comparison_api.py::test_schedules_comparison_of_baseline_and_scenario` | JOB |
| 55 | `tests/test_model_studio_api.py::test_schedule_then_staffing_template` | JOB (workflow step) |
| 56 | `tests/test_optimization_api.py::test_examples_capabilities_validate` | EMPTY |
| 57–60 | `tests/test_optimization_api.py`: `test_solve_stores_result_with_provenance_and_metrics`, `test_infeasible_solve_is_stored_as_infeasible`, `test_models_crud_versioning`, `test_template_from_attached_csv` | JOB (optimization.solve) |
| 61–62 | `tests/test_scheduling_api.py`: `test_run_job_stores_results_and_scenarios`, `test_infeasible_run_is_stored_with_conflicts` | JOB |
| 63 | `tests/test_simulation_api.py::test_staffing_run_on_a_solved_schedule` | JOB (needs a solved schedule) |
| e2e 1 | `e2e/offline.e2e.ts` › the whole desktop workflow runs with no network access | JOB at the scheduling step |
| e2e 2 | `e2e/optimization-lab.e2e.ts` › example → solve → proven optimal result | UI showed "Solve failed" with the reason |
| e2e 3 | `e2e/scheduling-lab.e2e.ts` › example → solve → validated schedule and fairness | UI showed "Solve failed" with the reason |

(By file: 3 + 19 + 6 + 24 + 1 + 1 + 1 + 5 + 2 + 1 = 63.)

Root causes and fixes, by category:
- **SU, VF, EMPTY, JOB, NV**: the environment blocker described above. It was resolved for this machine by
  OR-Tools 9.14.6206 (`3a305e8`), which Smart App Control currently allows.
- **Defect fixed** (`7dbce7e`): the backend no longer crashes when the import fails. It reports the reason in
  `GET /system/info` and the Dashboard.
- **Regression tests added**:
  - `tests/test_ortools_optional.py`: simulated load failure; refusal with the reason; the backend still
    serves other modules; system info.
  - `tests/engines/optimization/test_highs_fallback.py`: 15 tests for the fallback in section 5.

## 4. Trusted code signing (what a release needs)

Measured on the portable build: **387 PE files (`.exe`, `.dll`, `.pyd`), 52 signed, 335 unsigned.**
- Signed: 44 by the Python Software Foundation (the CPython runtime, unchanged) and 8 by Microsoft (VC++ runtime,
  D3D compiler).
- **Unsigned:**
  - `WorkForge.exe` itself. Electron's npm `electron.exe` is not Authenticode-signed upstream.
  - 6 other Electron files (ffmpeg, dxcompiler, vulkan, swiftshader, electron_wer).
  - Third-party wheels: scipy 106, scikit-learn 69, pandas 45, pyarrow 29, statsmodels 26, OR-Tools 25,
    numpy 19, and one each from duckdb, fastexcel, polars, wrapt, pybind11_abseil, numpy.libs, google
    (protobuf), scipy.libs, rpds and pydantic_core.

**Signing only `WorkForge.exe` is not enough.** Smart App Control checks every executable image as it loads.
That is exactly how OR-Tools was blocked: the main process was the PSF-signed `python.exe`.

What Microsoft documents (fetched 2026-12-03):
- Smart App Control first asks the cloud service. If the service cannot make a confident prediction, a file
  signed with a certificate from a CA in the Microsoft Trusted Root Program is allowed to run. Malicious or
  unwanted apps are blocked even if signed, and there is no per-app bypass.
  Sources:
  - support.microsoft.com, "What is Smart App Control"
  - learn.microsoft.com/windows/apps/develop/smart-app-control/overview (2026-09-30)
  - …/code-signing-for-smart-app-control (2026-09-25), which says Artifact Signing is the preferred way.
- **Microsoft Artifact Signing** (formerly Trusted Signing). Source: learn.microsoft.com/azure/artifact-signing
  quickstart and FAQ, and azure.microsoft.com pricing page.
  - Basic tier: 5,000 signatures/month. Premium: 100,000 signatures/month. The dollar prices did not render on
    the pricing page; check the Azure pricing calculator.
  - Billing starts when the account is created.
  - Organizations are eligible in the US, Canada, EU, UK, Australia, NZ, Japan, South Korea, Singapore,
    Switzerland, Norway and Israel. Individual developers are eligible in the US and Canada only.
  - Validation takes 1–30 business days.
  - No EV certificates. SmartScreen reputation still builds over time.
- **Commercial OV/EV certificates.**
  - Since 2023-06-01 the private key must be in FIPS 140-2 L2 hardware (token or HSM).
  - Since 2026-02-23 the maximum validity is 459 days.
  - Sectigo's OV starts at USD 536.25/year on the five-year option; EV costs more.
  - DigiCert lists subscriptions from about USD 696 (the page doesn't say which product).
  - CAs state that since 2024, EV no longer gives instant SmartScreen reputation.

Requirements for a signed release:
1. Choose a publisher identity: Artifact Signing (organization in an eligible country, or an individual in
   the US/CA) or an OV certificate on a hardware token.
2. Sign **every** unsigned `.exe`, `.dll` and `.pyd` with `signtool sign /fd SHA256 /tr <timestamp> /td SHA256`.
   That includes `WorkForge.exe`, Electron's DLLs, every third-party wheel binary and the installer scripts
   (`Set-AuthenticodeSignature` for `.ps1`). Keep the existing PSF and Microsoft signatures as they are.
3. Licensing permits redistribution: OR-Tools Apache-2.0; numpy, scipy, pandas, scikit-learn and statsmodels
   BSD; pyarrow Apache-2.0; Electron MIT; CPython PSF. Signing adds a signature to third-party binaries, and
   the publisher then vouches for them, so build them from source or pin them by hash
   (`backend/requirements.lock`). Keep the licence notices.
4. Verify during packaging: `signtool verify /pa /all` on every PE file. The build must fail if any file is
   unsigned. Then regenerate `SHA256SUMS.txt`.
5. Cost: Artifact Signing's monthly fee, or a certificate (about USD 500+/year) plus a hardware token. Also
   allow time for organization validation.

None of this can be done here. There is no certificate, the publisher's identity can't be supplied by us, and
a self-signed certificate is not trusted by Smart App Control. **The package remains unsigned.**

## 5. Alternative local solver: HiGHS from SciPy (implemented, `699d5d3`)

- **What:** HiGHS, the LP/MIP solver bundled with SciPy 1.18.1, called through `scipy.optimize.linprog` (LPs,
  with duals) and `scipy.optimize.milp` (MIPs). It is a separate binary from OR-Tools. It is local and
  deterministic, and uses no network, key or AI.
- **When:** automatic routing still prefers OR-Tools. HiGHS is used when OR-Tools cannot be loaded, or when
  the user chooses "HiGHS" in Optimization Lab. Result fields record the backend, the reason
  ("OR-Tools is unavailable on this machine, so HiGHS from SciPy is used") and the solver version.
  `GET /system/info` and the Dashboard list both solvers, with their availability and the reason.
- **What it preserves:**
  - The same model compiler and hard constraints.
  - The same independent verification of the returned solution (`evaluate.py`).
  - Literal statuses: a time limit is never called optimal, and the bound comes from `mip_dual_bound`.
  - Phase-1 detection of unbounded models, and irreducible conflict sets by the deletion filter.
  - Duals and reduced costs at an LP optimum, matched against GLOP and a re-solve.
- **Limits:**
  - No all-different constraints. They are refused with the OR-Tools reason.
  - No CP-SAT assumption cores. The deletion filter is used instead.
  - No first-feasible stop. It searches for the optimum and says so.
  - A solve cannot be interrupted, so a cancel takes effect before it starts or at the time limit.
  - **Scheduling Lab has no fallback:** its model and explanations are built on CP-SAT, and a faithful second
    implementation is a separate project. Scheduling therefore depends on OR-Tools being loadable.
- **Also unsigned:** SciPy's HiGHS module is also unsigned
  (`scipy\optimize\_highspy\_core.cp312-win_amd64.pyd`,
  SHA-256 `E6BEB8321A4905C9BD0BA0EEC2DFA7E27D76A01AB7D0ABEAB81FCCE9AE6732E1`). The fallback guards against
  OR-Tools alone being refused. It does not escape Smart App Control.

Measured (same machine, 60 s limit, every result independently verified feasible):

| Model | OR-Tools (auto route) | HiGHS |
|---|---|---|
| Assignment 30×30 (binary) | CP-SAT, optimal 170, 0.51 s | optimal 170, 0.08 s |
| Assignment 60×60 (binary) | SCIP, optimal 181, 0.26 s | optimal 181, 0.24 s |
| Knapsack 80 items × 12 rows | CP-SAT, optimal 2656, 0.29 s | optimal 2656, 1.45 s |
| LP 2000 vars × 1000 rows | GLOP, optimal 49557.3179, 0.88 s | optimal 49557.3179, 1.61 s |

The examples `production_lp`, `knapsack`, `assignment` and `workload` give the same optimum with both solvers
(`test_fallback_matches_ortools_optimum`).

## 6. Independent Windows environment: not verified

This was not done, because none was available.
- The repository has no git remote, so there is no CI Windows runner to push to.
- The machine runs Windows 11 Home, which has no Windows Sandbox or Hyper-V.
- There is no second Windows machine.
- A GitHub-hosted Windows runner (Windows Server, which has no Smart App Control) would check a clean Windows
  image, but not Smart App Control's behaviour.

A Linux run was not used as a substitute. This is **not verified** and is listed as open in the completion
report. To close it: run `scripts/check-native-imports.py` and
`pytest tests/engines/scheduling tests/engines/optimization` on a clean Windows 11 machine with Smart App
Control on, both from the source checkout and from the portable package.
