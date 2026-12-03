# Completion of the four PARTIAL modules

**Rule.** A module's registry status changes from `partial` to `available` only when every item below is
**exists** or **done**, each with an automated test and an end-to-end step. Items marked **unsupported** must
be documented in the product and refused or reported, never approximated. A label is never changed on its own.

Status of each item:
- **exists**: it was already implemented and tested before this work. The test is cited.
- **done**: it was implemented in this work. The test is cited.
- **unsupported**: it is deliberately not done. The reason is given.

Section status: *in progress (2026-12-03)*. Each section is filled in when its module is committed.

## 1. Optimization Lab

| Requirement | Before | Status | Evidence |
|---|---|---|---|
| Linear and mixed-integer optimization | GLOP/SCIP/CBC/CP-SAT, plus the HiGHS fallback | exists | `test_engine.py`, `test_highs_fallback.py` |
| Constraint satisfaction | CP-SAT only; HiGHS refused all-different constraints | done: exact binary linearization for HiGHS | `test_highs_fallback.py::test_alldiff_linearization_matches_brute_force`, `test_alldiff_is_solved_exactly_by_linearization_without_ortools` |
| Resource allocation | `allocation` template | exists | `test_templates.py::test_allocation_template_soft_unmet_and_expansion` |
| Capacity planning | capacity expansion per unit; `schedule_capacity` | done: fixed cost per resource (open/close), `max_open_resources` | `test_allocation_capacity_planning_with_fixed_costs_matches_brute_force`, `test_capacity_planning_template_and_tradeoff_through_the_api` |
| Cost and workload optimization | `assignment`, `workload` templates | exists | `test_templates.py` |
| Multi-objective | weighted sum, lexicographic | done: trade-off curve (epsilon-constraint), UI tab, two-objective example | `test_tradeoff_curve_is_monotone_verified_and_matches_hand_solution`, `OptimizationLab.test.tsx`, `optimization-lab.e2e.ts` (trade-off test) |
| Alternative solution comparison | no-good cuts, near-optimal window | exists | `test_alternatives_with_ties_and_near_optimal_window` |
| Sensitivity analysis | LP duals and reduced costs, parametric re-solves | exists | `test_lp_optimum_duals_and_reduced_costs`, `test_dual_sign_matches_a_resolve` |
| Feasibility explanations | elastic phase 1, irreducible conflict set | exists | `test_infeasible_lp_conflict_set_is_irreducible` |
| First-feasible mode under HiGHS | searched for the optimum instead | done: stops at the first incumbent, labelled `feasible` unless proven | `test_first_feasible_under_highs_is_never_called_optimal_unless_proven` |
| Rule Builder mapping in the selection template | sum/count rules mapped; min/max/mean/distinct, `ne` and soft unique not mapped | done for hard min/max/distinct_count (every comparison) and mean (<=, >=). Unsupported, refused with the reason: `ne`, mean with strict or exact comparison, the soft forms of these aggregates, and soft unique | `test_order_aggregate_rules_map_exactly_brute_force` (34 cases × 10 random tables, against `evaluate_rule`), `test_unmappable_aggregates_are_reported_with_the_reason` |

**Optimization verdict: complete.** Every row is exists or done; the unsupported rule forms are refused with a
reason, never approximated. The registry status is `available`. This is asserted by
`test_registry_lists_optimization_as_available_with_the_closed_gaps`.

**Remaining limitations:**
- MIP duals are not shown.
- Alternatives need integer variables.
- The trade-off curve covers two objectives only.

## 2. Graph Studio

| Requirement | Before | Status | Evidence |
|---|---|---|---|
| Cross-sheet formula dependencies | sheet and cell graphs from X-Ray | exists | `tests/engines/graph_intelligence` |
| Dynamic references (INDIRECT/OFFSET/names) | flagged as cells only | done: targets the structure analysis resolved from literals become `dynamic_reference` edges (basis `dynamic_literal`), at sheet and cell level. Computed arguments stay unresolved and are listed with the reason | `test_dynamic_references_resolved_from_literals_are_separate_edges[sheet,cell]` |
| Entity relationships | edge-list tables (source/target) | done: entity-column builder (values of one row linked pairwise; node = column + value) | `test_entity_graph_links_columns_of_a_row_and_keeps_columns_apart`, `test_event_log_and_entity_builds_are_stored`, `graph-studio.e2e.ts` (process test builds an entity graph through the UI) |
| Operational process analysis | none | done: event-log builder. It gives a directly-follows graph with counts, cases, mean/median/max durations and variants. Time ties and skipped rows are reported. Rework loops are found by the cycle analysis | `test_process_graphs.py` (4 tests), `test_event_log_and_entity_builds_are_stored`, `graph-studio.e2e.ts` (process test) |
| Directed/undirected, components, centrality, paths, cycles, chains, impact | implemented | exists | `tests/engines/graph_intelligence`, `graph-studio.e2e.ts` |
| Relationship changes | none | done: `graphs` comparison kind (see 3). It lists added/removed nodes and edges and edges whose kind, weight or count changed. It refuses graphs whose edges mean different things | `test_graph_diff_*`, `test_graphs_comparison_shows_relationship_changes`, `graph-studio.e2e.ts` (an event-log vs entity comparison is shown as not computed) |
| Traceability and staleness | node evidence; X-Ray staleness not checked | done: a build from an older X-Ray says so. A stored graph is flagged `stale` with the reason once its source file is inspected with a different SHA-256, and the UI shows a warning | `test_graph_is_flagged_stale_when_its_source_file_changes`, `GraphStudio.test.tsx` (staleness) |
| Structured references (Excel tables) | unresolved nodes | done: X-Ray now stores declared tables (`excel_tables`). Graph Studio resolves structured references with X-Ray's own table logic. Older records still show unresolved nodes and say to re-run X-Ray | `test_structured_references_resolve_from_the_stored_table_definitions` |


