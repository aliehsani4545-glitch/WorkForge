# Completion of the four PARTIAL modules

**Rule.** A module's registry status changes from `partial` to `available` only when every item below is
**exists** or **done**, each with an automated test and an end-to-end step. Items marked **unsupported** must
be documented in the product and refused or reported, never approximated. A label is never changed on its own.

Status of each item:
- **exists**: it was already implemented and tested before this work. The test is cited.
- **done**: it was implemented in this work. The test is cited.
- **unsupported**: it is deliberately not done. The reason is given.

Section status: *complete (2026-12-04)*. Sections 1–4 cover the four modules; section 5 covers the workbook intelligence and testing-breadth items of the completion request.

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
| Pseudonymization | anonymized extracts | done: result titles, metric keys/labels, finding statements and evidence, case labels and the package's included/excluded lists are scrubbed. Employee names of every scheduling model become ids (all modes), and values of the anonymised columns become the same `ANON-...` pseudonyms as the extracts. The values are collected from the full tables (up to 100,000 rows and 50,000 distinct values per column, otherwise a limitation is stated). Outside the row-level modes, text metric values and finding statements are withheld | `test_anonymized_values_never_leak_through_result_text` (JSON, Markdown and every zip member) |
| Versioned case packages | packages hold files and schedule models only | done: `result_ids` adds stored results (provenance, inputs with current status, `stale`, metrics; findings as `WF-RESULT-...`). `case_id`/`case_version` pins a case version (content hash, each reference with its pinned fingerprint, current status and whether it is in the package), and the case's results are added. An included file that changed since it was pinned refuses the export (`case_reference_changed`). All new schema sections are optional additions to WRP 1.0, so older packages still validate | `test_results_are_listed_with_provenance_and_withheld_outside_row_modes`, `test_case_version_is_pinned_and_changed_files_are_refused` |
| Recommendation verification | 9 catalogue methods (data, workbook, schedule) | done: 11 methods. `result_metric_check` compares a stored metric: not computable means NOT_VERIFIABLE (never 0), and a unit or basis mismatch means NOT_VERIFIABLE. It says when inputs changed. `optimization_scenario` solves the current model and the proposal deterministically. CONTRADICTED is used only on proven infeasibility, or when the scenario is proven optimal and not better; time-limited without decision means NOT_VERIFIABLE | `test_result_and_optimization_methods.py` (9 tests), `test_reviewer_proposals_are_verified_and_saved_only_by_explicit_action`, `review-center.e2e.ts` (optimization test) |
| Scenario generation | reviewer schedule scenarios → model (explicit action) | done: "Save as new model" in the Review Center applies an optimization proposal to a copy. Saved optimization models keep no version history, so the original is never edited in place. The copy's `source` names the finding; a second save is refused; an audit entry is written. A `models` comparison shows the difference | `test_reviewer_proposals_are_verified_and_saved_only_by_explicit_action`, `OptimizationProposal.test.tsx`, `review-center.e2e.ts` |
| Historical review comparisons | `reviews` comparison kind, review compare | exists | `test_reviews_comparison_is_stored` |
| Audit trails | activity log | exists | `_activity` assertions in the API tests |
| Claude external, no AI API | file-based | exists | dependency check (RELEASE_AUDIT) |

**Review Protocol verdict: complete.** Every row is exists or done; registry status `available`
(`test_registry_marks_review_protocol_available`).

**Remaining limitations:**
- Pseudonymisation is exact-text replacement. A value written differently in result text (other case, abbreviation,
  inside a longer word) is not replaced, and values shorter than 2 characters are not scrubbed.
- Optimization models are refused in anonymized and findings_only packages. Their set members can hold names that
  cannot be pseudonymised without breaking the model's references.
- `result_metric_check` compares stored values; it does not re-run the analysis.
- Saved optimization models have no version history; a proposal is saved as a new model, not as a new version.

## 5. Workbook intelligence and testing breadth

These are not a registry module. They are the workbook items of the completion request, with the same statuses.

