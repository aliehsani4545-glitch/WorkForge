"""Regression run of WorkForge's workbook engines on a TEMPORARY COPY of a real workbook.

Usage (from the repository root):

    backend/.venv/Scripts/python.exe scripts/real_workbook_regression.py <workbook.xlsx|xlsm> [--out report.json]

The original is never opened by an engine: it is copied into a fresh temporary directory, and every engine reads
the copy. The SHA-256 of the original is recorded before and after, and the run fails if it changed. Macros are
never executed (openpyxl loads workbooks with keep_vba=False; VBA is not parsed). The report contains counts,
timings and limitations only: no cell values, names or sheet contents, so it can be kept as evidence without
personal data. Do not commit the workbook itself.

One workbook passing this run does not establish compatibility with other workbooks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.engines.file_intelligence.engine import inspect_file  # noqa: E402
from app.engines.graph_intelligence.workbook import build_workbook_graph  # noqa: E402
from app.engines.schedule_import.engine import propose  # noqa: E402
from app.engines.workbook_structure.engine import analyze_structure  # noqa: E402
from app.engines.workbook_xray.engine import analyze_workbook, analyze_workbook_with_index  # noqa: E402
from app.engines.workbook_xray.index import XRayIndex  # noqa: E402
from app.models.graph import WorkbookGraphSource  # noqa: E402


def digest(items) -> str:  # type: ignore[no-untyped-def]
    """SHA-256 of a sorted, canonical JSON list: comparable across runs without revealing names or cells."""
    return hashlib.sha256(json.dumps(sorted(items), ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def xray_digests(x) -> dict:  # type: ignore[no-untyped-def]
    """Digests only (no names): findings with their class, sheet dependencies, sheet roles."""
    findings = [[f.sheet, f.cell, f.direction, f.kind, f.anomaly_class or ""]
                for f in list(x.inconsistencies) + list(x.run_breaks)]
    edges = [[e.source_sheet, e.target_sheet, e.reference_count, e.external] for e in x.sheet_edges]
    roles = [[s.name, s.role, s.confidence or ""] for s in (x.architecture.sheets if x.architecture else [])]
    missing = [[c] for c in (x.value_states.missing_cache_cells if x.value_states else [])]
    return {"findings": digest(findings), "sheet_edges": digest(edges), "sheet_roles": digest(roles),
            "missing_cache_listed": digest(missing), "findings_count": len(findings), "sheet_edges_count": len(edges)}


def consistency(ins, x, st) -> dict:  # type: ignore[no-untyped-def]
    """One definition of a missing cached value across engines: no stored result. Empty text is a known value."""
    out: dict = {}
    wm = ins.workbook if ins is not None else None
    vs = x.value_states if x is not None else None
    mc = st.missing_cache if st is not None else None
    if wm is not None:
        out["inspection"] = {"formulas": wm.formula_cell_count, "missing": wm.formulas_without_cached_value,
                             "empty_text": wm.formulas_with_empty_text_result,
                             "hidden_sheets": len(wm.hidden_sheets) + len(wm.very_hidden_sheets),
                             "sheets": len(wm.sheet_names)}
    if x is not None:
        out["xray"] = {"formulas": x.formula_count, "missing": vs.missing_cache_total if vs else None,
                       "empty_text": vs.formula_cells.get("cached_empty_text", 0) if vs else None,
                       "hidden_sheets": sum(1 for s in x.sheets if s.state != "visible"), "sheets": len(x.sheets)}
    if mc is not None:
        out["structure"] = {"missing": mc.missing_cache_cells, "empty_text": mc.empty_text_cells,
                            "sheets": len(st.sheets)}
    for key in ("formulas", "missing", "empty_text", "hidden_sheets", "sheets"):
        vals = {name: v[key] for name, v in out.items() if isinstance(v, dict) and v.get(key) is not None}
        out[f"{key}_agree"] = len(set(vals.values())) <= 1 if vals else None
    out["all_agree"] = all(v is not False for k, v in out.items() if k.endswith("_agree"))
    return out


def focus_check(idx: XRayIndex, x) -> dict:  # type: ignore[no-untyped-def]
    """Focused analysis of every sheet with formulas: coverage must add up and the whole-workbook unknown-dependence
    count must equal the X-Ray record's."""
    from app.engines.workbook_xray import focus as F
    from app.models.xray import XRayFocusRequest

    t = time.perf_counter()
    g = F.build_graph(idx)
    graph_s = round(time.perf_counter() - t, 2)
    sheets = [s.name for s in x.sheets if s.formula_count > 0]
    out: dict = {"graph_seconds": graph_s, "targets": len(sheets)}
    done: set[str] = set()
    req = XRayFocusRequest(targets=sheets[:50])
    _resolved, units, mask = F.plan_units(idx, req)
    t = time.perf_counter()
    got = []
    F.run_units(idx, g, units, req, done, lambda u: (got.append(u), done.add(u.unit_id)))
    cov = F.coverage(idx, g, units, done, mask)
    total, cached = F.unknown_summary(idx, g)
    out.update(units=len(units), seconds=round(time.perf_counter() - t, 2), target_formula_cells=cov.target_formula_cells,
               analysed=cov.analysed, approximate=cov.approximate, not_analysed=cov.not_analysed,
               adds_up=cov.analysed + cov.approximate + cov.not_analysed == cov.target_formula_cells,
               covers_all_formulas=cov.target_formula_cells == x.formula_count if len(sheets) <= 50 else None,
               missing_cache_in_units=sum(u.missing_cache_cells for u in got),
               workbook_depends_on_unknown=total, workbook_depends_on_unknown_with_cache=cached,
               record_depends_on_unknown=x.value_states.depends_on_unknown if x.value_states else None)
    out["depends_matches_record"] = cached == out["record_depends_on_unknown"]
    out["missing_matches_record"] = (out["missing_cache_in_units"] == x.value_states.missing_cache_total
                                     if x.value_states and out["covers_all_formulas"] else None)
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def timed(report: dict, name: str, fn):  # type: ignore[no-untyped-def]
    t = time.perf_counter()
    try:
        out = fn()
        report["steps"][name] = {"ok": True, "seconds": round(time.perf_counter() - t, 2)}
        return out
    except Exception as exc:  # noqa: BLE001 - recorded, the run continues and fails at the end
        report["steps"][name] = {"ok": False, "seconds": round(time.perf_counter() - t, 2),
                                 "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        return None


def xray_counts(x) -> dict:  # type: ignore[no-untyped-def]
    """Counts only: classes, kinds, coverage, value states and sheet roles (no names, cells or values)."""
    a, cov, vs, arch, s = x.analysis, x.graph_coverage, x.value_states, x.architecture, x.anomaly_summary
    out: dict = {"engine_version": x.engine_version, "formulas": x.formula_count,
                 "formulas_listed": len(x.formulas), "inconsistencies": len(x.inconsistencies),
                 "run_breaks": len(x.run_breaks), "cycles": len(x.cycles), "broken_references": len(x.broken_references),
                 "dynamic_reference_cells": len(x.dynamic_reference_cells), "volatile_cells": x.volatile_cell_count,
                 "graph_nodes": x.dependency_graph.node_count, "graph_edges": x.dependency_graph.edge_count,
                 "range_nodes": x.dependency_graph.range_nodes, "seconds_engine": round(x.elapsed_ms / 1000, 2)}
    if s is not None:
        out["by_class"] = s.by_class
        out["by_kind"] = s.by_kind
        out["unique_cells"] = s.unique_cells
    if a is not None:
        out["analysis"] = {"mode": a.mode, "complete": a.complete, "incomplete_reasons": len(a.incomplete_reasons),
                           "budget_exhausted": a.budget_exhausted, "expanded_cells_used": a.expanded_cells_used,
                           "unknown_propagation": a.unknown_propagation}
    if cov is not None:
        out["coverage"] = {"formula_dependencies_complete": cov.formula_dependencies_complete,
                           "gaps": len(cov.formula_dependency_gaps), "cell_listing_complete": cov.cell_listing_complete,
                           "range_nodes_total": cov.range_nodes_total,
                           "range_reasons": dict(Counter(r.reason for r in cov.range_nodes))}
    if vs is not None:
        out["value_states"] = {"formula_cells": vs.formula_cells, "constant_cells": vs.constant_cells,
                               "missing_cache_total": vs.missing_cache_total,
                               "depends_on_unknown": vs.depends_on_unknown,
                               "referenced_empty_cells": vs.referenced_empty_cells,
                               "propagation_complete": vs.propagation_complete}
    if arch is not None:
        out["architecture"] = {"roles": dict(Counter(sh.role for sh in arch.sheets)),
                               "layers": len(arch.layers), "bottlenecks": len(arch.bottlenecks),
                               "sheet_cycles": len(arch.sheet_cycles)}
    return out


def validate_exports(doc, x, tmp: Path, index) -> dict:  # type: ignore[no-untyped-def]
    """Open the written XLSX and PDF again and check that nothing was lost: unique tab names, every formula and every
    missing-cache cell listed, the incompleteness and warnings carried, chart stamps, PDF row caps labelled."""
    import io
    import zipfile

    from openpyxl import load_workbook

    from app.engines.export.render_data import chart_status
    from tests.engines.reporting.test_reporting_engine import pdf_text

    out: dict = {}
    xlsx = tmp / "export.xlsx"
    if xlsx.exists():
        wb = load_workbook(xlsx, read_only=True)
        names = wb.sheetnames
        out["xlsx_tabs"] = len(names)
        out["xlsx_tab_names_unique"] = len(names) == len({n.lower() for n in names})
        out["xlsx_tables_have_tabs"] = len(names) >= len(doc.tables())
        rows_by_title = {}
        for tb in doc.tables():
            rows_by_title[tb.id] = len(tb.rows)
        f_tab = next((n for n in names if n.startswith("Formulas (")), None)
        f_sheets: set = set()
        n_rows = 0
        for row in (wb[f_tab].iter_rows(min_row=2, values_only=True) if f_tab else []):
            n_rows += 1
            f_sheets.add(row[0])
        out["xlsx_formula_rows"] = n_rows if f_tab else None
        # sheet names (including non-ASCII letters) survive the round trip exactly
        out["xlsx_sheet_names_roundtrip"] = f_sheets == {sh.name for sh in x.sheets if sh.formula_count > 0}
        out["xlsx_formula_rows_match"] = out["xlsx_formula_rows"] == x.formula_count
        m_tab = next((n for n in names if n.startswith("Formula cells without a cach")), None)
        out["xlsx_missing_rows"] = (sum(1 for _ in wb[m_tab].iter_rows(values_only=True)) - 1) if m_tab else None
        out["xlsx_missing_rows_match"] = (out["xlsx_missing_rows"] == x.value_states.missing_cache_total
                                          if x.value_states else None)
        report_rows = [r for r in wb["Report"].iter_rows(values_only=True)]
        flat = " ".join(str(c) for r in report_rows for c in r if c is not None)
        incomplete = [r for r in report_rows if r and r[0] == "Incomplete because"]
        out["xlsx_incomplete_reasons"] = len(incomplete)
        out["xlsx_incomplete_carried"] = (len(incomplete) >= len(doc.status_reasons)) if not doc.complete else True
        out["xlsx_warnings_carried"] = all(w.split(": ", 1)[-1][:60] in flat for w in doc.warnings)
        wb.close()
    pdf = tmp / "export.pdf"
    if pdf.exists():
        text = " ".join(pdf_text(pdf.read_bytes()))
        long_tables = [tb for tb in doc.tables() if len(tb.rows) > 1500]
        out["pdf_long_tables"] = len(long_tables)
        out["pdf_long_tables_labelled"] = text.count("more rows are not shown in the PDF") >= len(long_tables)
        out["pdf_incomplete_banner"] = ("INCOMPLETE" in text) if not doc.complete else True
    status = chart_status(doc)
    out["chart_stamp"] = status[0] if status is not None else None
    for fmt in ("svg", "png"):
        f = tmp / f"export.{fmt}"
        if not f.exists():
            continue
        data = f.read_bytes()
        members = []
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                members = [z.read(n) for n in z.namelist() if n.endswith("." + fmt)]
        else:
            members = [data]
        out[f"{fmt}_charts"] = len(members)
        if fmt == "svg" and status is not None:
            out["svg_all_stamped"] = all(status[0].encode() in m for m in members)
    return out


def export_all(x, tmp: Path, report: dict, index=None) -> dict:  # type: ignore[no-untyped-def]
    """Export the Deep X-Ray in every format into the temporary directory; record seconds and bytes only."""
    from app import __version__
    from app.engines.export.adapters import Ctx, xray_document
    from app.engines.export.render_data import render_charts, render_csv, render_html, render_json, render_xlsx
    from app.engines.export.render_pdf import render_pdf
    from app.models.xray import XRayRecord, XRayRequest

    now = datetime.now(UTC)
    rec = XRayRecord(xray_id="xry_0000000000000000", file_id="pfl_regression", project_id="prj_regression",
                     created_at=now, sha256=x.sha256, parameters=XRayRequest(), xray=x)
    out: dict = {"record_json_bytes": len(rec.model_dump_json())}
    t = time.perf_counter()
    doc = xray_document(rec, [], Ctx("regression", __version__, now), "copy", index=index)
    out["document_seconds"] = round(time.perf_counter() - t, 2)
    out["tables"] = len(doc.tables())
    out["table_rows"] = sum(len(tb.rows) for tb in doc.tables())
    out["charts"] = len(doc.charts())
    renderers = {"pdf": lambda: render_pdf(doc), "xlsx": lambda: render_xlsx(doc),
                 "csv": lambda: render_csv(doc)[:2], "json": lambda: render_json(doc), "html": lambda: render_html(doc),
                 "svg": lambda: render_charts(doc, "svg", None)[:2], "png": lambda: render_charts(doc, "png", None)[:2]}
    for fmt, fn in renderers.items():
        t = time.perf_counter()
        try:
            data, notes = fn()
            path = tmp / f"export.{fmt}"
            path.write_bytes(data)  # inside the temporary directory; removed with it
            out[fmt] = {"ok": True, "seconds": round(time.perf_counter() - t, 2), "bytes": len(data),
                        "notes": len(notes)}
        except Exception as exc:  # noqa: BLE001 - recorded
            out[fmt] = {"ok": False, "seconds": round(time.perf_counter() - t, 2), "error": type(exc).__name__}
            report["steps"][f"export_{fmt}"] = {"ok": False, "seconds": out[fmt]["seconds"],
                                                "error": type(exc).__name__}
    out["complete"] = doc.complete
    out["status_reasons"] = len(doc.status_reasons)
    out["warnings"] = len(doc.warnings)
    out["validation"] = validate_exports(doc, x, tmp, index)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--skip-exports", action="store_true", help="Do not export the X-Ray (faster)")
    ap.add_argument("--repeat", action="store_true",
                    help="Run the deep X-Ray a second time and compare counts and digests (reproducibility)")
    args = ap.parse_args()
    original: Path = args.workbook
    before = sha256(original)
    report: dict = {"file_extension": original.suffix.lower(), "size_bytes": original.stat().st_size,
                    "sha256_before": before, "steps": {}, "counts": {}}
    with tempfile.TemporaryDirectory(prefix="wf-real-regression-") as tmp:
        copy = Path(tmp) / f"copy{original.suffix.lower()}"
        shutil.copy2(original, copy)
        assert sha256(copy) == before

        ins = timed(report, "file_inspection", lambda: inspect_file(copy))
        if ins is not None:
            report["counts"]["tables"] = len(ins.tables)
            report["counts"]["diagnostics"] = sorted({d.code for d in ins.diagnostics})
        pair = timed(report, "workbook_xray", lambda: analyze_workbook_with_index(copy))
        xr, idx = (pair[0], XRayIndex(pair[1]) if pair[1] is not None else None) if pair is not None else (None, None)
        if xr is not None:
            report["digests"] = xray_digests(xr)
            report["counts"]["xray_formulas"] = xr.formula_count if hasattr(xr, "formula_count") else None
            report["counts"]["xray_excel_tables"] = len(xr.excel_tables or [])
            report["counts"]["xray_deep"] = xray_counts(xr)
        fast = timed(report, "workbook_xray_fast", lambda: analyze_workbook(copy, mode="fast"))
        if fast is not None:
            report["counts"]["xray_fast"] = xray_counts(fast)
        if xr is not None and args.repeat:
            again = timed(report, "workbook_xray_repeat", lambda: analyze_workbook(copy))
            if again is not None:
                a, b = xray_counts(xr), xray_counts(again)
                a.pop("seconds_engine", None), b.pop("seconds_engine", None)
                report["repeat"] = {"counts_equal": a == b, "digests_equal": xray_digests(again) == report["digests"]}
        if idx is not None:
            report["focus"] = timed(report, "focus_all_sheets", lambda: focus_check(idx, xr))
        if xr is not None and not args.skip_exports:
            report["exports"] = export_all(xr, Path(tmp), report, idx)
        st = timed(report, "workbook_structure", lambda: analyze_structure(copy))
        if st is not None:
            report["counts"].update(sheets=len(st.sheets), regions=len(st.regions),
                                    dependency_edges=len(st.dependency_edges), risks=len(st.risks),
                                    vba_project=st.features.vba_project if hasattr(st.features, "vba_project")
                                    else None,
                                    dynamic_resolved=len(st.dynamic_references.additional_sheet_edges)
                                    if st.dynamic_references else None,
                                    limitations=len(st.limitations))
        report["consistency"] = consistency(ins, xr, st)
        if xr is not None:
            g = timed(report, "graph_sheet_level", lambda: build_workbook_graph(
                xr, WorkbookGraphSource(file_id="copy"), xray_id="regression", structure=st))
            if g is not None:
                report["counts"].update(graph_nodes=len(g[0].nodes), graph_edges=len(g[0].edges),
                                        graph_complete=g[0].complete)
        pr = timed(report, "schedule_import_proposal", lambda: propose(copy, "copy", copy.name))
        if pr is not None:
            report["counts"]["schedule_candidates"] = len(pr.candidates)
            if pr.candidates:
                c = pr.candidates[0]
                report["counts"]["best_candidate"] = {"layout": c.layout, "people": len(c.people),
                                                      "source_days": c.axis.source_days,
                                                      "distinct_values": len(c.values),
                                                      "unknown_cells": c.unknown_cells,
                                                      "confidence": c.confidence}
        report["copy_sha256_after"] = sha256(copy)
    after = sha256(original)
    report["sha256_after"] = after
    report["original_unchanged"] = after == before
    report["all_steps_ok"] = all(s["ok"] for s in report["steps"].values())
    checks = {"consistency": report.get("consistency", {}).get("all_agree")}
    if "repeat" in report:
        checks["repeat"] = report["repeat"]["counts_equal"] and report["repeat"]["digests_equal"]
    if isinstance(report.get("focus"), dict):
        f = report["focus"]
        checks["focus"] = f["adds_up"] and f["depends_matches_record"] and f["missing_matches_record"] is not False
    v = report.get("exports", {}).get("validation", {})
    if v:
        checks["exports"] = all(val is not False for k, val in v.items() if isinstance(val, bool))
    report["checks"] = checks
    report["all_checks_ok"] = all(c is not False for c in checks.values())
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["original_unchanged"] and report["all_steps_ok"] and report["all_checks_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
