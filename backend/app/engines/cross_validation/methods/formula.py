"""formula_pattern_comparison: does the formula at a cell differ from its comparable neighbours?

Decision table (evaluated in order; "run" = maximal contiguous formula cells in
the cell's column or row, from :func:`compare_formula_pattern`):

1. no stored X-Ray -> NOT_VERIFIABLE ("Run Workbook X-Ray on <file>");
   unknown sheet, X-Ray formula list truncated, or no formula at the cell ->
   NOT_VERIFIABLE.
2. The X-Ray inconsistency rule (``FormulaInconsistency`` docstring) flags
   the cell with ``min_neighbors`` -> CONFIRMED.
3. In some run of length >= 2, another form strictly outnumbers the cell's own
   form, but the rule did not flag it -> PARTIALLY_CONFIRMED.
4. Every run of length >= 3 containing the cell (at least one) has the cell's
   form as its strict majority -> CONTRADICTED.
5. No run of length >= 3 -> NOT_VERIFIABLE (too few comparable cells).
6. Otherwise (e.g. tied forms) -> REQUIRES_HUMAN_REVIEW with the counts.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from openpyxl.utils import coordinate_to_tuple, get_column_letter

from app.core.errors import ValidationFailed
from app.engines.workbook_xray import compare_formula_pattern
from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, VerificationContext

MIN_RUN = 3
LIMITS = ["Workbook X-Ray analyses formula text statically; formulas are not recalculated.",
          "A differing pattern is a potential problem, not proof of an error."]


def _norm_cell(cell: str) -> str:
    try:
        r, c = coordinate_to_tuple(cell.replace("$", "").upper())
    except (ValueError, TypeError) as exc:
        raise ValidationFailed(f"Invalid cell address {cell!r}", code="invalid_argument") from exc
    return f"{get_column_letter(c)}{r}"


def run(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    file_id, sheet = params["file_id"], params["sheet"]
    cell = _norm_cell(params["cell"])
    min_neighbors = int(params["min_neighbors"])
    fname = file.name if file else file_id
    prop = (f"The formula at {sheet}!{cell} differs from the majority pattern of comparable adjacent "
            "formula cells.")
    ref = {"file_id": file_id, "sheet": sheet, "cell": cell}
    xray = ctx.get_xray(file_id)
    if xray is None:
        raise NotVerifiable(f"No Workbook X-Ray is stored for {fname}.", [f"Run Workbook X-Ray on {fname}"],
                            tested_proposition=prop, data_references=[ref])
    titles = {s.name.lower(): s.name for s in xray.sheets}
    title = titles.get(sheet.lower())
    if title is None:
        raise NotVerifiable(f"Sheet {sheet!r} does not exist in {fname} (per the stored X-Ray).",
                            [f"Provide an existing sheet name; sheets: {[s.name for s in xray.sheets][:50]!r}"],
                            tested_proposition=prop, data_references=[ref])
    ref["sheet"] = title
    stored_flags = [i for i in xray.inconsistencies if i.sheet == title and i.cell == cell]
    details: dict[str, Any] = {"xray_sha256": xray.sha256, "xray_engine_version": xray.engine_version,
                               "stored_xray_flags_cell": bool(stored_flags)}
    if xray.formulas_truncated:
        raise NotVerifiable(
            f"The stored X-Ray of {fname} lists only part of its formulas (formulas_truncated), so the "
            f"neighbours of {title}!{cell} cannot be compared reliably.",
            [f"Re-run Workbook X-Ray on {fname} with max_formulas >= {xray.formula_count}"],
            tested_proposition=prop, data_references=[ref], calculation_details=details)
    cmp = compare_formula_pattern(xray, title, cell, min_neighbors=min_neighbors)
    if not cmp.exists:
        raise NotVerifiable(f"{title}!{cell} holds no formula in the stored X-Ray of {fname}.",
                            ["Point the finding at a cell that contains a formula"],
                            tested_proposition=prop, data_references=[ref], calculation_details=details)
    forms = {f.cell: f.normalized for f in xray.formulas if f.sheet == title}
    own = cmp.normalized
    runs: list[dict[str, Any]] = []
    for direction, cells in (("column", cmp.column_run), ("row", cmp.row_run)):
        counts = Counter(forms[c] for c in cells)
        ranked = counts.most_common()
        top_form, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0
        strict_majority = top_form if top > second else None
        runs.append({"direction": direction, "range": f"{cells[0]}:{cells[-1]}" if len(cells) > 1 else cells[0],
                     "length": len(cells), "own_form_count": counts[own],
                     "majority_form": strict_majority, "majority_count": top if strict_majority else None,
                     "form_counts": [{"normalized": f, "count": n} for f, n in ranked[:10]]})
    details.update({"runs": runs, "min_neighbors": min_neighbors})
    criteria = {
        "confirm": ("X-Ray inconsistency rule flags the cell: at least min_neighbors cells of its run share one "
                    "other form F, F strictly outnumbers the cell's form, and F lies on both sides of the cell "
                    "or forms an adjacent run of length >= min_neighbors"),
        "contradict": f"the cell's form is the strict majority of every run (length >= {MIN_RUN}) it belongs to",
        "min_neighbors": min_neighbors, "min_run_length_for_contradiction": MIN_RUN,
    }
    flagged = cmp.flagged_inconsistency
    evidence = [ev("Formula at the cell", {"formula": cmp.formula, "normalized": own},
                   {"sheet": title, "cell": cell})]
    for r in runs:
        if r["length"] >= 2:
            evidence.append(ev(f"Formula forms in the {r['direction']} run {r['range']}",
                               {"majority_form": r["majority_form"], "majority_count": r["majority_count"],
                                "own_form_count": r["own_form_count"], "length": r["length"],
                                "form_counts": r["form_counts"]}))
    if cmp.comparable_cells:
        evidence.append(ev("Comparable cells (nearest first, max 20)", cmp.comparable_cells))
    limitations = list(LIMITS)
    if stored_flags and flagged is None:
        limitations.append(f"The stored X-Ray flagged this cell (possibly with a different min_neighbors) but "
                           f"min_neighbors={min_neighbors} does not.")
    base = dict(tested_proposition=prop, criteria=criteria, evidence=evidence, calculation_details=details,
                data_references=[ref], limitations=limitations)
    if flagged is not None:
        evidence.insert(1, ev("X-Ray inconsistency", flagged.model_dump(mode="json")))
        return MethodResult(status=S.CONFIRMED, status_reason=(
            f"{title}!{cell} ({cmp.formula}) differs from the pattern shared by {flagged.matching_neighbors} "
            f"cells of {flagged.direction} {flagged.region} (e.g. {flagged.expected_example_cell}: "
            f"{flagged.expected_example_formula}); the X-Ray inconsistency rule flags it."), **base)
    differing = [r for r in runs if r["length"] >= 2 and r["majority_form"] is not None
                 and r["majority_form"] != own]
    if differing:
        r = differing[0]
        return MethodResult(status=S.PARTIALLY_CONFIRMED, status_reason=(
            f"{title}!{cell} differs from the majority form of its {r['direction']} run {r['range']} "
            f"({r['majority_count']} of {r['length']} cells), but the X-Ray inconsistency rule does not flag it: "
            f"the majority cells are not adjacent on both sides and no adjacent run of >= {min_neighbors} "
            "cells shares that form (or too few neighbours)."), **base)
    long_runs = [r for r in runs if r["length"] >= MIN_RUN]
    if long_runs and all(r["majority_form"] == own for r in long_runs):
        desc = "; ".join(f"{r['direction']} {r['range']}: {r['own_form_count']} of {r['length']}" for r in long_runs)
        return MethodResult(status=S.CONTRADICTED, status_reason=(
            f"{title}!{cell} has the majority formula pattern of every run of comparable formula cells it "
            f"belongs to ({desc})."), **base)
    if not long_runs:
        raise NotVerifiable(
            f"{title}!{cell} has fewer than {MIN_RUN - 1} adjacent formula cells in its column and row "
            f"(runs: {', '.join(r['range'] for r in runs)}); there is no defined majority pattern to compare with.",
            [f"At least {MIN_RUN} contiguous formula cells in the cell's column or row are needed; "
             "assign a different method or review manually"],
            tested_proposition=prop, evidence=evidence, calculation_details=details, data_references=[ref],
            limitations=limitations)
    return MethodResult(status=S.REQUIRES_HUMAN_REVIEW, status_reason=(
        f"No strict majority formula pattern exists in a run containing {title}!{cell} (tied forms); the "
        "counts are reported for human judgement."), **base)