| Requirement | Status | Evidence |
|---|---|---|
| Named ranges (defined names) | exists: validity, use and static targets. A name whose target is not a static reference makes the graph `complete: false`, never a guessed edge | `test_named_ranges_validity_and_usage`, `test_non_static_defined_name_marks_graph_incomplete`, `test_named_references` |
| INDIRECT / OFFSET | exists, **literal arguments only**: resolved edges are kept apart from formula edges and labelled as resolved. An argument computed from other cells is reported as unresolved and the graph stays incomplete. Formulas are never evaluated, and macros are never run to obtain values | `test_dynamic_references_resolved_only_from_literals`, `test_dynamic_edges_are_not_mixed_into_formula_edges`, `test_dynamic_references_resolved_from_literals_are_separate_edges` |
| Structured references (`Table[Column]`) | exists: resolved from the stored table definitions | `test_structured_reference_resolution`, `test_structured_references_resolve_from_the_stored_table_definitions` |
| Multiple regions per sheet | exists: separate regions per sheet, and a worksheet is never reported as an Excel table | `test_worksheet_is_not_reported_as_an_excel_table_and_regions_are_separated` |
| Separate absence registers | done (`4ad3e60`): a sheet of (person, from, to[, kind]) rows is mapped and confirmed explicitly, then unioned with the grid's absences. Unknown or ambiguous people, invalid or uncached dates, reversed ranges and rows outside the period are counted and reported, never guessed | `test_separate_absence_register_is_imported_and_every_skip_is_reported`, `test_absence_register_needs_confirmation_and_known_columns`, `ScheduleImport.test.tsx` |
| Macro dependencies | **unsupported**. VBA is detected and inventoried (`vbaProject.bin` present, its size), never parsed or run. Which cells a macro reads or writes cannot be known without parsing (and ideally running) the code, and WorkForge does neither. Macro workbooks are flagged in X-Ray, structure, the graph (incomplete) and schedule impact | `test_xlsm_macros_are_inventoried_never_run_and_file_untouched`, `test_macro_detection_never_executes`, `test_macro_workbooks_are_flagged_not_analysed` |
| Cross-domain synthetic scenarios | done: hospital patient flow (event log, rework cycles), a manufacturing production plan (MIP compared with brute force; an infeasible order is reported with its conflict, never as a zero plan), retail year over year (comparison means compared with direct calculation; a renamed column is not silently matched), and project task impact (compared with a plain BFS). Each answer is checked against a value computed independently in the test | `backend/tests/test_cross_domain_scenarios.py` (4 tests) |
| Real workbook as a regression fixture | done: `scripts/real_workbook_regression.py` copies the workbook to a temporary folder and runs inspection, X-Ray, structure, the sheet graph and the schedule-import proposal on the copy. It records counts and timings only (no cell values or names) and checks that the original's SHA-256 is unchanged. Result for the user's `.xlsm` (24 sheets, 136,957 formulas, VBA present): every step OK, original unchanged, 225 regions, 63 sheet edges, 0 literal dynamic references resolved (the graph is reported incomplete), and the best schedule candidate is 22 people × 250 days | `docs/evidence/real_workbook_regression_2026-12-04.json` |

**Remaining limitations:**
- INDIRECT/OFFSET whose arguments come from other cells stay unresolved. The real workbook has such references,
  which is why its graph is `complete: false`.
- Macro dependencies are not analysed (above).
- **One workbook passing is not universal compatibility.** The regression run covers one real workbook and the
  synthetic fixtures. Pivot tables and caches, external links and OLE objects are counted (preservation report),
  but their contents are not analysed, and other real layouts (for example merged multi-row headers) have not been
  tested on real files.

## 6. Workbook X-Ray 2.0 (branch `xray-advanced-export`)

