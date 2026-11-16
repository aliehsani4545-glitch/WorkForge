"""workload_distribution: per-entity aggregates and inequality statistics.

Definitions (x_i = aggregate of entity i, n = number of entities):

* aggregate ``sum`` / ``mean`` ignore null values (and need a numeric column);
  ``count`` counts non-null values. Rows with a null entity are excluded.
* mean, median, sample standard deviation (ddof = 1),
  CV = std / mean (undefined when mean <= 0),
  max/min ratio = max / min (undefined when min <= 0),
  Gini = sum_i sum_j |x_i - x_j| / (2 n^2 mean) (undefined when any x_i < 0
  or the total is 0).

"Uneven" is decided only by thresholds given as parameters: CONFIRMED if any
evaluable threshold is exceeded (strictly), CONTRADICTED if every given
threshold is evaluable and none is exceeded. Without thresholds, or when no
decision is possible because a metric is undefined, the statistics are
reported with REQUIRES_HUMAN_REVIEW.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import polars as pl

from app.engines.data_intelligence.stats import fnum
from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, VerificationContext
from ._common import as_text_key, entity_text, load, require_columns, require_numeric, table_ref

MAX_ENTITIES_LISTED = 200


def gini(x: np.ndarray) -> float | None:
    """Gini coefficient of non-negative values (O(n log n) form of the mean-difference definition)."""
    n = x.size
    if n == 0 or np.any(x < 0):
        return None
    total = float(x.sum())
    if total == 0:
        return None
    s = np.sort(x)
    i = np.arange(1, n + 1)
    return float((2.0 * np.sum(i * s) - (n + 1) * total) / (n * total))


def distribution_stats(values: np.ndarray) -> dict[str, float | int | None]:
    n = int(values.size)
    mean = float(values.mean())
    std = float(values.std(ddof=1)) if n >= 2 else None
    vmin, vmax = float(values.min()), float(values.max())
    return {
        "n_entities": n,
        "total": fnum(values.sum()),
        "mean": fnum(mean),
        "median": fnum(np.median(values)),
        "std": fnum(std),
        "cv": fnum(std / mean) if std is not None and mean > 0 else None,
        "min": fnum(vmin),
        "max": fnum(vmax),
        "max_to_min_ratio": fnum(vmax / vmin) if vmin > 0 else None,
        "gini": fnum(gini(values)),
    }


def run(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    ent_col, val_col, agg = params["entity_column"], params["value_column"], params["aggregate"]
    cv_t = params.get("cv_threshold")
    ratio_t = params.get("max_to_min_ratio_threshold")
    conds = ([f"CV > {cv_t}"] if cv_t is not None else []) + (
        [f"max/min ratio > {ratio_t}"] if ratio_t is not None else [])
    prop = (f"Workload ({agg} of {val_col} per {ent_col}) is unevenly distributed"
            + (": " + " or ".join(conds) if conds else ""))
    table = load(ctx, params)
    require_columns(table, [ent_col, val_col])
    if agg != "count":
        require_numeric(table, val_col)
    refs = [table_ref(params, column=ent_col), table_ref(params, column=val_col)]
    df = table.df.select(pl.col(ent_col).alias("__e__"), pl.col(val_col).alias("__v__"))
    null_entities = int(df.get_column("__e__").null_count())
    df = df.filter(pl.col("__e__").is_not_null())
    limitations = [f"Rows with a null {ent_col!r} are excluded ({null_entities} rows)."] if null_entities else []
    missing_entities: list[str] = []
    if params.get("entities"):
        wanted: set[str] = set()
        for v in params["entities"]:
            wanted.update({str(v), entity_text(v)})
        keys = as_text_key(df.get_column("__e__"))
        df = df.filter(keys.is_in(sorted(wanted)))
        present = set(as_text_key(df.get_column("__e__")).unique().to_list())
        missing_entities = [entity_text(v) for v in params["entities"]
                            if str(v) not in present and entity_text(v) not in present]
        if missing_entities:
            limitations.append(f"Requested entities not present in the data (not counted as zero): "
                               f"{missing_entities[:50]!r}")
    # Null values are missing, not zero: drop them first so an entity with only nulls is excluded
    # (and reported) for every aggregate instead of entering the distribution with 0.
    null_values = int(df.get_column("__v__").null_count())
    entities_before = df.select(pl.col("__e__").n_unique()).item() if df.height else 0
    df = df.filter(pl.col("__v__").is_not_null())
    if null_values:
        limitations.append(f"Rows with a null {val_col!r} are excluded ({null_values} rows); missing values are "
                           "not treated as zero.")
    if agg == "sum":
        expr = pl.col("__v__").sum()
    elif agg == "mean":
        expr = pl.col("__v__").mean()
    else:
        expr = pl.col("__v__").count()
    per = df.group_by("__e__").agg(expr.alias("__a__")).filter(pl.col("__a__").is_not_null())
    per = per.sort(["__a__", "__e__"], descending=[True, False])
    dropped = entities_before - per.height
    if dropped:
        limitations.append(f"{dropped} entities have only null {val_col!r} values and are excluded.")
    entities = [to_json_safe(e) for e in per.get_column("__e__").to_list()]
    values = per.get_column("__a__").cast(pl.Float64).to_numpy()
    details: dict[str, Any] = {"aggregate": agg, "rows_used": df.height, "null_entity_rows": null_entities,
                               "null_value_rows": null_values, "entities_excluded_all_null": dropped,
                               "missing_requested_entities": missing_entities[:50]}
    if values.size and not np.all(np.isfinite(values)):
        raise NotVerifiable("Some per-entity aggregates are not finite (NaN or infinite values in the data).",
                            [f"Clean non-finite values in {val_col!r}"], tested_proposition=prop,
                            calculation_details=details, data_references=refs, limitations=limitations)
    if values.size < 2:
        raise NotVerifiable(f"Fewer than 2 entities ({values.size}) have a {agg} of {val_col!r}; a distribution "
                            "cannot be assessed.", ["Data for at least 2 entities is required"],
                            tested_proposition=prop, calculation_details=details, data_references=refs,
                            limitations=limitations)
    st = distribution_stats(values)
    details["statistics"] = st
    st_ext = dict(st)
    st_ext["min_entity"] = entities[-1]
    st_ext["max_entity"] = entities[0]
    per_entity = [{"entity": e, "value": fnum(v)} for e, v in zip(entities, values.tolist())]
    evidence = [ev("Distribution statistics", st_ext),
                ev(f"Per-entity {agg} of {val_col} (descending, max {MAX_ENTITIES_LISTED})",
                   per_entity[:MAX_ENTITIES_LISTED])]
    if len(per_entity) > MAX_ENTITIES_LISTED:
        limitations.append(f"Only the first {MAX_ENTITIES_LISTED} of {len(per_entity)} entities are listed.")
    limitations.append("Statistics describe the recorded data only; they do not establish why workload differs.")
    summary = (f"n={st['n_entities']}, mean={st['mean']:.6g}, std={_g(st['std'])}, CV={_g(st['cv'])}, "
               f"max/min={_g(st['max_to_min_ratio'])}, Gini={_g(st['gini'])}")
    base = dict(tested_proposition=prop, evidence=evidence, calculation_details=details, data_references=refs,
                limitations=limitations)
    if not conds:
        return MethodResult(status=S.REQUIRES_HUMAN_REVIEW, status_reason=(
            f"Statistics computed ({summary}). Whether this is 'uneven' requires a defined threshold "
            "(cv_threshold and/or max_to_min_ratio_threshold); none was given."),
            additional_requirements=["Assign cv_threshold and/or max_to_min_ratio_threshold to decide 'uneven'"],
            **base)
    checks: list[dict[str, Any]] = []
    if cv_t is not None:
        checks.append({"metric": "cv", "threshold": cv_t, "value": st["cv"],
                       "exceeded": None if st["cv"] is None else st["cv"] > cv_t})
    if ratio_t is not None:
        checks.append({"metric": "max_to_min_ratio", "threshold": ratio_t, "value": st["max_to_min_ratio"],
                       "exceeded": None if st["max_to_min_ratio"] is None else st["max_to_min_ratio"] > ratio_t})
    criteria = {"rule": "CONFIRMED if any given threshold is strictly exceeded; CONTRADICTED if none is",
                "cv_threshold": cv_t, "max_to_min_ratio_threshold": ratio_t, "checks": checks}
    exceeded = [c for c in checks if c["exceeded"] is True]
    undefined = [c for c in checks if c["exceeded"] is None]
    if exceeded:
        what = ", ".join(f"{c['metric']}={c['value']:.6g} > {c['threshold']}" for c in exceeded)
        return MethodResult(status=S.CONFIRMED, criteria=criteria,
                            status_reason=f"Threshold exceeded: {what} ({summary}).", **base)
    if undefined:
        what = ", ".join(c["metric"] for c in undefined)
        return MethodResult(status=S.REQUIRES_HUMAN_REVIEW, criteria=criteria, status_reason=(
            f"No given threshold is exceeded, but {what} is undefined for this data (mean <= 0 or min <= 0), so "
            f"the criterion cannot decide ({summary})."),
            additional_requirements=["Use a threshold whose metric is defined for this data"], **base)
    what = ", ".join(f"{c['metric']}={c['value']:.6g} <= {c['threshold']}" for c in checks)
    return MethodResult(status=S.CONTRADICTED, criteria=criteria,
                        status_reason=f"No threshold exceeded: {what} ({summary}).", **base)


def _g(v: float | int | None) -> str:
    return "undefined" if v is None or (isinstance(v, float) and not math.isfinite(v)) else f"{v:.6g}"
