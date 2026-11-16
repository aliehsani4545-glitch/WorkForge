"""duplicate_records, missing_values, outlier_presence: thin wrappers over Data Intelligence."""

from __future__ import annotations

from typing import Any

from app.engines.data_intelligence import quality, stats
from app.models.files import Diagnostic
from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, VerificationContext
from ._common import load, require_columns, require_numeric, table_ref

MAX_GROUPS_LISTED = 50


def duplicate_records(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    keys: list[str] = list(params.get("key_columns") or [])
    what = f"key columns {keys!r}" if keys else "all columns (whole row)"
    prop = f"The table contains duplicate records on {what}"
    table = load(ctx, params)
    require_columns(table, keys)
    refs = [table_ref(params, column=c) for c in keys] or [table_ref(params)]
    if table.row_count == 0:
        raise NotVerifiable("The table has no data rows.", ["A table with data rows is required"],
                            tested_proposition=prop, data_references=refs)
    rep = quality.find_duplicates(table.df, keys)
    details = {"rows": table.row_count, "duplicate_row_count": rep.duplicate_row_count,
               "group_count": rep.group_count, "groups_truncated": rep.groups_truncated}
    criteria = {"rule": "CONFIRMED if at least one group of >= 2 rows shares the same key values "
                        "(null equals null), CONTRADICTED otherwise", "key_columns": keys or "all"}
    limitations = ["Values are compared exactly (no trimming or case folding); null equals null."]
    groups = [g.model_dump(mode="json") for g in rep.groups[:MAX_GROUPS_LISTED]]
    if rep.group_count:
        if rep.group_count > len(groups):
            limitations.append(f"Only {len(groups)} of {rep.group_count} duplicate groups are listed.")
        row_refs = [table_ref(params, row=i) for g in rep.groups[:10] for i in g.row_indices[:5]]
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=(f"{rep.group_count} duplicate group(s) covering "
                                           f"{rep.duplicate_row_count} surplus row(s) among {table.row_count} rows."),
                            evidence=[ev("Duplicate groups (largest first)", groups)], calculation_details=details,
                            data_references=refs + row_refs, limitations=limitations)
    return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                        status_reason=f"No duplicate records among {table.row_count} rows on {what}.",
                        evidence=[ev("Duplicate check", details)], calculation_details=details,
                        data_references=refs, limitations=limitations)


def missing_values(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    col = params["column"]
    min_fraction = float(params["min_fraction"])
    prop = f"Column {col!r} has missing values (fraction > {min_fraction:g})"
    table = load(ctx, params)
    require_columns(table, [col])
    refs = [table_ref(params, column=col)]
    rows = table.row_count
    if rows == 0:
        raise NotVerifiable("The table has no data rows; a missing fraction is undefined.",
                            ["A table with data rows is required"], tested_proposition=prop, data_references=refs)
    s = table.df.get_column(col)
    nulls = int(s.null_count())
    frac = nulls / rows
    details = {"rows": rows, "missing_count": nulls, "missing_fraction": frac, "min_fraction": min_fraction}
    criteria = {"rule": "CONFIRMED if missing_count / rows > min_fraction, CONTRADICTED otherwise",
                "min_fraction": min_fraction, "missing_definition": "null (NaN is a value, not missing)"}
    first = [int(i) for i in s.is_null().arg_true().head(20)]
    evidence = [ev("Missing value counts", {**details, "first_missing_rows": first})]
    limitations = ["Missing means null. Empty strings, NaN and placeholder values (e.g. 'N/A') are values."]
    if table.value_source != "literal":
        limitations.append("Excel formula cells without a cached value are loaded as null.")
    exceeded = frac > min_fraction
    return MethodResult(
        status=S.CONFIRMED if exceeded else S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
        status_reason=(f"{nulls} of {rows} values ({frac:.2%}) in {col!r} are missing; "
                       f"{'above' if exceeded else 'not above'} min_fraction {min_fraction:g}."),
        evidence=evidence, calculation_details=details,
        data_references=refs + [table_ref(params, column=col, row=i) for i in first[:10]], limitations=limitations)


def outlier_presence(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    col, method = params["column"], params["method"]
    threshold = float(params["threshold"]) if params.get("threshold") is not None else (
        quality.DEFAULT_IQR_K if method == "iqr" else quality.DEFAULT_MAD_CUTOFF)
    params["threshold"] = threshold
    prop = f"Column {col!r} contains statistical outliers ({method}, threshold {threshold:g})"
    table = load(ctx, params)
    require_columns(table, [col])
    refs = [table_ref(params, column=col)]
    s = require_numeric(table, col)
    values, finite, non_finite = stats.numeric_arrays(s)
    diags: list[Diagnostic] = []
    res = quality.find_outliers(col, values, finite, method, threshold, diags)
    n = int(finite.sum())
    details = {"finite_values": n, "non_finite_values": non_finite, "null_values": int(s.null_count()),
               "lower_bound": res.lower_bound, "upper_bound": res.upper_bound,
               "outlier_count": res.outlier_count, "method": method, "threshold": threshold,
               "diagnostics": [d.model_dump(mode="json") for d in diags]}
    limitations = ["Outliers are statistical, not proof of error.",
                   "Null and non-finite values are excluded from the computation."]
    if n == 0:
        raise NotVerifiable(f"Column {col!r} has no finite numeric values.", ["Numeric data in the column"],
                            tested_proposition=prop, calculation_details=details, data_references=refs,
                            limitations=limitations)
    if any(d.code == "mad_zero" for d in diags):
        raise NotVerifiable(
            f"The median absolute deviation of {col!r} is 0, so the MAD rule is undefined (it flags nothing).",
            ["Use method 'iqr' for this column"], tested_proposition=prop, calculation_details=details,
            data_references=refs, limitations=limitations)
    rule = ("value < Q1 - k*IQR or value > Q3 + k*IQR (linear quantiles)" if method == "iqr"
            else "|0.6745 * (value - median) / MAD| > cutoff")
    criteria = {"rule": f"CONFIRMED if at least one finite value satisfies {rule}, CONTRADICTED otherwise",
                "method": method, "threshold": threshold}
    evidence = [ev("Outlier computation", {"lower_bound": res.lower_bound, "upper_bound": res.upper_bound,
                                           "outlier_count": res.outlier_count, "finite_values": n,
                                           "outlier_rows": res.outlier_row_indices[:100],
                                           "example_values": res.example_values})]
    if res.outlier_count:
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=(f"{res.outlier_count} of {n} finite values in {col!r} lie outside "
                                           f"[{res.lower_bound:.6g}, {res.upper_bound:.6g}]."),
                            evidence=evidence, calculation_details=details,
                            data_references=refs + [table_ref(params, column=col, row=i)
                                                    for i in res.outlier_row_indices[:10]],
                            limitations=limitations)
    return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                        status_reason=(f"All {n} finite values in {col!r} lie within "
                                       f"[{res.lower_bound:.6g}, {res.upper_bound:.6g}]."),
                        evidence=evidence, calculation_details=details, data_references=refs,
                        limitations=limitations)