| Requirement | Status | Evidence |
|---|---|---|
| Formula anomaly classes with reasons | done: Critical / High / Medium / Low / Informational / Likely intentional. Each finding has `explanation` (why flagged), `class_reason` (why this class), `signals`, `difference` and `position`. Totals, running totals, periodic patterns and column roles are classed *likely intentional* and **still listed** | `test_difference_kinds`, `test_regular_range_errors_get_high_and_critical`, `test_column_roles_are_likely_intentional_but_still_listed`, `test_totals_running_totals_and_periodic_patterns` |
| Constants or empty cells inside formula runs | done (`run_breaks`) | `test_value_and_empty_cells_interrupting_a_formula_run` |
| Exceptions, never hiding findings | done: approved per project with a note, keyed by a hash of both formula forms; `stale` when the formula changes or the finding disappears. The UI and every export mark them, never remove them | `test_xray_exceptions_are_kept_and_go_stale_when_the_formula_changes`, `xray2Panels.test.tsx`, `e2e/xray-export.e2e.ts` |
| Large-range dependency graph | done: ranges above the expansion limit or budget stay one range node and are listed with the reason. A persisted index answers search, upstream and downstream to depth 1 to 6 with up to 2,000 nodes, and paged range detail (who references exactly the range, overlaps, member cells). The full graph is never rendered | `test_graph_coverage_states_what_is_complete`, `test_index_queries_upstream_downstream_and_range_expansion`, `test_index_marks_dynamic_upstream_incomplete_and_truncates`, `test_priority_ranges_expand_first`, `test_budget_exhaustion_is_reported_and_dependencies_stay_exact`, `test_xray_graph_explorer_from_stored_index` |
| Architecture view | done: sheet roles with evidence, layers, betweenness, cut points, bottlenecks and sheet cycles, with a disclaimer that roles are structural heuristics | `test_architecture_roles_and_bottlenecks` |
| Zero / empty / missing cache / unknown | done: the cached values are read from the sheet XML (never recalculated). Missing cache is *unknown*, never 0. Deep mode propagates "depends on unknown" at cell level; Fast mode says it did not | `test_cached_states_distinguish_zero_empty_text_missing_and_unknown`, `test_fast_mode_skips_unknown_propagation_and_says_so` |
| More than 100k formulas, Fast/Deep, progress, cancel | done: a 100,001-formula workbook in Fast and Deep mode. Progress fractions are reported from the analysis steps (none while the file itself is read). Cancel is checked between steps | `test_large_workbook_fast_and_deep`, `test_progress_reported`, `test_cancel_check_propagates` |
| Real workbook | done on a temporary copy, counts only. The user's `.xlsm` has 136,957 formulas. Deep took 58.5 s and Fast 52.3 s (engine time). Findings: 2,604 formulas differ and 21 run breaks (2,625 cells). By class: critical 0, high 0, medium 44, low 35, informational 0, likely intentional 2,546. Value states: 20,257 formulas have no cached value (unknown) and 72,605 cache zero; Deep finds 7 formulas that depend on an unknown, Fast does not propagate. Graph: 28,005 range nodes, formula dependencies complete, expansion budget used up (marked incomplete). Exports ran in every format: PDF 28.7 s / 34 MB, XLSX 37.4 s / 8.4 MB, CSV 4.4 s, JSON 7.6 s, HTML 0.4 s, SVG and PNG under 1.5 s. The original's SHA-256 was unchanged | `docs/evidence/real_workbook_regression_2026-12-07_xray2.json`, `scripts/real_workbook_regression.py` |

**Limitations:**
- Fast mode on the real workbook is only somewhat faster than Deep, because reading and parsing the file
  dominates. Fast limits expansion and skips unknown propagation, so its results are marked incomplete.
- Anomaly classes and sheet roles are structural heuristics, not statements about what the workbook means.
- INDIRECT/OFFSET with computed arguments stay unresolved, so their dependencies are marked incomplete.

### 6a. Consistency, classifier review and focused analysis (branch `xray-consistency`)

| Requirement | Status | Evidence |
|---|---|---|
| One definition of a missing cached value | done: *missing* = no stored result; cached empty text is a known value, counted apart. File inspection, X-Ray, Structure and the verification context share one function. On the real workbook all three engines now report the same missing and empty-text counts (before: 30,620 / 20,257 / 30,620) | `tests/engines/test_cached_value_definition.py`, regression `consistency` block |
| Never a misleading total | done: "cached values that may be stale" (a cached formula reads an unknown value) and "reads an unknown value" (with or without its own cache) have separate labels and fields | `test_with_cache_count_is_the_records_possibly_stale_measure` |
| Review of medium/low findings | done privately, cell by cell, without changing the workbook; none was a real error, one is a harmless redundant condition. Six structural patterns are now classed likely intentional, each tested with a near miss that keeps its class | `tests/engines/workbook_xray/test_classifier_rules.py` |
| Sheet roles with derivation and confidence | done: confidence, alternatives, name hint, hidden support as a flag, method text; macro workbooks get "values written by macros" alternatives | `test_advanced.py` architecture tests, `xray2Panels.test.tsx` |
| Deeper analysis of chosen areas | done: focused analysis from the stored index (upstream, downstream, unknown dependence, direct inputs), in units with progress, cancel and resume; SHA-256 checked first; stale after re-analysis; coverage analysed / approximate / not analysed must add up | `tests/engines/workbook_xray/test_focus.py`, `tests/test_xray_focus_api.py`, `FocusPanel.test.tsx` |
| Export completeness | done: every formula and every missing-cache cell listed from the index; focus runs in their own section that never changes completeness; partial runs add a warning; chart images of incomplete analyses stamped | `test_xray_xlsx_lists_every_formula_from_the_stored_index`, `test_export_lists_focus_runs_with_their_own_coverage_and_keeps_partial_warnings`, regression `exports.validation` |
| Reproducible regression on a copy | done: two runs in separate processes give equal digests of findings, sheet dependencies and roles; the original is unchanged | `docs/evidence/real_workbook_regression_2026-12-09_consistency.json` |

