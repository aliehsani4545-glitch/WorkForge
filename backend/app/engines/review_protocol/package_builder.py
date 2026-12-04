"""Build a WRP ``review_package`` from WorkForge engine outputs.

Pure function: no storage, no network. The returned dict is validated against
``review_package.schema.json``; a validation failure is a WorkForge bug and
raises ``PackageBuildError``.

Export modes and what each includes:

============================ ========= ========== ========= ============ =============
mode                         sources   structure  formulas  rules        data_extracts
============================ ========= ========== ========= ============ =============
full_file                    yes       yes        yes       yes          yes
selected_worksheets          yes       yes        sheets*   yes          yes
selected_tables              yes       yes        yes       yes          tables*
anonymized                   yes       yes        yes       yes          pseudonymised
metadata_only                yes       yes        yes       yes          no
findings_only                yes       no         no        no           no
============================ ========= ========== ========= ============ =============

(*) filtered to ``include_sheets`` / ``include_tables`` when given.

Row-level values in finding evidence (data-quality evidence dicts, rule
violation values) are included only in ``full_file``, ``selected_worksheets``
and ``selected_tables``. In the other modes only numeric aggregates are kept.
Whenever ``anonymize_columns`` is set (any data mode), data-quality claims
and evidence about anonymised columns are replaced by a neutral statement
(engine claims can quote values), and rule-violation values of those columns
are pseudonymised with the same key as the extracts. ``anonymized`` mode
refuses to export rows when no anonymised column matches
(``anonymization_not_applied``); the selected modes require a non-empty
selection (``selection_required``).
Inspection previews, sample values and document properties (author etc.)
are never exported.

Finding-class mapping (documented contract):

* X-Ray formula inconsistency -> ``potential_problem``
* X-Ray broken reference, invalid named range, dependency cycle -> ``confirmed``
* File Intelligence / X-Ray diagnostics (warning and error only; info skipped):
  ``error`` -> ``confirmed``; ``warning`` -> ``heuristic`` for detection-based
  codes (``HEURISTIC_DIAGNOSTIC_CODES``), otherwise ``confirmed`` (a stated fact
  about the file, e.g. ``macros_present``).
* Data-quality findings keep their class (confirmed / potential_problem / heuristic).
* Rule violations: hard -> ``confirmed``, soft -> ``potential_problem``.
* Scheduling (see ``scheduling_findings``): hard-rule violations, coverage shortfalls and infeasibility
  conflicts -> ``confirmed``; run risks ``existing_defect`` -> ``confirmed``, ``potential_risk`` ->
  ``potential_problem``; change-impact risks -> ``potential_problem``. Employee names are never exported.

Anonymisation is applied by the builder itself when ``anonymize_columns`` is
set, with a per-export random key (or ``anonymize_key`` for tests) that is never
written into the package.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.errors import ValidationFailed, WorkForgeError
from app.engines.review_protocol import schemas
from app.engines.review_protocol.result_sections import (ResultEvidence, add_result_findings,
                                                         optimization_section, results_section, scrubber)
from app.engines.review_protocol.reviewer_instructions import build_reviewer_instructions
from app.engines.review_protocol.scheduling_findings import (LIMITATION as SCHEDULING_LIMITATION,
                                                             METHODOLOGY as SCHEDULING_METHODOLOGY,
                                                             ScheduleEvidence, package_scrubber, schedule_findings,
                                                             scheduling_section, scrub_tree)
from app.models.data_quality import DataQualityReport
from app.models.files import Diagnostic, FileInspection
from app.models.reviews import ExportMode, MethodDescriptor
from app.models.xray import WorkbookXRay

RESPONSE_SCHEMA_FILE = "schemas/review_response.schema.json"
RESPONSE_EXAMPLE_FILE = "schemas/review_response.example.json"
MAX_FORMULAS = 200_000
MAX_FINDINGS = 50_000
MAX_EVIDENCE = 100
MAX_VIOLATION_EXAMPLES = 20

DATA_MODES = frozenset({ExportMode.full_file, ExportMode.selected_worksheets,
                        ExportMode.selected_tables, ExportMode.anonymized})
RAW_VALUE_MODES = frozenset({ExportMode.full_file, ExportMode.selected_worksheets, ExportMode.selected_tables})
HEURISTIC_DIAGNOSTIC_CODES = frozenset({
    "decimal_comma_suspected", "delimiter_fallback", "encoding_fallback", "header_repaired",
    "rows_above_header", "numeric_text", "schema_inference_failed", "hidden_sheet_referenced",
    "dynamic_references",
})
_SKIP_DIAGNOSTICS = frozenset({"circular_references", "formulas_truncated", "static_analysis_only"})
_SEVERITIES = ("critical", "high", "medium", "low", "info")
_ID_SAFE = re.compile(r"[^A-Za-z0-9_.:\-]")

ANONYMIZATION_METHOD = "HMAC-SHA256 pseudonyms 'ANON-<10 hex>' with a random per-export key that is not exported"
ANONYMIZATION_LIMITS = (
    "Pseudonymisation replaces the values of the selected columns only. Equal values receive equal pseudonyms "
    "within this export, so frequencies, joins and patterns remain visible and could allow re-identification "
    "in combination with other columns. Empty values stay empty. Column names, sheet names, file names, "
    "formula text and free text in other columns or in engine-generated finding text may still contain "
    "identifiers. Anonymisation does not guarantee privacy."
)


class PackageBuildError(WorkForgeError):
    status_code = 500
    code = "package_invalid"


@dataclass
class PackageContext:
    review_id: str
    project_id: str
    project_name: str | None
    round: int
    created_at: datetime | str
    workforge_version: str
    mode: ExportMode
    sources: list[dict[str, Any]]
    inspections: dict[str, FileInspection] = field(default_factory=dict)
    xrays: dict[str, WorkbookXRay] = field(default_factory=dict)
    quality_reports: list[tuple[str, DataQualityReport]] = field(default_factory=list)
    rule_results: list[dict[str, Any]] = field(default_factory=list)
    data_extracts: list[dict[str, Any]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    methods: list[MethodDescriptor] = field(default_factory=list)
    included: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    include_sheets: list[str] = field(default_factory=list)
    include_tables: list[str] = field(default_factory=list)
    anonymize_columns: list[str] = field(default_factory=list)
    anonymize_key: bytes | None = None
    schedules: list[ScheduleEvidence] = field(default_factory=list)
    results: list[ResultEvidence] = field(default_factory=list)
    case: dict[str, Any] | None = None  # the pinned case version, already in the package's ``case`` shape
    optimization_models: list[dict[str, Any]] = field(default_factory=list)
    anonymize_values: dict[str, list[Any]] = field(default_factory=dict)  # column -> distinct raw values
    name_pairs: list[tuple[str, str]] = field(default_factory=list)  # employee name -> employee id
    anonymize_values_truncated: bool = False


# ---------------------------------------------------------------- helpers
def iso(ts: datetime | str) -> str:
    if isinstance(ts, str):
        return ts
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _clip(text: Any, limit: int) -> str:
    s = text if isinstance(text, str) else str(text)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def make_finding_id(prefix: str, *parts: Any) -> str:
    """Deterministic identifier matching the WRP identifier pattern (max 128 chars)."""
    raw = "\x1f".join(str(p) for p in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    readable = "-".join(_ID_SAFE.sub("_", str(p)) for p in parts)
    readable = readable[: 128 - len(prefix) - 10]
    return f"{prefix}-{readable}-{digest}" if readable else f"{prefix}-{digest}"


def _drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _pseudonym(value: Any, key: bytes) -> str:
    canonical = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return "ANON-" + hmac.new(key, f"{type(value).__name__}:{canonical}".encode(), hashlib.sha256).hexdigest()[:10]


def anonymize_extract(rows: list[Any], columns: Iterable[str], key: bytes, *,
                      header: list[str] | None = None) -> list[Any]:
    """Replace values of ``columns`` with HMAC-SHA256 pseudonyms ``ANON-<first 10 hex>``.

    ``rows`` are dicts (keyed by column) or lists aligned with ``header``. Pseudonyms are
    stable for a given key; use a fresh random key per export and never store it in the
    package. ``None`` stays ``None``. Free text in other columns, and anywhere else in
    the package, may still contain identifiers: this is pseudonymisation, not a privacy
    guarantee.
    """
    targets = set(columns)
    if not targets:
        return [r.copy() if isinstance(r, (dict, list)) else r for r in rows]
    positions: list[int] = []
    if header is not None:
        positions = [i for i, name in enumerate(header) if name in targets]
    out: list[Any] = []
    for row in rows:
        if isinstance(row, dict):
            out.append({k: (_pseudonym(v, key) if k in targets and v is not None else v) for k, v in row.items()})
        elif isinstance(row, (list, tuple)):
            if header is None:
                raise ValueError("header is required for list rows")
            new = list(row)
            for i in positions:
                if i < len(new) and new[i] is not None:
                    new[i] = _pseudonym(new[i], key)
            out.append(new)
        else:
            raise ValueError("rows must be dicts or lists")
    return out


def _numeric_only(evidence: Any) -> dict[str, Any]:
    if not isinstance(evidence, dict):
        return {}
    return {k: v for k, v in evidence.items()
            if isinstance(v, (int, float, bool)) and not (isinstance(v, float) and v != v)
            and v not in (float("inf"), float("-inf"))}


class _Findings:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.ids: set[str] = set()

    def add(self, *, finding_id: str, engine: str, category: str, severity: str, finding_class: str,
            claim: str, evidence: list[Any], method: str | None = None,
            location: dict[str, Any] | None = None) -> None:
        fid = finding_id
        n = 2
        while fid in self.ids:
            fid = f"{finding_id[:120]}-{n}"
            n += 1
        self.ids.add(fid)
        self.items.append(_drop_none({
            "finding_id": fid,
            "engine": engine,
            "category": _clip(category, 64),
            "severity": severity if severity in _SEVERITIES else "medium",
            "finding_class": finding_class,
            "location": _clean_location(location) if location else None,
            "claim": _clip(claim, 5000),
            "evidence": [_clip_evidence(e) for e in evidence[:MAX_EVIDENCE]],
            "method": _clip(method, 500) if method else None,
        }))


def _clip_evidence(item: Any) -> Any:
    if isinstance(item, str):
        return _clip(item, 5000)
    if isinstance(item, dict) and isinstance(item.get("description"), str):
        return {**item, "description": _clip(item["description"], 5000)}
    return item


_LOC_LIMITS = {"file": 260, "sheet": 255, "cell": 32, "range": 64, "table": 255, "column": 255,
               "rule_id": 128, "description": 1000}


def _clean_location(loc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in loc.items():
        if v is None:
            continue
        if k in _LOC_LIMITS and isinstance(v, str):
            out[k] = _clip(v, _LOC_LIMITS[k])
        elif k == "row" and isinstance(v, int) and v >= 0:
            out[k] = v
        elif k in ("source_id", "sha256"):
            out[k] = v
    return out


# ---------------------------------------------------------------- engine -> findings
def _diag_findings(f: _Findings, engine: str, source_id: str, file_name: str,
                   diagnostics: list[Diagnostic], mode: ExportMode) -> None:
    for d in diagnostics:
        if d.level.value == "info" or d.code in _SKIP_DIAGNOSTICS:
            continue
        if d.level.value == "error":
            cls, sev = "confirmed", "high"
        else:
            cls = "heuristic" if d.code in HEURISTIC_DIAGNOSTIC_CODES else "confirmed"
            sev = "medium" if d.code == "macros_present" else "low"
        loc = {"source_id": source_id, "file": file_name}
        if d.location:
            for k in ("sheet", "cell", "range", "table", "column"):
                if isinstance(d.location.get(k), str):
                    loc[k] = d.location[k]
        f.add(finding_id=make_finding_id(f"WF-{'FI' if engine == 'file_intelligence' else 'XR'}-DIAG",
                                         source_id, d.code, json.dumps(d.location, sort_keys=True, default=str)),
              engine=engine, category=d.code, severity=sev, finding_class=cls, claim=d.message,
              evidence=[f"Diagnostic code '{d.code}' (level {d.level.value}) reported by {engine}."],
              method=f"{engine} diagnostic", location=loc)


def _xray_findings(f: _Findings, source_id: str, xr: WorkbookXRay, mode: ExportMode,
                   sheets: set[str] | None) -> None:
    show_formulas = mode != ExportMode.findings_only

    def keep(sheet: str) -> bool:
        return sheets is None or sheet in sheets

    for inc in xr.inconsistencies:
        if not keep(inc.sheet):
            continue
        evidence: list[Any] = [{
            "description": f"{inc.matching_neighbors} neighbouring formula cells in the same {inc.direction} "
                           f"({inc.region}) share a different pattern; {inc.differing_neighbors} differ.",
            "location": _clean_location({"sheet": inc.sheet, "range": inc.region}),
        }]
        if show_formulas:
            evidence.append({"description": "Formula in the flagged cell",
                             "location": _clean_location({"sheet": inc.sheet, "cell": inc.cell}),
                             "value": _clip(inc.formula, 4000)})
            evidence.append({"description": "Example formula of the expected pattern",
                             "location": _clean_location({"sheet": inc.sheet, "cell": inc.expected_example_cell}),
                             "value": _clip(inc.expected_example_formula, 4000)})
        f.add(finding_id=make_finding_id("WF-XR-INC", source_id, inc.sheet, inc.cell),
              engine="workbook_xray", category="formula_inconsistency", severity="medium",
              finding_class="potential_problem",
              claim=f"The formula in {inc.sheet}!{inc.cell} differs from the pattern shared by "
                    f"{inc.matching_neighbors} neighbouring formula cells in the same {inc.direction} "
                    f"({inc.region}). This is a potential problem, not proof of an error.",
              evidence=evidence,
              method="Workbook X-Ray static formula pattern comparison (R1C1-normalised formulas, majority of run)",
              location={"source_id": source_id, "file": xr.file_name, "sheet": inc.sheet, "cell": inc.cell,
                        "range": inc.region})

    for br in xr.broken_references:
        if not keep(br.sheet):
            continue
        evidence = [f"Reason: {br.reason}. {br.detail}"]
        if show_formulas:
            evidence.append({"description": "Formula containing the reference",
                             "location": _clean_location({"sheet": br.sheet, "cell": br.cell}),
                             "value": _clip(br.formula, 4000)})
        sev = "low" if br.reason == "external_reference" else "high"
        f.add(finding_id=make_finding_id("WF-XR-REF", source_id, br.sheet, br.cell, br.reason),
              engine="workbook_xray", category="broken_reference" if br.reason != "external_reference"
              else "external_reference", severity=sev, finding_class="confirmed",
              claim=f"The formula in {br.sheet}!{br.cell} has a reference problem ({br.reason}): {br.detail}",
              evidence=evidence, method="Workbook X-Ray static reference resolution",
              location={"source_id": source_id, "file": xr.file_name, "sheet": br.sheet, "cell": br.cell})

    for cyc in xr.cycles:
        cells = cyc.cells
        first = cells[0] if cells else ""
        sheet, _, cell = first.rpartition("!")
        sheet = sheet.strip("'")
        if sheet and not keep(sheet):
            continue
        shown = " -> ".join(cells[:50]) + (" -> ..." if len(cells) > 50 else "")
        f.add(finding_id=make_finding_id("WF-XR-CYC", source_id, *cells[:20]),
              engine="workbook_xray", category="circular_reference", severity="high", finding_class="confirmed",
              claim=f"Static dependency analysis found a circular reference through {len(cells)} cell(s): {shown}",
              evidence=[{"description": "Cells forming the cycle, in order", "value": cells[:200]}],
              method="Workbook X-Ray cycle detection on the static dependency graph",
              location={"source_id": source_id, "file": xr.file_name, "sheet": sheet or None, "cell": cell or None})

    for nr in xr.named_ranges:
        if nr.valid:
            continue
        f.add(finding_id=make_finding_id("WF-XR-NAME", source_id, nr.scope or "", nr.name),
              engine="workbook_xray", category="broken_named_range", severity="medium", finding_class="confirmed",
              claim=f"The defined name '{nr.name}' is invalid ({nr.reason or 'unknown reason'}); "
                    f"{nr.referenced_by_count} formula cell(s) refer to it.",
              evidence=[{"description": "Defined name value as stored", "value": _clip(nr.value, 4000)}]
              if show_formulas else [f"Referenced by {nr.referenced_by_count} formula cell(s)."],
              method="Workbook X-Ray named range validation",
              location={"source_id": source_id, "file": xr.file_name, "sheet": nr.scope})

    _diag_findings(f, "workbook_xray", source_id, xr.file_name, xr.diagnostics, mode)


def _dq_findings(f: _Findings, source_id: str, file_name: str, report: DataQualityReport,
                 mode: ExportMode, anon_cols: set[str]) -> None:
    for q in report.findings:
        touches_anon = bool(anon_cols & set(q.columns))
        if touches_anon:
            claim = (f"Data quality finding of category '{q.category}' on anonymised column(s) "
                     f"{', '.join(sorted(set(q.columns) & anon_cols))}; details withheld to preserve anonymisation.")
        else:
            claim = q.claim
        evidence: list[Any] = [f"Columns: {', '.join(q.columns)}" if q.columns else "Table-level finding"]
        if mode in RAW_VALUE_MODES and not touches_anon:
            if q.evidence:
                evidence.append({"description": "Engine evidence", "value": q.evidence})
        else:
            agg = {} if touches_anon else _numeric_only(q.evidence)
            if agg:
                evidence.append({"description": "Numeric aggregates from the engine evidence (row-level values "
                                                "excluded by the export mode)", "value": agg})
        loc = {"source_id": source_id, "file": file_name, "table": report.table_id,
               "column": q.columns[0] if len(q.columns) == 1 else None}
        f.add(finding_id=make_finding_id("WF-DQ", source_id, report.table_id, q.finding_id),
              engine="data_intelligence", category=q.category, severity=q.severity, finding_class=q.finding_class,
              claim=claim, evidence=evidence, method=q.method, location=loc)


def _rule_findings(f: _Findings, results: list[dict[str, Any]], mode: ExportMode,
                   anon_cols: set[str], key: bytes) -> None:
    for r in results:
        if r.get("status") != "violated":
            continue
        hard = r.get("constraint") == "hard"
        rule_id = str(r.get("rule_id", "unknown"))
        evidence: list[Any] = []
        if r.get("explanation"):
            evidence.append(_clip(f"Rule definition: {r['explanation']}", 5000))
        for v in (r.get("violations") or [])[:MAX_VIOLATION_EXAMPLES]:
            if not isinstance(v, dict):
                continue
            row = v.get("row_index")
            item: dict[str, Any] = {"description": f"Violation at data row {row}" if row is not None
                                    else "Group-level violation"}
            if isinstance(row, int) and row >= 0:
                item["location"] = {"row": row}
            if mode in RAW_VALUE_MODES:
                values = v.get("values")
                group = v.get("group")
                if anon_cols:
                    values = anonymize_extract([values], anon_cols, key)[0] if isinstance(values, dict) else None
                    group = anonymize_extract([group], anon_cols, key)[0] if isinstance(group, dict) else None
                item["value"] = {"values": values, **({"group": group} if group else {})}
            evidence.append(item)
        f.add(finding_id=make_finding_id("WF-RULE", rule_id),
              engine="rule_engine", category="rule_violation", severity=str(r.get("severity", "medium")),
              finding_class="confirmed" if hard else "potential_problem",
              claim=f"Rule '{r.get('rule_name', rule_id)}' ({'hard' if hard else 'soft'} constraint) is violated by "
                    f"{r.get('violation_count', 0)} of {r.get('evaluated_count', 0)} evaluated rows or groups.",
              evidence=evidence, method="Rule Engine deterministic evaluation of the rule expression tree",
              location={"rule_id": rule_id, "source_id": r.get("source_id"), "table": r.get("table_id")})


# ---------------------------------------------------------------- sections
def _sources(ctx: PackageContext) -> list[dict[str, Any]]:
    out = []
    for s in ctx.sources:
        entry = {k: s[k] for k in ("source_id", "file_name", "extension", "size_bytes", "sha256")}
        sheets = s.get("sheets")
        if sheets is None and s["source_id"] in ctx.xrays:
            sheets = [{"name": sh.name, "state": sh.state, "dimensions": sh.dimensions}
                      for sh in ctx.xrays[s["source_id"]].sheets]
        if sheets:
            entry["sheets"] = [_drop_none({k: sh.get(k) for k in ("name", "state", "dimensions", "max_row",
                                                                   "max_column")}) for sh in sheets]
        out.append(entry)
    return out


def _workbook_structure(ctx: PackageContext) -> dict[str, Any]:
    books = []
    for sid, xr in sorted(ctx.xrays.items()):
        book: dict[str, Any] = {
            "source_id": sid, "file_name": xr.file_name, "engine_version": xr.engine_version,
            "formula_count": xr.formula_count, "formulas_truncated": xr.formulas_truncated,
            "sheets": [s.model_dump(mode="json") for s in xr.sheets],
            "sheet_edges": [e.model_dump(mode="json") for e in xr.sheet_edges],
            "formula_groups": len(xr.groups),
            "inconsistency_count": len(xr.inconsistencies),
            "cycle_count": len(xr.cycles), "broken_reference_count": len(xr.broken_references),
            "dependency_graph": xr.dependency_graph.model_dump(mode="json"),
            "named_ranges": [n.model_dump(mode="json") for n in xr.named_ranges],
            "volatile_cell_count": xr.volatile_cell_count,
            "dynamic_reference_cell_count": len(xr.dynamic_reference_cells),
            "function_usage": dict(sorted(xr.function_usage.items())),
        }
        books.append(book)
    for sid, ins in sorted(ctx.inspections.items()):
        if ins.workbook is None:
            continue
        wb = ins.workbook
        meta = {"sheet_names": wb.sheet_names, "hidden_sheets": wb.hidden_sheets,
                "very_hidden_sheets": wb.very_hidden_sheets, "defined_name_count": len(wb.defined_names),
                "formula_cell_count": wb.formula_cell_count,
                "formulas_without_cached_value": wb.formulas_without_cached_value,
                "has_macros": wb.has_macros, "external_link_count": wb.external_link_count,
                "merged_cell_range_count": wb.merged_cell_range_count,
                "data_validation_count": wb.data_validation_count,
                "conditional_format_count": wb.conditional_format_count}
        target = next((b for b in books if b["source_id"] == sid), None)
        if target is None:
            books.append({"source_id": sid, "file_name": ins.file_name, "workbook_metadata": meta})
        else:
            target["workbook_metadata"] = meta
    return {"workbooks": books}


def _data_schemas(ctx: PackageContext) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for sid, ins in sorted(ctx.inspections.items()):
        out[sid] = {"format": ins.format.value, "file_name": ins.file_name, "tables": [
            {"table_id": t.table_id, "name": t.name, "kind": t.kind, "detection": t.detection, "sheet": t.sheet,
             "range": t.range, "header_row": t.header_row, "row_count": t.row_count,
             "column_count": t.column_count, "value_source": t.value_source,
             "columns": [{"name": c.name, "inferred_type": c.inferred_type.value, "null_count": c.null_count,
                          "non_null_count": c.non_null_count, "distinct_count": c.distinct_count,
                          "formula_count": c.formula_count} for c in t.columns]}
            for t in ins.tables]}
    return out


def _formula_inventory(ctx: PackageContext, sheets: set[str] | None) -> tuple[list[dict[str, Any]], bool]:
    out: list[dict[str, Any]] = []
    truncated = False
    for sid, xr in sorted(ctx.xrays.items()):
        truncated = truncated or xr.formulas_truncated
        for fc in xr.formulas:
            if sheets is not None and fc.sheet not in sheets:
                continue
            if len(out) >= MAX_FORMULAS:
                return out, True
            out.append({"source_id": sid, "sheet": _clip(fc.sheet, 255), "cell": fc.cell,
                        "formula": _clip(fc.formula, 8192), "normalized": _clip(fc.normalized, 8192)})
    return out, truncated


def _rules_section(results: list[dict[str, Any]], mode: ExportMode) -> list[dict[str, Any]]:
    keys = ("rule_id", "rule_version", "rule_name", "constraint", "severity", "status", "evaluated_count",
            "violation_count", "penalty", "explanation", "source_id", "table_id")
    return [_drop_none({k: r.get(k) for k in keys}) for r in results]


def _extract_sheet(ex: dict[str, Any]) -> str | None:
    if isinstance(ex.get("sheet"), str):
        return ex["sheet"]
    tid = ex.get("table_id")
    if isinstance(tid, str) and tid.startswith("sheet:"):
        return tid[len("sheet:"):]
    return None


def _extracts(ctx: PackageContext, key: bytes) -> list[dict[str, Any]]:
    out = []
    tables = set(ctx.include_tables) if ctx.mode == ExportMode.selected_tables else None
    sheets = set(ctx.include_sheets) if ctx.mode == ExportMode.selected_worksheets else None
    anon = set(ctx.anonymize_columns)
    for ex in ctx.data_extracts:
        if tables is not None and ex.get("table_id") not in tables:
            continue
        if sheets is not None and _extract_sheet(ex) not in sheets:
            continue
        columns = list(ex.get("columns") or [])
        rows = list(ex.get("rows") or [])
        applied = sorted(anon & set(columns)) if anon else []
        if applied:
            rows = anonymize_extract(rows, applied, key, header=columns)
        out.append({
            "source_id": ex.get("source_id"), "table_id": ex.get("table_id"), "columns": columns, "rows": rows,
            "row_count_total": ex.get("row_count_total", len(rows)), "truncated": bool(ex.get("truncated")),
            "anonymized_columns": sorted(set(applied) | set(ex.get("anonymized_columns") or [])),
        })
    return out


def privacy_notice(mode: ExportMode, anonymized: bool) -> str:
    base = {
        ExportMode.full_file: "This package includes source file metadata (names, sizes, SHA-256 hashes, sheet "
        "names), workbook structure, column names and types, the full formula inventory, rule definitions and "
        "results, findings with row-level evidence values, and the data extracts selected for export.",
        ExportMode.selected_worksheets: "This package includes source file metadata, workbook structure, column "
        "names and types, rule definitions and results, and findings with row-level evidence values. The formula "
        "inventory, formula findings and data extracts are restricted to the selected worksheets (data extracts "
        "whose worksheet cannot be determined are left out). Workbook structure, column schemas, data-quality "
        "and rule findings are not filtered by worksheet and may name or describe other worksheets.",
        ExportMode.selected_tables: "This package includes source file metadata, workbook structure, column names "
        "and types, the formula inventory, rule definitions and results, findings with row-level evidence values, "
        "and data extracts from the selected tables only. Structure, schemas and findings are not filtered by "
        "table and may describe other tables.",
        ExportMode.metadata_only: "This package includes source file metadata, workbook structure, column names "
        "and types, the formula inventory, rule definitions and aggregate rule results, and findings. It contains "
        "no data extracts, and row-level values are removed from finding evidence.",
        ExportMode.anonymized: "This package includes source file metadata, workbook structure, column names and "
        "types, the formula inventory, rule definitions and aggregate rule results, findings without row-level "
        "evidence values, and data extracts in which the selected columns are replaced by pseudonyms.",
        ExportMode.findings_only: "This package includes source file metadata (names, sizes, SHA-256 hashes, sheet "
        "names) and WorkForge's findings only. It contains no formulas, workbook structure, rules or data "
        "extracts, and row-level values are removed from finding evidence.",
    }[mode]
    tail = (" Formula text is included as written and can contain literal values." if mode != ExportMode.findings_only
            else "")
    tail += (" Finding claims are generated by WorkForge's engines and may quote sheet names, column names and, "
             "in some cases, individual values. Excel document properties (such as author) and inspection "
             "previews are never included.")
    if anonymized or mode == ExportMode.anonymized:
        tail += " Anonymisation does not guarantee privacy: " + ANONYMIZATION_LIMITS
    else:
        tail += " No anonymisation was applied."
    return _clip(base + tail, 20000)


def _methodology(ctx: PackageContext, anonymized: bool) -> list[dict[str, str]]:
    out = []
    if ctx.inspections:
        out.append({"title": "File Intelligence (Engine 01)", "description":
                    "Each source file was read without modification and hashed with SHA-256. Tables were "
                    "identified (file-declared structures exactly; header rows and data regions heuristically) "
                    "and columns profiled for inferred type, null counts and distinct counts. Excel formula "
                    "values were not recalculated: values of formula cells are those cached by Excel at the last "
                    "save. Macros were detected but never executed."})
    if ctx.xrays:
        out.append({"title": "Workbook X-Ray (Engine 03)", "description":
                    "Formula text was analysed statically, without evaluation. Formulas were normalised to a "
                    "relative (R1C1-style) form and compared with contiguous formula cells in the same row and "
                    "column; a cell whose form differs from a strict majority of its run is flagged as a "
                    "potential problem. References were resolved statically to detect broken references, "
                    "invalid defined names and dependency cycles. Dynamic references (INDIRECT, OFFSET) cannot "
                    "be resolved statically, so the dependency graph is incomplete for those cells."})
    if ctx.quality_reports:
        out.append({"title": "Data Intelligence (Engine 02)", "description":
                    "Column statistics, missing values, exact and key-based duplicates, outliers (IQR or MAD "
                    "with the stated thresholds), category variants (case and whitespace normalisation) and "
                    "correlations were computed deterministically. Outliers and category variants are "
                    "heuristic detections. Each finding states its method and parameters."})
    if ctx.rule_results:
        out.append({"title": "Rule Engine (Engine 04)", "description":
                    "User-defined rules (typed expression trees, never executed as code) were evaluated against "
                    "the bound tables. Hard constraint violations are reported as confirmed findings; soft "
                    "constraint violations as potential problems."})
    if ctx.schedules:
        out.append(SCHEDULING_METHODOLOGY)
    if anonymized:
        out.append({"title": "Anonymisation", "description": f"{ANONYMIZATION_METHOD}. {ANONYMIZATION_LIMITS}"})
    if not out:
        out.append({"title": "Package assembly", "description":
                    "No engine results were attached; the package describes the sources only."})
    return out


def _limitations(ctx: PackageContext, anonymized: bool, inventory_truncated: bool) -> list[str]:
    out = [
        "WorkForge does not recalculate Excel formulas. Values of formula cells are the values cached by Excel "
        "at the last save and may be stale or missing.",
        "Formula analysis is static: formulas are parsed as text and never evaluated. Dynamic references "
        "(INDIRECT, OFFSET) and references produced at run time are not resolved.",
        "Some detections are heuristic (header and region detection, formula pattern inconsistencies, outliers, "
        "category variants). They indicate potential problems, not proven errors.",
    ]
    if inventory_truncated:
        out.append("The formula inventory is truncated: not every formula in the workbook is listed.")
    if ctx.mode not in DATA_MODES:
        out.append("This export contains no row-level data, so claims about individual values cannot be checked "
                   "from the package alone.")
    if ctx.schedules:
        out.append(SCHEDULING_LIMITATION)
    if anonymized:
        out.append(ANONYMIZATION_LIMITS)
    if ctx.results:
        out.append("Stored results are listed as computed; WorkForge did not run them again for this package. "
                   "Outside the row-level modes their text metric values and finding statements are withheld.")
        stale = [ev.result.id for ev in ctx.results if ev.stale]
        if stale:
            out.append(f"{len(stale)} result(s) have input files that changed or were removed since they were "
                       f"computed ({', '.join(stale[:10])}); they describe the earlier data.")
        if anonymized and ctx.anonymize_values_truncated:
            out.append("Some anonymised columns had more distinct values than WorkForge collects for scrubbing "
                       "result text; values beyond that limit may remain in result titles, metric labels or "
                       "finding statements.")
    if ctx.case is not None:
        moved = [r for r in ctx.case.get("refs", []) if r.get("status") != "present"]
        if moved:
            out.append(f"{len(moved)} reference(s) of case version {ctx.case.get('version')} changed or are "
                       "missing since they were pinned; see case.refs.")
    return out


# ---------------------------------------------------------------- entry point
def build_review_package(ctx: PackageContext) -> dict[str, Any]:
    mode = ExportMode(ctx.mode)
    if mode == ExportMode.selected_worksheets and not ctx.include_sheets:
        raise ValidationFailed("selected_worksheets mode requires include_sheets", code="selection_required")
    if mode == ExportMode.selected_tables and not ctx.include_tables:
        raise ValidationFailed("selected_tables mode requires include_tables", code="selection_required")
    sheets = set(ctx.include_sheets) if mode == ExportMode.selected_worksheets else None
    anon_cols = set(ctx.anonymize_columns) if mode in DATA_MODES else set()
    key = ctx.anonymize_key or secrets.token_bytes(32)
    extracts = _extracts(ctx, key) if mode in DATA_MODES else []
    if mode == ExportMode.anonymized and any(e["rows"] for e in extracts) and             not any(e["anonymized_columns"] for e in extracts):
        raise ValidationFailed("anonymized mode: none of anonymize_columns matches an exported column",
                               code="anonymization_not_applied",
                               details={"anonymize_columns": list(ctx.anonymize_columns)})
    anonymized = mode == ExportMode.anonymized or any(e["anonymized_columns"] for e in extracts)

    findings = _Findings()
    file_names = {s["source_id"]: s["file_name"] for s in ctx.sources}
    for sid, ins in sorted(ctx.inspections.items()):
        _diag_findings(findings, "file_intelligence", sid, file_names.get(sid, ins.file_name), ins.diagnostics, mode)
    for sid, xr in sorted(ctx.xrays.items()):
        _xray_findings(findings, sid, xr, mode, sheets)
    for sid, report in ctx.quality_reports:
        _dq_findings(findings, sid, file_names.get(sid, ""), report, mode, anon_cols)
    _rule_findings(findings, ctx.rule_results, mode, anon_cols, key)
    schedule_findings(findings, ctx.schedules, make_finding_id)
    first_result_finding = len(findings.items)
    result_finding_ids = add_result_findings(findings, ctx.results, mode in RAW_VALUE_MODES, mode.value,
                                             make_finding_id)
    # Result and case text can carry entity values: names -> employee ids; anonymised values -> their pseudonyms.
    scrubs = [x for x in (scrubber(ctx.name_pairs),
                          scrubber((str(v), _pseudonym(v, key)) for c in sorted(anon_cols)
                                   for v in ctx.anonymize_values.get(c, []) if v is not None)) if x is not None]

    def scrub_all(value: Any) -> Any:
        for sc in scrubs:
            value = scrub_tree(value, sc)
        return value

    findings.items[first_result_finding:] = [scrub_all(x) for x in findings.items[first_result_finding:]]
    if len(findings.items) > MAX_FINDINGS:
        raise PackageBuildError("Too many findings for one package", details={"count": len(findings.items)})

    inventory, inv_truncated = (_formula_inventory(ctx, sheets) if mode != ExportMode.findings_only
                                else ([], False))

    package: dict[str, Any] = {
        "protocol": "WRP",
        "protocol_version": schemas.LATEST_VERSION,
        "document_type": "review_package",
        "review_id": ctx.review_id,
        "project_id": ctx.project_id,
    }
    if ctx.project_name:
        package["project_name"] = _clip(ctx.project_name, 120)
    package.update({
        "round": ctx.round,
        "created_at": iso(ctx.created_at),
        "workforge_version": ctx.workforge_version,
        "export_profile": {
            "mode": mode.value,
            "included": [_clip(scrub_all(s), 500) for s in ctx.included],
            "excluded": [_clip(scrub_all(s), 500) for s in ctx.excluded],
            "anonymization": ({"applied": True, "method": ANONYMIZATION_METHOD, "limitations": ANONYMIZATION_LIMITS}
                              if anonymized else {"applied": False}),
            "privacy_notice": privacy_notice(mode, anonymized),
        },
        "sources": _sources(ctx),
    })
    if ctx.case is not None:
        package["case"] = scrub_all(ctx.case)
    if ctx.results:
        package["results"] = scrub_all(results_section(ctx.results, mode in RAW_VALUE_MODES, result_finding_ids))
    if ctx.optimization_models and mode not in (ExportMode.anonymized, ExportMode.findings_only):
        package["optimization"] = optimization_section(ctx.optimization_models)
    if mode != ExportMode.findings_only:
        package["workbook_structure"] = _workbook_structure(ctx)
        package["data_schemas"] = _data_schemas(ctx)
        package["formula_inventory"] = inventory
        package["rules"] = _rules_section(ctx.rule_results, mode)
        if ctx.schedules:
            package["scheduling"] = scheduling_section(ctx.schedules)
    if mode in DATA_MODES:
        package["data_extracts"] = extracts
    package.update({
        "findings": findings.items,
        "methodology": _methodology(ctx, anonymized),
        "limitations": _limitations(ctx, anonymized, inv_truncated),
        "questions": [{"question_id": f"Q{i:03d}", "text": _clip(q, 20000)} for i, q in enumerate(ctx.questions, 1)],
        "verification_methods": [m.model_dump(mode="json") for m in ctx.methods],
        "response_format": {"protocol": "WRP", "protocol_version": schemas.LATEST_VERSION,
                            "document_type": "review_response", "schema_file": RESPONSE_SCHEMA_FILE,
                            "example_file": RESPONSE_EXAMPLE_FILE},
        "reviewer_instructions": _clip(build_reviewer_instructions(
            ctx.round, ctx.methods, RESPONSE_SCHEMA_FILE, RESPONSE_EXAMPLE_FILE,
            review_id=ctx.review_id, project_id=ctx.project_id, version=schemas.LATEST_VERSION,
            scheduling=bool(ctx.schedules), results=bool(ctx.results or ctx.case),
            optimization="optimization" in package), 50000),
    })
    if ctx.schedules:  # employee names of included models never leave WorkForge, wherever they occur
        package = scrub_tree(package, package_scrubber(ctx.schedules))
    validate_package(package)
    return package


def validate_package(package: dict[str, Any]) -> None:
    errors = sorted(schemas.validator("review_package").iter_errors(package), key=lambda e: list(map(str, e.path)))
    if errors:
        raise PackageBuildError("Generated review package does not match its schema (WorkForge bug)",
                                details=[{"path": "/" + "/".join(map(str, e.absolute_path)),
                                          "message": e.message[:200]} for e in errors[:20]])
