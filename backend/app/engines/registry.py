"""Module registry: the single source of truth for engine availability.

The status must reflect reality. An engine is ``available`` only when its
documented capabilities are implemented and tested. ``capabilities`` lists
only what is actually implemented.
"""

from __future__ import annotations

from app.models.common import EngineInfo, EngineStatus

_P = EngineStatus.planned

ENGINES: list[EngineInfo] = [
    EngineInfo(id="file_intelligence", number=1, name="File Intelligence", phase=2,
               status=EngineStatus.available,
               description="Import and inspect XLSX, CSV, JSON and Parquet files.",
               capabilities=["inspect_xlsx", "inspect_xlsm", "inspect_csv", "inspect_tsv",
                             "inspect_json", "inspect_json_lines", "inspect_parquet",
                             "column_type_inference", "column_profiling", "duplicate_row_detection",
                             "preview_rows", "workbook_metadata", "excel_table_detection",
                             "heuristic_header_detection", "macro_detection", "sha256_fingerprint",
                             "project_file_attachment", "inspection_history"]),
    EngineInfo(id="data_intelligence", number=2, name="Data Intelligence", phase=4,
               status=EngineStatus.available,
               description="Profiling, missing values, duplicates, outliers and data quality.",
               capabilities=["table_listing", "column_profiling", "numeric_summaries", "histograms",
                             "missing_value_analysis", "missingness_patterns", "duplicate_detection",
                             "key_duplicate_detection", "outlier_detection_iqr", "outlier_detection_mad",
                             "correlation_pearson", "correlation_spearman", "category_variant_detection",
                             "quality_findings", "quality_history", "dataset_comparison", "schema_diff",
                             "drift_ks_test", "drift_chi2_test", "drift_psi"]),
    EngineInfo(id="workbook_xray", number=3, name="Workbook X-Ray", phase=3,
               status=EngineStatus.available,
               description="Workbook structure, formula inventory and dependency analysis.",
               capabilities=["analyze_xlsx", "analyze_xlsm", "formula_inventory", "reference_extraction",
                             "formula_normalization", "formula_groups", "inconsistency_detection",
                             "formula_pattern_comparison", "sheet_dependencies", "broken_reference_detection",
                             "named_range_checks", "dependency_graph", "cycle_detection",
                             "volatile_function_detection", "dynamic_reference_detection",
                             "function_usage", "workbook_formula_diff", "xray_history"]),
    EngineInfo(id="rule_engine", number=4, name="Rule Engine", phase=5,
               status=EngineStatus.available,
               description="Structured validation rules with hard and soft constraints.",
               capabilities=["row_rules", "aggregate_rules", "unique_rules", "reference_rules",
                             "hard_constraints", "soft_constraints", "rule_validation", "rule_explanation",
                             "rule_templates", "rule_versioning", "rule_runs", "run_history",
                             "data_fingerprints"]),
    EngineInfo(id="statistics", number=5, name="Statistical Intelligence", phase=7, status=_P,
               description="Descriptive statistics, tests, regression and time series."),
    EngineInfo(id="simulation", number=6, name="Simulation Lab", phase=8, status=_P,
               description="What-if, Monte Carlo and scenario comparison with fixed seeds."),
    EngineInfo(id="optimization", number=7, name="Optimization Engine", phase=9, status=_P,
               description="Linear, integer and constraint optimization using OR-Tools CP-SAT."),
    EngineInfo(id="graph_intelligence", number=8, name="Graph Intelligence", phase=7, status=_P,
               description="Dependency graphs, paths, centrality and cycles using NetworkX."),
    EngineInfo(id="scheduling", number=9, name="Time & Scheduling Intelligence", phase=10,
               status=EngineStatus.available,
               description="Shifts, availability, conflicts, fair schedule optimisation and schedule validation.",
               capabilities=["shift_modelling", "availability_and_absences", "qualifications", "demand_rules",
                             "minimum_rest", "max_consecutive_days", "shift_limits", "protected_assignments",
                             "cp_sat_optimisation", "capacity_proportional_fairness", "weekend_balance",
                             "tag_balance", "historical_load", "preferences", "baseline_stability",
                             "deterministic_solve", "honest_solve_status", "feasibility_prechecks",
                             "infeasibility_explanation", "independent_schedule_validation", "scenarios",
                             "resilience_analysis", "risk_register", "scheduling_models", "run_history"]),
    EngineInfo(id="comparison", number=10, name="Comparison Intelligence", phase=10, status=_P,
               description="File, sheet, cell, dataset and scenario comparison."),
    EngineInfo(id="reporting", number=11, name="Report Studio", phase=11, status=_P,
               description="XLSX, CSV, PDF, JSON and HTML reports with methodology."),
    EngineInfo(id="model_studio", number=12, name="Model Studio", phase=11, status=_P,
               description="Reusable multi-engine analytical workflows."),
    EngineInfo(id="review_protocol", number=13, name="WorkForge Review Protocol", phase=6,
               status=EngineStatus.partial,
               description="File-based exchange of review packages with external reviewers.",
               capabilities=["method_catalogue", "export_preview", "review_package_export", "export_modes",
                             "export_json", "export_markdown", "export_zip", "anonymized_export",
                             "export_history", "export_download", "review_rounds", "review_import",
                             "zip_review_import", "markdown_review_import", "import_validation",
                             "project_mismatch_check", "findings", "verification_jobs", "user_decisions",
                             "status_override", "verification_response_export", "review_history",
                             "internal_findings"]),
    EngineInfo(id="cross_validation", number=14, name="Cross-Validation Engine", phase=6,
               status=EngineStatus.available,
               description="Deterministic verification of external reviewer claims.",
               capabilities=["formula_pattern_comparison", "workload_distribution", "interval_overlap",
                             "duplicate_records", "missing_values", "outlier_presence", "rule_check",
                             "cell_value_check", "method_selection", "parameter_validation",
                             "append_only_verification_records", "source_hash_tracking"]),
]


def list_engines() -> list[EngineInfo]:
    return list(ENGINES)