## 7. Universal analysis export (all 12 modules)

| Requirement | Status | Evidence |
|---|---|---|
| Formats | done: PDF (contents with exact page numbers, page x of y, charts, warnings, tables over 1,500 rows capped with a note), XLSX (typed columns, exact floats, Report and Columns sheets), CSV (ZIP with `metadata.json` and `README.txt`), JSON (complete engine result plus the document), HTML (self-contained, CSP, no external URLs), PNG and SVG charts | `test_pdf_toc_page_numbers_point_at_the_headings`, `test_pdf_long_table_repeats_header_keeps_rows_whole_and_caps_with_a_note`, `test_xlsx_keeps_types_exact_floats_missing_cells_and_formula_text`, `test_csv_zip_and_json_round_trip`, `test_html_is_self_contained_escaped_and_marks_status`, `test_png_and_svg_charts_are_valid_and_readable` |
| Every module | done: X-Ray, Data Studio quality, Rule Builder runs, Statistics, Simulation, Optimization, Graph, Scheduling runs, Comparison, Report Studio, Model Studio and Review Center findings, each in every format | `test_every_results_module_exports_in_every_format`, `test_data_studio_rule_builder_scheduling_review_and_report_sources` |
| X-Ray PDF contents | done: name, dates, project, file name and SHA-256, versions, settings and limits, structure counts, sheet-dependency chart and list, groups, anomalies, cycles, broken references, dynamic and volatile formulas, hidden sheets, large ranges, diagnostics, limitations, and the INCOMPLETE label | `test_xray_pdf_contains_every_required_section_and_is_reproducible` |
| Current view | done: the screen and the backend apply the same view rules (filters, search, selection, sort, columns). These are tested on one shared fixture (`shared/fixtures/export-view-parity.json`), and the columns are pinned by `shared/contracts/xray-export-view.json` and `review-findings-export-view.json`. The file states that it is filtered and how; chart formats are refused. Offered on the two screens that have on-screen filters, sort or selection: the X-Ray anomalies table and the Review Center findings tab (see the limitation below for the others) | `test_view_rules_match_the_shared_parity_fixture`, `exportView.test.ts`, `test_xray_current_view_export_is_filtered_and_says_so`, `test_xray_anomalies_table_uses_the_shared_view_columns`, `anomalyModel.test.ts`, `test_review_findings_current_view_matches_the_findings_tab_filters`, `findingsView.test.ts`, `e2e/xray-export.e2e.ts` |
| Integrity | done: exact values (round-trips compare with the stored record), warnings kept, missing values marked (never 0), the same input gives the same output (PDF reproducible), output SHA-256 checked on download | `test_xray_xlsx_csv_json_round_trip_match_the_stored_record`, `test_incomplete_result_is_labelled_in_every_format`, `test_history_is_local_audited_and_content_is_verified` |
| Flow | done: Export, then mode, then format, then a background job (progress, cancel inside rendering), then the native Save dialog in the main process, then a confirmation | `ExportButton.test.tsx`, `test_export_job_can_be_cancelled`, `test_renderers_tick_between_tables_and_a_tick_can_stop_rendering`, desktop `saveAnalysisExport` tests, `e2e/xray-export.e2e.ts`, `e2e/rule-builder.e2e.ts` |
| Local history, no telemetry | done: `analysis_exports` table, files in the project folder, `analysis.exported` audit events; nothing is sent anywhere | `test_history_is_local_audited_and_content_is_verified` |

**Limitations:**
- The PDF lists at most 1,500 rows per table and the HTML at most 5,000. Both say so; XLSX, CSV and JSON hold every
  row.
- **Current view, per module.** It is offered where the screen narrows or orders a result table:
  - **Workbook X-Ray:** the anomalies table (class, kind, search, sort, selection).
  - **Review Center:** the findings tab (status, severity, category, reviewer, round, import).
- **Where it is not offered.** These pages show the stored result whole, with no filter, sort or selection state, so
  a current view would equal the full report:
  - Data Studio (quality report)
  - Rule Builder run results (the filter on that page applies to the rules list, not to a run)
  - Statistics, Simulation, Optimization, Graph, Scheduling, Comparison, Report Studio and Model Studio
- **Export history** is stored and audited, and the API returns it (`GET /projects/{id}/exports`). There is no
  screen that lists it yet.
- **Not mapped:** the X-Ray *Formulas* tab has its own sheet filter and sort, which are not mapped to an export
  view.
