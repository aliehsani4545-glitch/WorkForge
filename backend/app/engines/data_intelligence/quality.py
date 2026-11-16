"""Data quality analysis of one loaded table: :func:`analyze_quality`.

Definitions (exact; every threshold is echoed in ``report.thresholds``)
-----------------------------------------------------------------------
* **Rows** are the data rows of the :class:`~app.engines.datasets.LoadedTable`
  (header excluded, completely empty rows already dropped by the loader). Row
  indices are 0-based positions in that table.
* **Missing** means null. NaN/inf are values (see :mod:`.stats`), so they are
  not missing; they are excluded from numeric statistics and counted.
* **Missing patterns**: for each row with at least one null, the set of null
  columns; the 20 most frequent sets (ties: column list ascending).
  ``complete_row_count`` = rows without any null.
* **Duplicates**: rows grouped on the key columns (all columns when none are
  given). For grouping, null equals null and NaN equals NaN (Polars hashing
  semantics; ``0.0`` equals ``-0.0``). ``duplicate_row_count`` = rows - groups.
  Groups with more than one row are listed largest first (ties: first row index).
* **Outliers** (numeric columns, finite values only; heuristic):
  ``iqr`` (Tukey fences): Q1 - k*IQR, Q3 + k*IQR (k default 1.5, linear
  quantiles); a value strictly outside the fences is an outlier.
  ``mad`` (Iglewicz-Hoaglin modified z-score): M = 0.6745 * (x - median) / MAD,
  MAD = median(|x - median|); |M| > cutoff (default 3.5) is an outlier, i.e.
  bounds median -/+ cutoff * MAD / 0.6745. MAD = 0 -> no outliers flagged and a
  ``mad_zero`` diagnostic.
* **Correlations**: see :mod:`.stats`. Numeric (integer/float) columns only,
  boolean excluded; at most 50 columns (first 50 in table order).
* **Category variants** (string columns): distinct raw values are normalised
  with ``" ".join(value.split()).casefold()`` (strip, collapse internal
  whitespace, Unicode case-fold). Normalised values with more than one raw
  variant are reported.
* **Top values**: top 20 by count (ties: value ascending) for string, boolean
  and mixed columns, and for other columns with at most 20 distinct values.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from typing import Any

import numpy as np
import polars as pl

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.models.data_quality import (
    CategoryCount,
    CategoryVariantGroup,
    ColumnOutliers,
    ColumnQuality,
    CorrelationMatrix,
    DataQualityReport,
    DataQualityRequest,
    DuplicateGroup,
    DuplicateReport,
    MissingPattern,
    OutlierMethod,
    QualityFinding,
)
from app.models.files import Diagnostic, DiagnosticLevel, InferredType

from . import stats
from .stats import fnum

ENGINE_VERSION = "1.0"
CancelCheck = Callable[[], None] | None
Progress = Callable[[float | None, str | None], None] | None

NUMERIC_TYPES = (InferredType.integer, InferredType.float)
TEXT_TYPES = (InferredType.string, InferredType.mixed)

DEFAULT_IQR_K = 1.5
DEFAULT_MAD_CUTOFF = 3.5
MAD_CONSTANT = 0.6745
TOP_VALUES_LIMIT = 20
LOW_CARDINALITY_MAX = 20
MISSING_PATTERNS_LIMIT = 20
DUPLICATE_GROUPS_LIMIT = 100
DUPLICATE_GROUP_ROWS_LIMIT = 100
DUPLICATE_MEDIUM_FRACTION = 0.01
OUTLIER_INDICES_LIMIT = 1000
OUTLIER_EXAMPLES_LIMIT = 10
OUTLIER_MEDIUM_FRACTION = 0.05
CORRELATION_MAX_COLUMNS = 50
CORRELATION_THREADS = 8
VARIANT_GROUPS_PER_COLUMN = 100
VARIANT_GROUP_VALUES_LIMIT = 20
HIGH_CARDINALITY_FRACTION = 0.95
HIGH_CARDINALITY_MIN_VALUES = 20
CONSTANT_MIN_VALUES = 2
_ROW = "__wf_row__"


def normalize_category(value: str) -> str:
    """Strip, collapse internal whitespace, Unicode case-fold."""
    return " ".join(value.split()).casefold()


# ASCII without the separators U+001C..U+001F (which Python's str.split() treats as whitespace)
_SIMPLE_TEXT = r"^[\x00-\x1b\x20-\x7f]*$"


def normalized_keys(values: pl.Series) -> pl.Series:
    """Vectorised :func:`normalize_category` (exactly equal to it).

    For "simple" ASCII strings, casefold == lowercase and ``str.split()``
    whitespace is ``[ \t\n\r\x0b\x0c]``, so Polars computes the key; all other
    strings are normalised in Python.
    """
    keys = (values.str.to_lowercase().str.replace_all(r"[ \t\n\r\x0b\x0c]+", " ")
            .str.strip_chars(" "))
    simple = values.str.contains(_SIMPLE_TEXT)
    if not bool(simple.all()):
        idx = (~simple).arg_true()
        keys = keys.scatter(idx, [normalize_category(v) for v in values.gather(idx).to_list()])
    return keys


def _value_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value != value:
        return "NaN"
    safe = to_json_safe(value)
    if safe is None:
        return str(value)
    if isinstance(safe, (dict, list)):
        return json.dumps(safe, ensure_ascii=False, sort_keys=True)
    return str(safe)


def _pct(fraction: float) -> str:
    return f"{fraction * 100:.1f}%"


# ---------------------------------------------------------------- columns
def _top_values(s: pl.Series) -> list[CategoryCount]:
    non_null = s.drop_nulls()
    if non_null.len() == 0:
        return []
    name = s.name
    vc = non_null.value_counts(name="__count__")
    vc = vc.sort(["__count__", name], descending=[True, False], nulls_last=True).head(TOP_VALUES_LIMIT)
    return [CategoryCount(value=_value_text(v), count=int(c))
            for v, c in zip(vc.get_column(name).to_list(), vc.get_column("__count__").to_list(),
                            strict=True)]


def _column_quality(s: pl.Series, inferred: InferredType,
                    numeric: tuple[np.ndarray, np.ndarray, int] | None) -> ColumnQuality:
    rows = s.len()
    nulls = s.null_count()
    non_null = rows - nulls
    distinct = s.drop_nulls().n_unique() if non_null else 0
    col = ColumnQuality(
        name=s.name, inferred_type=inferred, row_count=rows, null_count=nulls,
        null_fraction=(nulls / rows) if rows else 0.0, distinct_count=distinct,
        unique_fraction=(distinct / non_null) if non_null else 0.0)
    if numeric is not None:
        values, finite, non_finite = numeric
        x = values[finite]
        col.numeric = stats.numeric_summary(x, non_finite)
        col.histogram = stats.histogram(x)
    if non_null and (inferred in (*TEXT_TYPES, InferredType.boolean) or distinct <= LOW_CARDINALITY_MAX):
        col.top_values = _top_values(s)
    if non_null and s.dtype == pl.String:
        lengths = s.drop_nulls().str.len_chars()
        col.min_length, col.max_length = int(lengths.min()), int(lengths.max())
    if non_null and inferred in (InferredType.date, InferredType.datetime):
        col.date_min, col.date_max = _value_text(s.min()), _value_text(s.max())
    return col


# ---------------------------------------------------------------- missing patterns
def _missing_patterns(df: pl.DataFrame) -> tuple[list[MissingPattern], int]:
    if df.width == 0:
        return [], df.height
    names = df.columns
    flags = df.select([pl.col(c).is_null().alias(f"m{i}") for i, c in enumerate(names)])
    any_missing = pl.any_horizontal(pl.all())
    incomplete = flags.filter(any_missing)
    complete = df.height - incomplete.height
    if incomplete.height == 0:
        return [], complete
    counts = incomplete.group_by(incomplete.columns).len(name="__n__")
    patterns: list[tuple[int, list[str]]] = []
    for row in counts.iter_rows():
        cols = [names[i] for i, flag in enumerate(row[:-1]) if flag]
        patterns.append((int(row[-1]), cols))
    patterns.sort(key=lambda p: (-p[0], p[1]))
    return ([MissingPattern(columns_missing=cols, row_count=n)
             for n, cols in patterns[:MISSING_PATTERNS_LIMIT]], complete)


# ---------------------------------------------------------------- duplicates
def find_duplicates(df: pl.DataFrame, key_columns: list[str]) -> DuplicateReport:
    keys = key_columns or list(df.columns)
    if df.height == 0 or not keys:
        return DuplicateReport(key_columns=key_columns, duplicate_row_count=0, group_count=0,
                               groups=[], groups_truncated=False)
    data = df.select(keys).with_row_index(_ROW)
    sizes = data.select(pl.len().over(keys).alias("__n__")).get_column("__n__")
    distinct_keys = data.select(keys).unique().height
    dup_rows = data.filter(sizes > 1)
    duplicate_row_count = df.height - distinct_keys
    if dup_rows.height == 0:
        return DuplicateReport(key_columns=key_columns, duplicate_row_count=duplicate_row_count,
                               group_count=0, groups=[], groups_truncated=False)
    grouped = (dup_rows.group_by(keys)
               .agg(pl.len().alias("__n__"), pl.col(_ROW).min().alias("__first__"),
                    pl.col(_ROW).sort().head(DUPLICATE_GROUP_ROWS_LIMIT).alias("__rows__"))
               .sort(["__n__", "__first__"], descending=[True, False]))
    dup_group_count = grouped.height
    groups = [
        DuplicateGroup(key={k: to_json_safe(row[k]) for k in keys},
                       row_indices=[int(i) for i in row["__rows__"]], count=int(row["__n__"]))
        for row in grouped.head(DUPLICATE_GROUPS_LIMIT).iter_rows(named=True)]
    return DuplicateReport(key_columns=key_columns, duplicate_row_count=duplicate_row_count,
                           group_count=dup_group_count, groups=groups,
                           groups_truncated=dup_group_count > DUPLICATE_GROUPS_LIMIT)


# ---------------------------------------------------------------- outliers
def find_outliers(name: str, values: np.ndarray, finite: np.ndarray, method: str,
                  threshold: float, diagnostics: list[Diagnostic]) -> ColumnOutliers:
    x = values[finite]
    meth = OutlierMethod(method=method, threshold=threshold)  # type: ignore[arg-type]
    empty = ColumnOutliers(column=name, method=meth, lower_bound=None, upper_bound=None,
                           outlier_count=0, outlier_row_indices=[], indices_truncated=False,
                           example_values=[])
    if x.size == 0:
        return empty
    if method == "iqr":
        q1, q3 = stats.quantiles(x, [0.25, 0.75])
        iqr = q3 - q1
        lo, hi = q1 - threshold * iqr, q3 + threshold * iqr
        flagged = finite & ((values < lo) | (values > hi))
    else:
        med = float(np.median(x))
        mad = float(np.median(np.abs(x - med)))
        if mad == 0:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="mad_zero", location={"column": name},
                message=(f"Column '{name}': median absolute deviation is 0 (at least half the values "
                         "are identical); the MAD outlier rule is undefined and flagged nothing.")))
            return empty
        with np.errstate(invalid="ignore"):
            z = MAD_CONSTANT * (values - med) / mad
        flagged = finite & (np.abs(z) > threshold)
        lo, hi = med - threshold * mad / MAD_CONSTANT, med + threshold * mad / MAD_CONSTANT
    idx = np.flatnonzero(flagged)
    return ColumnOutliers(
        column=name, method=meth, lower_bound=fnum(lo), upper_bound=fnum(hi),
        outlier_count=int(idx.size),
        outlier_row_indices=[int(i) for i in idx[:OUTLIER_INDICES_LIMIT]],
        indices_truncated=idx.size > OUTLIER_INDICES_LIMIT,
        example_values=[float(v) for v in values[idx[:OUTLIER_EXAMPLES_LIMIT]]])


# ---------------------------------------------------------------- correlations
def correlations(columns: list[str], arrays: dict[str, tuple[np.ndarray, np.ndarray, int]],
                 methods: list[str], cancel_check: CancelCheck = None) -> list[CorrelationMatrix]:
    k = len(columns)
    if not methods or k == 0:
        return []
    vals = [arrays[c][0] for c in columns]
    valid = [arrays[c][1] for c in columns]
    counts = [int(v.sum()) for v in valid]
    orders: list[np.ndarray | None] = [None] * k
    full_ranks: list[np.ndarray | None] = [None] * k
    if "spearman" in methods:
        for i in range(k):
            if cancel_check is not None:
                cancel_check()
            orders[i] = stats.sort_order(vals[i], valid[i])
            full_ranks[i] = stats.subset_ranks(vals[i], orders[i], valid[i])
    result: dict[str, list[list[float | None]]] = {
        m: [[None] * k for _ in range(k)] for m in methods}
    pair_counts = [[0] * k for _ in range(k)]
    for i in range(k):
        diag_ok = counts[i] >= stats.MIN_CORRELATION_PAIRS and not stats.is_constant(vals[i][valid[i]])
        pair_counts[i][i] = counts[i]
        for m in methods:
            result[m][i][i] = 1.0 if diag_ok else None

    def pair(i: int, j: int) -> tuple[int, int, int, float | None, float | None]:
        mask = valid[i] & valid[j]
        n = int(mask.sum())
        if n < stats.MIN_CORRELATION_PAIRS:
            return i, j, n, None, None
        all_rows = n == vals[i].size
        rp = rs = None
        if "pearson" in methods:
            x = vals[i] if all_rows else vals[i][mask]
            y = vals[j] if all_rows else vals[j][mask]
            rp = stats.pearson(x, y)
        if "spearman" in methods:
            ri, rj = full_ranks[i], full_ranks[j]
            oi, oj = orders[i], orders[j]
            assert ri is not None and rj is not None and oi is not None and oj is not None
            if n != counts[i]:  # pair sample is a strict subset: re-rank within it
                ri = stats.subset_ranks(vals[i], oi, mask)
            if n != counts[j]:
                rj = stats.subset_ranks(vals[j], oj, mask)
            rx, ry = (ri, rj) if all_rows else (ri[mask], rj[mask])
            rs = stats.pearson(rx, ry)
        return i, j, n, rp, rs

    # Pairs are independent and numpy releases the GIL in the heavy kernels, so a
    # small thread pool gives a near-linear speed-up. Results are deterministic.
    pairs = [(i, j) for i in range(k) for j in range(i + 1, k)]
    workers = max(1, min(CORRELATION_THREADS, os.cpu_count() or 1, len(pairs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = []
        for i, j in pairs:
            if cancel_check is not None:
                cancel_check()
            futures.append(pool.submit(pair, i, j))
        try:
            for fut in futures:
                if cancel_check is not None:
                    cancel_check()
                i, j, n, rp, rs = fut.result()
                pair_counts[i][j] = pair_counts[j][i] = n
                if "pearson" in methods:
                    result["pearson"][i][j] = result["pearson"][j][i] = rp
                if "spearman" in methods:
                    result["spearman"][i][j] = result["spearman"][j][i] = rs
        except BaseException:
            for fut in futures:
                fut.cancel()
            raise
    return [CorrelationMatrix(method=m, columns=list(columns), matrix=result[m],  # type: ignore[arg-type]
                              pair_counts=[row[:] for row in pair_counts]) for m in methods]


# ---------------------------------------------------------------- category variants
def category_variants(s: pl.Series) -> tuple[list[CategoryVariantGroup], bool]:
    non_null = s.drop_nulls()
    if non_null.len() == 0:
        return [], False
    vc = non_null.value_counts(name="__count__").rename({s.name: "__v__"})
    vc = vc.with_columns(__key__=normalized_keys(vc.get_column("__v__")))
    multi = vc.group_by("__key__").len().filter(pl.col("len") > 1).select("__key__")
    vc = vc.join(multi, on="__key__", how="semi")
    raw = vc.get_column("__v__").to_list()
    cnt = vc.get_column("__count__").to_list()
    buckets: dict[str, list[tuple[str, int]]] = {}
    for v, c in zip(raw, cnt, strict=True):
        buckets.setdefault(normalize_category(v), []).append((v, int(c)))
    groups = []
    for norm, items in buckets.items():
        if len(items) > 1:
            items.sort(key=lambda t: (-t[1], t[0]))
            groups.append((sum(c for _, c in items), norm, items))
    groups.sort(key=lambda g: (-g[0], g[1]))
    out = [CategoryVariantGroup(column=s.name, normalized=norm,
                                variants=[CategoryCount(value=v, count=c)
                                          for v, c in items[:VARIANT_GROUP_VALUES_LIMIT]])
           for _, norm, items in groups[:VARIANT_GROUPS_PER_COLUMN]]
    return out, len(groups) > VARIANT_GROUPS_PER_COLUMN


# ---------------------------------------------------------------- main
def _thresholds(request: DataQualityRequest, threshold: float) -> dict[str, Any]:
    return {
        "missing_warn_fraction": request.missing_warn_fraction,
        "missing_high_fraction": request.missing_high_fraction,
        "missing_definition": "null only; NaN/inf are values (excluded from numeric stats)",
        "std_ddof": 1,
        "quantile_method": "numpy.quantile method='linear' (numpy default, Hyndman-Fan type 7)",
        "skewness": "scipy.stats.skew(bias=False); null if n<3 or constant",
        "kurtosis": "scipy.stats.kurtosis(fisher=True, bias=False); null if n<4 or constant",
        "histogram_rule": "freedman_diaconis (h=2*IQR*n^(-1/3)); sturges (ceil(log2 n)+1) when IQR=0",
        "histogram_max_bins": stats.MAX_HISTOGRAM_BINS,
        "top_values_limit": TOP_VALUES_LIMIT,
        "top_values_low_cardinality_max": LOW_CARDINALITY_MAX,
        "missing_patterns_limit": MISSING_PATTERNS_LIMIT,
        "duplicate_key_columns": list(request.duplicate_key_columns),
        "duplicate_null_equality": "null == null and NaN == NaN when grouping",
        "duplicate_groups_limit": DUPLICATE_GROUPS_LIMIT,
        "duplicate_group_rows_limit": DUPLICATE_GROUP_ROWS_LIMIT,
        "duplicate_medium_fraction": DUPLICATE_MEDIUM_FRACTION,
        "outlier_method": request.outlier_method,
        "outlier_threshold": threshold,
        "outlier_rule": ("Tukey fences: Q1-k*IQR, Q3+k*IQR" if request.outlier_method == "iqr"
                         else "modified z-score 0.6745*(x-median)/MAD, |z|>cutoff (Iglewicz-Hoaglin)"),
        "mad_constant": MAD_CONSTANT,
        "outlier_indices_limit": OUTLIER_INDICES_LIMIT,
        "outlier_examples_limit": OUTLIER_EXAMPLES_LIMIT,
        "outlier_medium_fraction": OUTLIER_MEDIUM_FRACTION,
        "correlation_methods": list(request.correlation_methods),
        "correlation_observations": "pairwise complete (both values finite)",
        "correlation_min_pairs": stats.MIN_CORRELATION_PAIRS,
        "correlation_max_columns": CORRELATION_MAX_COLUMNS,
        "category_normalization": "' '.join(value.split()).casefold()",
        "category_variant_groups_per_column": VARIANT_GROUPS_PER_COLUMN,
        "category_variant_values_per_group": VARIANT_GROUP_VALUES_LIMIT,
        "high_cardinality_unique_fraction": HIGH_CARDINALITY_FRACTION,
        "high_cardinality_min_values": HIGH_CARDINALITY_MIN_VALUES,
        "constant_min_values": CONSTANT_MIN_VALUES,
    }


def analyze_quality(table: LoadedTable, request: DataQualityRequest, cancel_check: CancelCheck = None,
                    progress: Progress = None) -> DataQualityReport:
    """Compute a :class:`DataQualityReport` for ``table`` (see module docstring)."""
    started = time.perf_counter()
    df = table.df
    if request.table_id != table.table_id:
        raise ValidationFailed(
            f"Request is for table '{request.table_id}' but table '{table.table_id}' was loaded.",
            code="table_mismatch")
    if request.missing_warn_fraction > request.missing_high_fraction:
        raise ValidationFailed("missing_warn_fraction must be <= missing_high_fraction",
                               code="invalid_argument")
    key_columns = list(dict.fromkeys(request.duplicate_key_columns))
    unknown = [c for c in key_columns if c not in df.columns]
    if unknown:
        raise ValidationFailed(f"Unknown duplicate key column(s): {unknown}", code="unknown_column",
                               details={"unknown": unknown, "available": list(df.columns)})
    threshold = request.outlier_threshold or (
        DEFAULT_IQR_K if request.outlier_method == "iqr" else DEFAULT_MAD_CUTOFF)
    diagnostics: list[Diagnostic] = list(table.diagnostics)
    types = {c: table.column_types.get(c, InferredType.string) for c in df.columns}
    n_cols = len(df.columns)

    def step(i: int, message: str) -> None:
        if cancel_check is not None:
            cancel_check()
        if progress is not None:
            progress(min(0.95, i / max(n_cols + 4, 1)), message)

    columns: list[ColumnQuality] = []
    arrays: dict[str, tuple[np.ndarray, np.ndarray, int]] = {}
    outliers: list[ColumnOutliers] = []
    variants: list[CategoryVariantGroup] = []
    variant_truncated: list[str] = []
    for i, name in enumerate(df.columns):
        step(i, f"Profiling column '{name}'")
        s = df.get_column(name)
        numeric = None
        if types[name] in NUMERIC_TYPES and s.dtype.is_numeric():
            numeric = stats.numeric_arrays(s)
            arrays[name] = numeric
        columns.append(_column_quality(s, types[name], numeric))
        if numeric is not None:
            outliers.append(find_outliers(name, numeric[0], numeric[1], request.outlier_method,
                                          threshold, diagnostics))
        if types[name] is InferredType.string and s.dtype == pl.String:
            groups, truncated = category_variants(s)
            variants.extend(groups)
            if truncated:
                variant_truncated.append(name)

    step(n_cols, "Missing patterns")
    patterns, complete = _missing_patterns(df)
    step(n_cols + 1, "Duplicates")
    duplicates = find_duplicates(df, key_columns)
    step(n_cols + 2, "Correlations")
    corr_cols = list(arrays)
    if len(corr_cols) > CORRELATION_MAX_COLUMNS:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="correlation_columns_capped",
            message=(f"{len(corr_cols)} numeric columns; correlations use the first "
                     f"{CORRELATION_MAX_COLUMNS} only.")))
        corr_cols = corr_cols[:CORRELATION_MAX_COLUMNS]
    corr = correlations(corr_cols, arrays, list(dict.fromkeys(request.correlation_methods)),
                        cancel_check)
    for name in variant_truncated:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="category_variants_truncated", location={"column": name},
            message=f"Column '{name}': only the {VARIANT_GROUPS_PER_COLUMN} largest variant groups are listed."))

    step(n_cols + 3, "Findings")
    findings = _findings(table, request, threshold, columns, duplicates, outliers, variants, types)
    if progress is not None:
        progress(1.0, "Done")
    return DataQualityReport(
        table_id=table.table_id, row_count=df.height, column_count=n_cols, columns=columns,
        missing_patterns=patterns, complete_row_count=complete, duplicates=duplicates,
        outliers=outliers, correlations=corr, category_variants=variants, findings=findings,
        thresholds=_thresholds(request, threshold), diagnostics=diagnostics,
        elapsed_ms=(time.perf_counter() - started) * 1000.0, engine_version=ENGINE_VERSION)


# ---------------------------------------------------------------- findings
def _findings(table: LoadedTable, request: DataQualityRequest, threshold: float,
              columns: list[ColumnQuality], duplicates: DuplicateReport,
              outliers: list[ColumnOutliers], variants: list[CategoryVariantGroup],
              types: dict[str, InferredType]) -> list[QualityFinding]:
    out: list[QualityFinding] = []
    rows = table.df.height
    warn, high = request.missing_warn_fraction, request.missing_high_fraction

    for col in columns:  # missing values
        if col.null_count == 0 or col.null_fraction < warn:
            continue
        severity = "high" if col.null_fraction >= high else "medium"
        out.append(QualityFinding(
            finding_id=f"DQ-missing-{col.name}", category="missing_values", severity=severity,
            finding_class="confirmed", columns=[col.name],
            claim=(f"Column '{col.name}' has {col.null_count} missing (null) values out of {rows} rows "
                   f"({_pct(col.null_fraction)})."),
            method=(f"Null count / row count; severity 'high' at >= {high}, 'medium' at >= {warn}. "
                    "NaN is not counted as missing."),
            evidence={"null_count": col.null_count, "row_count": rows,
                      "null_fraction": col.null_fraction}))

    if duplicates.duplicate_row_count:  # duplicates
        frac = duplicates.duplicate_row_count / rows if rows else 0.0
        keyed = bool(duplicates.key_columns)
        what = (f"key column(s) {duplicates.key_columns}" if keyed else "all columns (exact row match)")
        out.append(QualityFinding(
            finding_id="DQ-duplicates-key" if keyed else "DQ-duplicates",
            category="duplicates", severity="medium" if frac >= DUPLICATE_MEDIUM_FRACTION else "low",
            finding_class="confirmed", columns=list(duplicates.key_columns or table.df.columns),
            claim=(f"{duplicates.duplicate_row_count} of {rows} rows ({_pct(frac)}) repeat an earlier "
                   f"row on {what}, in {duplicates.group_count} group(s)."),
            method=("Rows grouped on " + what + "; null equals null; count = rows - distinct keys. "
                    f"Severity 'medium' at >= {DUPLICATE_MEDIUM_FRACTION} of rows."),
            evidence={"duplicate_row_count": duplicates.duplicate_row_count,
                      "group_count": duplicates.group_count,
                      "largest_groups": [{"row_indices": g.row_indices[:10], "count": g.count}
                                         for g in duplicates.groups[:5]]}))

    for o in outliers:  # outliers
        if not o.outlier_count:
            continue
        col = next(c for c in columns if c.name == o.column)
        n = col.numeric.count if col.numeric else 0
        frac = o.outlier_count / n if n else 0.0
        if o.method.method == "iqr":
            method = (f"IQR rule (Tukey fences), k={threshold}: outside [Q1 - k*IQR, Q3 + k*IQR] = "
                      f"[{o.lower_bound}, {o.upper_bound}] (linear quantiles, finite values only).")
        else:
            method = (f"MAD modified z-score (Iglewicz-Hoaglin), cutoff={threshold}: "
                      f"|0.6745*(x-median)/MAD| > cutoff, i.e. outside [{o.lower_bound}, {o.upper_bound}].")
        out.append(QualityFinding(
            finding_id=f"DQ-outliers-{o.column}", category="outliers",
            severity="medium" if frac >= OUTLIER_MEDIUM_FRACTION else "low",
            finding_class="potential_problem", columns=[o.column],
            claim=(f"Column '{o.column}' has {o.outlier_count} value(s) outside the heuristic outlier "
                   f"bounds [{o.lower_bound}, {o.upper_bound}] ({_pct(frac)} of {n} numeric values). "
                   "Outliers may be valid values."),
            method=method,
            evidence={"lower_bound": o.lower_bound, "upper_bound": o.upper_bound,
                      "outlier_count": o.outlier_count, "row_indices": o.outlier_row_indices[:20],
                      "example_values": o.example_values}))

    by_col: dict[str, list[CategoryVariantGroup]] = {}
    for g in variants:
        by_col.setdefault(g.column, []).append(g)
    for name, groups in by_col.items():  # category inconsistency
        example = groups[0]
        out.append(QualityFinding(
            finding_id=f"DQ-category-{name}", category="category_inconsistency", severity="low",
            finding_class="potential_problem", columns=[name],
            claim=(f"Column '{name}' has {len(groups)} value group(s) that differ only in case or "
                   f"whitespace, e.g. {[v.value for v in example.variants[:5]]}."),
            method="Distinct values grouped by ' '.join(value.split()).casefold(); groups with >1 raw variant.",
            evidence={"group_count": len(groups),
                      "examples": [{"normalized": g.normalized,
                                    "variants": [v.model_dump() for v in g.variants[:5]]}
                                   for g in groups[:5]]}))

    for col in columns:  # constant columns
        non_null = col.row_count - col.null_count
        if col.distinct_count == 1 and non_null >= CONSTANT_MIN_VALUES:
            value = col.top_values[0].value if col.top_values else None
            out.append(QualityFinding(
                finding_id=f"DQ-constant-{col.name}", category="constant_column", severity="low",
                finding_class="confirmed", columns=[col.name],
                claim=(f"Column '{col.name}' has a single distinct value"
                       + (f" ('{value}')" if value is not None else "")
                       + f" across all {non_null} non-null rows."),
                method=f"distinct non-null count == 1 with >= {CONSTANT_MIN_VALUES} non-null values.",
                evidence={"distinct_count": 1, "non_null_count": non_null, "value": value}))

    mixed_diags = {(d.location or {}).get("column"): d for d in table.diagnostics
                   if d.code in ("mixed_types", "type_conversion_failed")}
    for col in columns:  # type mixture
        if types[col.name] is not InferredType.mixed:
            continue
        diag = mixed_diags.get(col.name)
        type_counts = (diag.location or {}).get("type_counts") if diag else None
        out.append(QualityFinding(
            finding_id=f"DQ-type-mixture-{col.name}", category="type_mixture", severity="medium",
            finding_class="confirmed", columns=[col.name],
            claim=(f"Column '{col.name}' contains values of several incompatible types"
                   + (f" {dict(sorted(type_counts.items()))}" if type_counts else "")
                   + "; it was analysed as text."),
            method="Per-value Python types of the source cells (loader); no coercion applied.",
            evidence={"type_counts": type_counts or {}}))

    for col in columns:  # high cardinality text
        non_null = col.row_count - col.null_count
        if (types[col.name] in TEXT_TYPES and non_null >= HIGH_CARDINALITY_MIN_VALUES
                and col.unique_fraction >= HIGH_CARDINALITY_FRACTION):
            out.append(QualityFinding(
                finding_id=f"DQ-high-cardinality-{col.name}", category="high_cardinality",
                severity="info", finding_class="confirmed", columns=[col.name],
                claim=(f"Column '{col.name}' has {col.distinct_count} distinct values among {non_null} "
                       f"non-null values ({_pct(col.unique_fraction)}): it behaves like an identifier "
                       "or free text, not a category."),
                method=(f"unique_fraction >= {HIGH_CARDINALITY_FRACTION} with >= "
                        f"{HIGH_CARDINALITY_MIN_VALUES} non-null text values."),
                evidence={"distinct_count": col.distinct_count, "non_null_count": non_null,
                          "unique_fraction": col.unique_fraction}))
    return out
