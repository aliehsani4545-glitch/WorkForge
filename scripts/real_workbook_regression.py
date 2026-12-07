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
from app.engines.workbook_xray.engine import analyze_workbook  # noqa: E402
from app.models.graph import WorkbookGraphSource  # noqa: E402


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


def export_all(x, tmp: Path, report: dict) -> dict:  # type: ignore[no-untyped-def]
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
    doc = xray_document(rec, [], Ctx("regression", __version__, now), "copy")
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
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--skip-exports", action="store_true", help="Do not export the X-Ray (faster)")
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
        xr = timed(report, "workbook_xray", lambda: analyze_workbook(copy))
        if xr is not None:
            report["counts"]["xray_formulas"] = xr.formula_count if hasattr(xr, "formula_count") else None
            report["counts"]["xray_excel_tables"] = len(xr.excel_tables or [])
            report["counts"]["xray_deep"] = xray_counts(xr)
        fast = timed(report, "workbook_xray_fast", lambda: analyze_workbook(copy, mode="fast"))
        if fast is not None:
            report["counts"]["xray_fast"] = xray_counts(fast)
        if xr is not None and not args.skip_exports:
            report["exports"] = export_all(xr, Path(tmp), report)
        st = timed(report, "workbook_structure", lambda: analyze_structure(copy))
        if st is not None:
            report["counts"].update(sheets=len(st.sheets), regions=len(st.regions),
                                    dependency_edges=len(st.dependency_edges), risks=len(st.risks),
                                    vba_project=st.features.vba_project if hasattr(st.features, "vba_project")
                                    else None,
                                    dynamic_resolved=len(st.dynamic_references.additional_sheet_edges)
                                    if st.dynamic_references else None,
                                    limitations=len(st.limitations))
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
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["original_unchanged"] and report["all_steps_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
