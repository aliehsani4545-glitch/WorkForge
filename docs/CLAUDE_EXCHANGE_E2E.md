# Claude exchange: end-to-end verification

WorkForge exchanges findings with an external reviewer through files only. Claude stays external and is used manually through its own interface: WorkForge has no AI API, no keys and no cloud dependency. This document records the end-to-end test of that exchange and what it found.

Test: `backend/tests/test_claude_exchange_e2e.py`. Dataset: `sample_data/ward_roster.py`, a synthetic ward with invented names. The real workbook is never used.

## What the exchange looks like

| Step | Who | What happens |
|---|---|---|
| 1. Case | User | Create a project, attach the roster, inspect it |
| 2. Source data | User | Import the roster as a scheduling model (14 nurses, 28 days, shifts D/K/N, demand derived from the roster) |
| 3. Analyse | WorkForge | Solve the model; analyse the impact of a new hire, including the workbook's formulas |
| 4. Package | User → file | Export a review package (zip). Employee names are replaced by ids everywhere in it |
| 5. Review | User + Claude, outside WorkForge | The user gives the package to Claude and saves Claude's JSON response |
| 6. Import | User | Import the response. WorkForge checks every reference against the package and warns about unknown ones |
| 7. Verify | WorkForge | Every recommendation is checked with WorkForge's own deterministic methods. Proposed scenarios are solved and re-validated |
| 8. Run the scenario | User | **Add to model as scenario** in the Review Center, then solve it in the Scheduling Lab |
| 9. Report | User → file | Export the verification response (zip) for the reviewer's next round |

## New in this milestone

- **Verification method `schedule_scenario`** (catalogue v1.0, 9 methods in total). A reviewer proposes scenario changes for a model, with `model_id`, `problem_fingerprint`, `changes` and `claim` (`feasible` or `fairer`). WorkForge applies the changes to a copy of the model's current version. It solves both the current model and the scenario with the same deterministic options (one worker, seed 0), then re-checks both schedules with the independent validator.
- **Status rules.** These follow measured results only.

  | Status | When |
  |---|---|
  | `CONFIRMED` | The scenario schedule breaks no hard rule and covers every minimum. For `fairer`, its largest deviation is also lower than the current model's |
  | `CONTRADICTED` | The solver *proved* the scenario infeasible. For `fairer`, also when the scenario is not fairer and both schedules are proven optimal |
  | `PARTIALLY_CONFIRMED` | `fairer` only: the scenario is feasible but showed no fairness gain, and neither schedule is proven optimal, so the claim is not refuted |
  | `NOT_VERIFIABLE` | Unknown model or ids, a model that changed since the export (fingerprint), invalid change kinds, or no decision within the time limit |

  A time-limited solve that finds nothing is never counted as a contradiction.
- **Reference checks on import.** Each review package now records the ids it contains (migration v11, `review_exports.reference_index`). On import, WorkForge warns about:
  - `related_finding_ids` that cite a `WF-…` finding not in the package;
  - other cited ids that are neither in the response nor WorkForge findings;
  - scheduling model ids not in the package;
  - fingerprints that differ from the package;
  - employee or shift ids that don't exist in the model.

  Packages exported before this change carry no index, so nothing is checked for them.
- **Reviewer instructions.** Packages that contain scheduling models gain a "Scheduling models" section. It explains how to write a scenario proposal and tells the reviewer to refer to people only by employee id.
- **Add to model as scenario.** `POST /projects/{p}/reviews/findings/{key}/schedule-scenario` and the Review Center button. This saves the proposal as a scenario of its model:
  - It is an explicit user action, and the model's baseline is unchanged.
  - It is refused when the model changed since the export, the proposal doesn't fit the model, the scenario already exists, or the model already has 20 scenarios.
  - It is audited as `schedule_model.scenario_from_review`.
- **Package-wide name scrubbing.** When scheduling models are included, their employee names are replaced by employee ids in *every* string of the package. That includes file metadata such as column names, and data extracts. The labels of source-grid lines the user excluded from the import are replaced too, by `<model id>-excluded-line-<n>`.

## Measured run (2026-12-01, this machine, offline)

The response used in the test is **hand-written** and representative of a reviewer's answer; it was not produced by an AI model. Its ids are copied from the exported package. Outbound connections are blocked for the whole test: any connection to a non-loopback address fails it. Network attempts recorded: **0**.

**Model and baseline**
- Model: 14 employees, 28 days, shifts D, K, N, and 21 derived demand rows.
- Baseline solve (3 s limit, deterministic): status `feasible`, quality `optimised`, largest fairness deviation 1.83 weighted hours, 3.1 s.

**Impact of a new hire**
- Workbook dependents:
  - Summering: ranges ending at the last person, per-person formulas, and indirect dependents;
  - Bemanning: ranges ending at the last person.
- Risks: `RSK-IMP-WB-RANGE`, `RSK-IMP-WB-FAMILY` and `RSK-IMP-FAIR`.

**Package**
- `REV-…` zip, 22.9 kB: package JSON and Markdown, reviewer instructions, schemas, manifest.
- 4 WorkForge findings.
- No employee name anywhere in the zip.

