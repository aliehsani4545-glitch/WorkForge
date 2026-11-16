"""Engine-output fixtures for review package tests."""

from __future__ import annotations

from datetime import UTC, datetime

from app.engines.review_protocol.package_builder import PackageContext
from app.models.data_quality import DataQualityReport, DuplicateReport, QualityFinding
from app.models.files import Diagnostic, DiagnosticLevel, FileFormat, FileInspection, WorkbookMetadata
from app.models.reviews import ExportMode, MethodDescriptor
from app.models.xray import (
    BrokenReference,
    DependencyCycle,
    DependencyGraphSummary,
    FormulaCell,
    FormulaInconsistency,
    SheetSummary,
    WorkbookXRay,
)

SHA = "a" * 64
SECRET_NAME = "Zlatan Ibrahimovic"
SECRET_NAME_2 = "Greta Thunberg"


def formula(cell: str, row: int, f: str, norm: str) -> FormulaCell:
    return FormulaCell(sheet="Personschema", cell=cell, row=row, column=7, formula=f, normalized=norm,
                       references=[], functions=["SUM"], is_volatile=False, has_dynamic_reference=False,
                       has_error_literal=False)


def xray() -> WorkbookXRay:
    formulas = [formula(f"G{r}", r, f"=SUM(B{r}:F{r})", "=SUM(RC[-5]:RC[-1])") for r in range(4, 24)]
    formulas.append(formula("G24", 24, "=SUM(B24:E24)", "=SUM(RC[-5]:RC[-2])"))
    return WorkbookXRay(
        file_name="schedule.xlsx", sha256=SHA,
        sheets=[SheetSummary(name="Personschema", state="visible", dimensions="A1:G24", formula_count=21,
                             constant_cell_count=100, outgoing_reference_count=0, incoming_reference_count=0),
                SheetSummary(name="Other", state="hidden", dimensions="A1:B2", formula_count=0,
                             constant_cell_count=2, outgoing_reference_count=0, incoming_reference_count=0)],
        formula_count=21, formulas=formulas, formulas_truncated=False, groups=[],
        inconsistencies=[FormulaInconsistency(
            sheet="Personschema", cell="G24", formula="=SUM(B24:E24)", normalized="=SUM(RC[-5]:RC[-2])",
            expected_normalized="=SUM(RC[-5]:RC[-1])", expected_example_cell="G23",
            expected_example_formula="=SUM(B23:F23)", direction="column", region="G4:G24",
            matching_neighbors=20, differing_neighbors=1, explanation="differs")],
        sheet_edges=[],
        dependency_graph=DependencyGraphSummary(node_count=10, edge_count=9, formula_nodes=21, range_nodes=0,
                                                complete=True),
        cycles=[DependencyCycle(cells=["Personschema!A1", "Personschema!A2", "Personschema!A1"])],
        cycles_truncated=False,
        broken_references=[BrokenReference(sheet="Personschema", cell="H1", formula="=#REF!+1",
                                           reason="ref_error", detail="#REF! literal")],
        named_ranges=[], volatile_cell_count=0, dynamic_reference_cells=[], function_usage={"SUM": 21},
        diagnostics=[Diagnostic(level=DiagnosticLevel.warning, code="hidden_sheet_referenced", message="hidden")],
        elapsed_ms=1.0)


def inspection() -> FileInspection:
    return FileInspection(
        format=FileFormat.xlsx, file_name="schedule.xlsx", size_bytes=1234, sha256=SHA, tables=[],
        workbook=WorkbookMetadata(sheet_names=["Personschema", "Other"], hidden_sheets=["Other"],
                                  very_hidden_sheets=[], defined_names=[], formula_cell_count=21,
                                  formulas_without_cached_value=0, has_macros=True, external_link_count=0,
                                  merged_cell_range_count=0, data_validation_count=0, conditional_format_count=0,
                                  properties={"creator": SECRET_NAME_2}),
        diagnostics=[Diagnostic(level=DiagnosticLevel.warning, code="macros_present", message="Macros present"),
                     Diagnostic(level=DiagnosticLevel.warning, code="header_repaired", message="Header repaired"),
                     Diagnostic(level=DiagnosticLevel.info, code="formula_values_cached", message="cached")],
        elapsed_ms=1.0)