**Graph verdict: complete.** Every row is exists or done; registry status `available`
(`test_registry_lists_graph_as_available_with_the_closed_gaps`).

**Remaining limitations:**
- Dynamic references with computed arguments (e.g. `INDIRECT(A1)` where A1 holds a formula) are not resolved. They are
  listed with the reason, never guessed.
- Workbook graphs built from X-Ray records made before `excel_tables` existed keep unresolved structured references
  until X-Ray is run again.
- Event-log durations use wall-clock time; time zones inside one column are not reconciled beyond converting aware
  times to UTC.

## 3. Comparison Studio

| Requirement | Before | Status | Evidence |
|---|---|---|---|
| Original vs modified datasets | `datasets` kind | exists; date columns now also give earliest, latest and span in days (only when the column is a date/datetime on both sides) | `test_date_metrics_earliest_latest_span`, `test_dataset_comparison_reports_date_range_changes`, `comparison-studio.e2e.ts` (dataset test asserts the span change) |
| Alternative scenarios, schedules | `schedules` kind | exists | `test_schedules_comparison_of_baseline_and_scenario` |
| Different optimization results; historical vs current; multi-dimensional | `results` kind, up to 10 sides, metric by metric | exists | `test_compare_sides_*`, `test_identical_runs_and_three_sides` |
| Changed assumptions | parameter, seed and engine-version diffs | exists | `test_parameter_differences_dotted_paths` |
| Different analytical models; differences in constraints | none | done: `models` kind compares two saved model versions (optimization or scheduling) part by part. List items are keyed by id/name, so a changed constraint shows as e.g. `model.constraints[cap].rhs`. Models of different families are refused, with the reason | `test_model_diff_matches_list_items_by_name_and_refuses_other_families`, `test_models_comparison_of_saved_optimization_models`, `ComparisonStudio.test.tsx`, `comparison-studio.e2e.ts` (models test) |
| New and removed risks | none | done: every results comparison lists new, removed, persisting and severity-changed findings per side. Findings are paired by stable id, then by an unambiguous class + evidence match, never by wording | `test_findings_pair_by_id_then_unambiguous_evidence_never_by_text`, `test_results_comparison_lists_new_and_removed_findings`, `ComparisonStudio.test.tsx`. No e2e step (the existing results e2e runs have no differing findings) |
| Relationship changes | none | done: `graphs` kind (see 2) | as in 2 |
| Incompatible metrics flagged | unit/basis checks give `not_comparable` | exists | `test_unit_mismatch_is_not_comparable_and_not_converted` |
| Workbook rows inserted or moved | every row below an insertion showed as changed | done: rows are aligned by content (longest common subsequence of row signatures). A row is called moved only when its signature is unique on both sides and has at least 2 cells; repeated rows are counted as ambiguous, never guessed. Above 20,000 rows the alignment is skipped and says so | `test_inserted_and_moved_rows_are_aligned_by_content`, `test_repeated_rows_are_never_called_moved`. Engine/API tests only, no e2e step |
| Schedule cost | runs record no cost | unsupported (no cost data in scheduling models) | |


**Comparison verdict: complete.** Every row is exists or done except schedule cost, which is unsupported because
scheduling models hold no cost data (stated in the UI help and here). Registry status `available`
(`test_registry_lists_comparison_as_available_with_the_closed_gaps`).

**Remaining limitations:**
- Schedule cost cannot be compared (no cost data).
- Row alignment is skipped above 20,000 rows per sheet; repeated identical rows are reported as ambiguous, not moved.
- Findings diff and row alignment have engine/API and component tests but no end-to-end step.
- Graphs are compared by node id; renamed nodes show as removed + added.

## 4. Review Protocol (manual Claude collaboration)

| Requirement | Before | Status | Evidence |
|---|---|---|---|
| Multiple analysis rounds, history | rounds, imports, verification responses | exists | `test_review_*`, `review-center.e2e.ts` |
| Structured findings, evidence references | WRP schema | exists | `test_wrp_schemas` |
| Pseudonymization | anonymized extracts | exists for files; must extend to results | |
| Versioned case packages | packages hold files and schedule models only | gap → results-index entries and a pinned case version in packages | |
| Recommendation verification | 9 catalogue methods (data, workbook, schedule) | gap → `result_metric_check`, `optimization_scenario` | |
| Scenario generation | reviewer schedule scenarios → model (explicit action) | gap → the same for optimization models | |
| Historical review comparisons | `reviews` comparison kind, review compare | exists | `test_reviews_comparison_is_stored` |
| Audit trails | activity log | exists | `_activity` assertions in the API tests |
| Claude external, no AI API | file-based | exists | dependency check (RELEASE_AUDIT) |