**Import warnings.** All three planted errors were caught, and no false warning was raised:
- C005 names employee `e099`, who is not in the model.
- C006 proposes a scenario for model `scm_does_not_exist`, which is not in the export.
- C007 cites `WF-SCHED-NOT-IN-PACKAGE`, which is not in the export.

**Verification** (verify-all):

| Finding | Reviewer's claim | WorkForge status | Why |
|---|---|---|---|
| C001 | Summering totals stop at the last person | REQUIRES_HUMAN_REVIEW | The reviewer marked it for human judgement; no method applies (it matches WorkForge's own impact finding) |
| C002 | One nurse at 80 % is still workable | CONFIRMED | Valid schedule: 240 assignments, no violations, every minimum covered |
| C003 | A float nurse makes the workload fairer | PARTIALLY_CONFIRMED | Feasible, but the largest deviation went 1.83 → 2.10, and neither schedule is proven optimal |
| C004 | Seven people on leave in the same week is workable | CONTRADICTED | Proven infeasible (17 conflicts: daily capacity) |
| C005 | Change for `e099` | NOT_VERIFIABLE | Employee id not in the model |
| C006 | Raise night demand on an unknown model | NOT_VERIFIABLE | Model does not exist |
| C007 | Hypothesis with no method | NOT_VERIFIABLE | No catalogued method was suggested |

**Scenario run**
- C002 was added to the model as scenario `rev_C002` (model version +1, problem unchanged). Adding it twice is refused (409), and adding C005 is refused (422).
- The Lab solve of that scenario gives the same largest deviation as the verification: 1.77 vs 1.77. Both runs report themselves deterministic.

**Verification response**
- `VRS-…` zip, 16.8 kB, 7 results.
- Valid against `verification_result.schema.json`.
- No employee name in it.

**Overall:** the source workbook was unchanged, and the test took 27.2 s on a machine running at 100 % CPU from other processes.

## Defects the test found, and fixes

1. **Employee names in review packages.** File metadata in `metadata_only` mode (a column name of the roster's table) carried an employee's name, although the export said names were withheld. This also corrects an earlier claim: the scheduling section never contained names, but this metadata path did, until this fix.
   - **Fix.** Package-wide scrubbing whenever scheduling models are included, also covering the labels of grid lines the import excluded.
   - **Tests.** The e2e tests assert it on the package, in `metadata_only` and `findings_only` modes, and on the verification response.
   - **Real workbook (temporary copy, counts only).** 20 employees: 0 full-name hits and 0 name-token hits in both modes. The 2 excluded grid lines: 2 label hits in table column names before the fix, 0 after.
2. **Process abort in the solver (OR-Tools 9.12).** An infeasible scenario whose construction also failed reached the CP-SAT feasibility search. The deterministic interleaved portfolio was given the invalid construction as a hint, and CP-SAT aborted the whole Python process (`Check failed: heuristics.fixed_search != nullptr`).
   - **Exposure.** The same path runs in Scheduling Lab solves and in resilience checks, so a user could crash the backend with an infeasible roster.
   - **Fix.** The deterministic feasibility search no longer passes that hint. The hint is infeasible by definition, because the search only runs when the construction broke a hard rule. Parallel (non-interleaved) solves keep it.
   - **Regression test.** `test_infeasible_scenario_with_failed_construction_does_not_abort` uses the ward roster. Its problem aborted the process when solved with the old feasibility search, which was checked by patching that search back in.
   - **Unchanged.** The CP-SAT polish keeps its hint, which is a valid schedule.
   - **Speed of feasible cases.** Three feasible problems whose construction fails were measured on the same loaded machine (time without hint vs old hinted search): ward with 4 on leave, 0.5 s vs 0.7 s; example with demand +2, 0.9 s vs 3.1 s; example with 8 on leave, 0.4 s vs 0.7 s. All found schedules. The large-roster figures in ADR-008 were not re-measured; their constructions are valid now, so this search does not run for them.

## Limitations

- **The reviewer response is hand-written.** No actual Claude session took part in the test, because Claude is used manually outside WorkForge by design. The test checks that WorkForge handles such a response correctly; it says nothing about the quality of any particular reviewer's answers.
- **Solve times count twice.** `schedule_scenario` solves twice per finding, within the time limit the reviewer gives (default 10 s, at most 60 s, per solve). Verify-all runs findings one after another.
- **Fairness verdicts describe the schedules found,** not every possible schedule, unless both are proven optimal. Deviations are measured against each problem's own targets, and those change when people or demand change.
- **Name scrubbing matches whole names only.** A first name on its own, written by a user in free text, is not detected.
- **Scrubbed names can't be cited back.** A column or file name that contained a person's name appears scrubbed in the package. A reviewer who cites it can't be resolved to the file, and may cause an "unknown file" warning.
- **Other methods are not scrubbed.** Only `schedule_scenario` scrubs its verification records. Other methods report values from the user's own tables; for example, `workload_distribution` on an attached Assignments export lists employee names as entities, and those go into the verification response.
- **The network guard covers Python sockets in the test process.** The desktop application was verified offline in milestone P6; see [OFFLINE_VERIFICATION.md](OFFLINE_VERIFICATION.md).