def dq_report() -> DataQualityReport:
    return DataQualityReport(
        table_id="sheet:Personschema", row_count=3, column_count=2, columns=[], missing_patterns=[],
        complete_row_count=3,
        duplicates=DuplicateReport(key_columns=[], duplicate_row_count=0, group_count=0, groups=[],
                                   groups_truncated=False),
        outliers=[], correlations=[], category_variants=[],
        findings=[
            QualityFinding(finding_id="DQ-variants-Name", category="category_inconsistency", severity="low",
                           finding_class="heuristic", columns=["Name"],
                           claim=f"Values '{SECRET_NAME}' and '{SECRET_NAME.lower()}' differ only by case.",
                           method="casefold + whitespace normalisation",
                           evidence={"variants": [SECRET_NAME, SECRET_NAME.lower()], "group_count": 1}),
            QualityFinding(finding_id="DQ-missing-Hours", category="missing_values", severity="medium",
                           finding_class="confirmed", columns=["Hours"], claim="1 of 3 values missing in Hours.",
                           method="null count", evidence={"null_count": 1, "rows": [2]}),
        ],
        thresholds={}, diagnostics=[], elapsed_ms=1.0)


def rule_results() -> list[dict]:
    return [
        {"rule_id": "rul_0001", "rule_version": 1, "rule_name": "Max 40 hours", "constraint": "hard",
         "severity": "high", "status": "violated", "evaluated_count": 3, "violation_count": 1, "penalty": 0.0,
         "violations": [{"row_index": 1, "group": None, "values": {"Name": SECRET_NAME, "Hours": 50}}],
         "violations_truncated": False, "explanation": "Hours must be <= 40", "error": None, "elapsed_ms": 1.0,
         "source_id": "SRC-1", "table_id": "sheet:Personschema"},
        {"rule_id": "rul_0002", "rule_version": 1, "rule_name": "Prefer weekdays", "constraint": "soft",
         "severity": "low", "status": "violated", "evaluated_count": 3, "violation_count": 2, "penalty": 2.0,
         "violations": [], "violations_truncated": False, "explanation": "weekday", "error": None,
         "elapsed_ms": 1.0},
        {"rule_id": "rul_0003", "rule_version": 1, "rule_name": "OK", "constraint": "hard", "severity": "low",
         "status": "passed", "evaluated_count": 3, "violation_count": 0, "penalty": 0.0, "violations": [],
         "violations_truncated": False, "explanation": "ok", "error": None, "elapsed_ms": 1.0},
    ]


METHODS = [
    MethodDescriptor(method_id="formula_pattern_comparison", version="1.0", title="Formula pattern comparison",
                     description="Compare a cell's formula with its row/column run.",
                     parameters_schema={"type": "object", "properties": {"sheet": {"type": "string"},
                                                                          "cell": {"type": "string"}}},
                     applicable_categories=["formula_anomaly"], status="available"),
    MethodDescriptor(method_id="duplicate_check", version="1.0", title="Duplicate | check",
                     description="d", parameters_schema={"type": "object", "properties": {"columns": {}}},
                     status="planned"),
]


def context(mode: ExportMode, **kw) -> PackageContext:
    base = dict(
        review_id="REV-2026-0001", project_id="prj_0123456789abcdef", project_name="Schedule | Q4",
        round=1, created_at=datetime(2026, 11, 16, 12, 0, tzinfo=UTC), workforge_version="0.6.0", mode=mode,
        sources=[{"source_id": "SRC-1", "file_name": "schedule.xlsx", "extension": ".xlsx", "size_bytes": 1234,
                  "sha256": SHA}],
        inspections={"SRC-1": inspection()}, xrays={"SRC-1": xray()},
        quality_reports=[("SRC-1", dq_report())], rule_results=rule_results(),
        data_extracts=[{"source_id": "SRC-1", "table_id": "sheet:Personschema", "columns": ["Name", "Hours"],
                        "rows": [[SECRET_NAME, 38], [SECRET_NAME_2, 50], [SECRET_NAME, None]],
                        "row_count_total": 3, "truncated": False}],
        questions=["Is G24 intended | different?"], methods=METHODS,
        included=["Formula inventory"], excluded=["Raw cell values outside extracts"],
    )
    if mode == ExportMode.selected_worksheets:
        base["include_sheets"] = ["Personschema"]
    if mode == ExportMode.selected_tables:
        base["include_tables"] = ["sheet:Personschema"]
    base.update(kw)
    return PackageContext(**base)
