"""Descriptive, distribution, frequency, aggregation, outlier, missing-data and quality-indicator analyses."""

from __future__ import annotations

import math
import warnings
from collections import Counter
from typing import Any

import numpy as np
import polars as pl
from scipy import stats as st

from app.engines.datasets import LoadedTable
from app.models.files import InferredType
from app.models.statistics import (AssumptionStatus, Chart, Point, Series, StatisticsRequest, VariableSummary)

from .common import (AnalysisError, Builder, CancelCheck, Progress, adjust_pvalues, box, captured_warnings, clean,
                     col_key, describe, fmt, fmt_p, histogram, normality_check, numeric, quantile, require_column,
                     test_result, text_values, thin, value_key, SHAPIRO_MAX_N)

DESCRIBE_COLUMNS = [("column", "Column", "text"), ("n", "n", "integer"), ("missing", "Excluded", "integer"),
                    ("mean", "Mean", "number"), ("std", "Std dev", "number"), ("se", "Std error", "number"),
                    ("ci_low", "CI low", "number"), ("ci_high", "CI high", "number"), ("min", "Min", "number"),
                    ("q1", "Q1", "number"), ("median", "Median", "number"), ("q3", "Q3", "number"),
                    ("max", "Max", "number"), ("iqr", "IQR", "number"), ("skewness", "Skewness", "number"),
                    ("kurtosis", "Excess kurtosis", "number"), ("cv", "CV", "number")]
METRIC_STATS = {"n": ("n", "measured"), "mean": ("Mean", "calculated"), "std": ("Standard deviation", "calculated"),
                "se": ("Standard error of the mean", "estimated"), "ci_low": ("Mean CI lower", "estimated"),
                "ci_high": ("Mean CI upper", "estimated"), "min": ("Minimum", "measured"),
                "q1": ("First quartile", "calculated"), "median": ("Median", "calculated"),
                "q3": ("Third quartile", "calculated"), "max": ("Maximum", "measured"), "iqr": ("IQR", "calculated"),
                "skewness": ("Skewness", "calculated"), "kurtosis": ("Excess kurtosis", "calculated"),
                "cv": ("Coefficient of variation", "calculated"), "sum": ("Sum", "calculated")}


def _tick(progress: Progress, cancel: CancelCheck, i: int, total: int, label: str) -> None:
    if cancel:
        cancel()
    if progress:
        progress(i / max(1, total), label)


# ---------------------------------------------------------------- descriptive
def descriptive(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    conf = req.options.confidence
    rows = []
    for i, name in enumerate(req.variables):
        _tick(progress, cancel, i, len(req.variables), f"Describing {name}")
        col = numeric(table, name)
        if not col.usable:
            b.skipped.append(name)
            b.variables.append(col.summary("variable"))
            b.finding("limitation", f"'{name}' was skipped: {col.reason}. Use a frequency analysis for categorical data.",
                      severity="low", columns=[name])
            continue
        b.variables.append(col.summary("variable"))
        b.exclusions(col)
        d = describe(col.values, conf)
        rows.append({"column": name, "missing": col.total - col.n, **d})
        ck = col_key(name)
        for stat, (label, basis) in METRIC_STATS.items():
            b.metric(f"{ck}.{stat}", f"{label} of {name}", d.get(stat), basis=basis, group=name)
        b.metric(f"{ck}.missing", f"Excluded values of {name}", col.total - col.n, basis="measured", group=name)
        if col.n:
            b.chart(Chart(id=f"hist-{len(b.charts)}", kind="histogram", title=f"Distribution of {name}", x_label=name,
                          y_label="Count", bins=histogram(col.values, req.options.bins)))
        if col.n < 2:
            b.finding("limitation", f"'{name}' has {col.n} usable value(s): standard deviation and intervals are not "
                                    "computable.", severity="medium", columns=[name])
            continue
        b.finding("calculation", f"'{name}': mean {fmt(d['mean'])} (std dev {fmt(d['std'])}, n = {col.n}); "
                                 f"median {fmt(d['median'])}, IQR {fmt(d['q1'])} to {fmt(d['q3'])}. "
                                 f"{int(conf * 100)}% CI for the mean: {fmt(d['ci_low'])} to {fmt(d['ci_high'])}.",
                  columns=[name])
        if col.n < 30:
            b.finding("limitation", f"'{name}': n = {col.n} (< 30). The t-based interval assumes approximately normal "
                                    "values; with small samples it is sensitive to skew and outliers.",
                      severity="low", columns=[name])
        sk = d["skewness"]
        if sk is not None and abs(sk) >= 1:
            b.finding("inference", f"'{name}' is strongly {'right' if sk > 0 else 'left'}-skewed (skewness {fmt(sk, 3)}); "
                                   "the median describes a typical value better than the mean.", severity="low", columns=[name])
    if b.charts or rows:
        boxes = [box(r["column"], numeric(table, r["column"]).values) for r in rows if r["n"]]
        if boxes:
            b.chart(Chart(id="box", kind="box", title="Box plots (whiskers at 1.5 IQR)", boxes=boxes))
    b.table("descriptive", "Descriptive statistics", DESCRIBE_COLUMNS, rows)
    if not rows:
        raise AnalysisError("None of the selected variables is numeric")
    b.method("Missing, non-finite and non-numeric values are excluded per column (available-case), never replaced by 0.")
    b.method("Standard deviation uses n - 1 (sample). Quartiles use linear interpolation (numpy default, Hyndman-Fan type 7).")
    b.method(f"The {int(conf * 100)}% confidence interval for the mean is mean +/- t(n-1) x SE, assuming independent, "
             "approximately normal observations.")
    b.method("Skewness is the adjusted Fisher-Pearson coefficient; kurtosis is bias-corrected excess kurtosis "
             "(scipy.stats.skew / kurtosis with bias=False). CV = std dev / |mean|, meaningful only for ratio-scale data.")
    b.summary_parts.append(f"{len(rows)} numeric variable(s) described")


# ---------------------------------------------------------------- distribution
_DIST_LABEL = {"norm": "Normal", "lognorm": "Log-normal", "expon": "Exponential", "gamma": "Gamma",
               "weibull_min": "Weibull", "uniform": "Uniform"}


def _fit(name: str, x: np.ndarray) -> tuple[tuple[float, ...], int] | str:
    """MLE parameters and number of free parameters, or a reason the family does not apply."""
    if name in ("lognorm", "gamma", "weibull_min") and np.any(x <= 0):
        return "requires all values > 0 (location fixed at 0)"
    if name == "expon" and np.any(x < 0):
        return "requires all values >= 0 (location fixed at 0)"
    dist = getattr(st, name)
    if name == "norm":
        return (float(np.mean(x)), float(np.std(x, ddof=0))), 2
    if name == "uniform":
        return (float(x.min()), float(np.ptp(x))), 2
    if name == "expon":
        return (0.0, float(np.mean(x))), 1
    params = dist.fit(x, floc=0)
    return tuple(float(p) for p in params), 2


def distribution(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    name = req.variables[0]
    col = numeric(table, name)
    b.variables.append(col.summary("variable"))
    if not col.usable:
        raise AnalysisError(col.reason or f"'{name}' is not numeric")
    b.exclusions(col)
    x = col.values
    n = x.size
    if n < 8:
        raise AnalysisError(f"Distribution fitting needs at least 8 values; '{name}' has {n}")
    if np.ptp(x) == 0:
        raise AnalysisError(f"All values of '{name}' are equal; there is no distribution to fit")
    alpha = req.options.alpha
    bins = histogram(x, req.options.bins)
    fits = []
    curves: list[Series] = []
    grid = np.linspace(float(x.min()), float(x.max()), 120)
    width = (bins[0].upper - bins[0].lower) if bins else 1.0
    for i, dname in enumerate(req.options.distributions):
        _tick(progress, cancel, i, len(req.options.distributions) + 2, f"Fitting {_DIST_LABEL[dname]}")
        with captured_warnings(b.lib_warnings):
            res = _fit(dname, x)
        if isinstance(res, str):
            fits.append({"distribution": _DIST_LABEL[dname], "applicable": "no", "note": res})
            continue
        params, k = res
        dist = getattr(st, dname)(*params)
        with np.errstate(all="ignore"):
            ll = float(np.sum(dist.logpdf(x)))
        ks = st.kstest(x, dist.cdf)
        fits.append({"distribution": _DIST_LABEL[dname], "applicable": "yes", "params": ", ".join(f"{p:.4g}" for p in params),
                     "log_likelihood": ll, "aic": 2 * k - 2 * ll if math.isfinite(ll) else None,
                     "bic": k * math.log(n) - 2 * ll if math.isfinite(ll) else None,
                     "ks_statistic": float(ks.statistic), "ks_p": float(ks.pvalue), "note": None})
        with np.errstate(all="ignore"):
            curves.append(Series(name=_DIST_LABEL[dname], style="line",
                                 points=[Point(x=float(g), y=float(v)) for g, v in zip(grid, dist.pdf(grid) * n * width)
                                         if math.isfinite(float(v))]))
    ok = sorted([f for f in fits if f.get("aic") is not None], key=lambda f: f["aic"])
    for rank, f in enumerate(ok, start=1):
        f["rank"] = rank
    b.table("fits", "Fitted distributions (maximum likelihood), ranked by AIC",
            [("rank", "Rank", "integer"), ("distribution", "Distribution", "text"), ("applicable", "Applicable", "text"),
             ("params", "Parameters (scipy order)", "text"), ("log_likelihood", "Log-likelihood", "number"),
             ("aic", "AIC", "number"), ("bic", "BIC", "number"), ("ks_statistic", "KS D", "number"),
             ("ks_p", "KS p (optimistic)", "p_value"), ("note", "Note", "text")],
            sorted(fits, key=lambda f: (f.get("rank") or 99, f["distribution"])))
    b.chart(Chart(id="hist", kind="histogram", title=f"Distribution of {name} with fitted densities", x_label=name,
                  y_label="Count", bins=bins, series=curves or None,
                  note="Curves are fitted densities scaled to counts (n x bin width)."))
    ck = col_key(name)
    if ok:
        best = ok[0]
        b.metric(f"{ck}.best_fit", f"Best-fitting distribution of {name} (AIC)", best["distribution"], basis="estimated", group=name)
        b.finding("inference", f"Among the families tried, {best['distribution']} fits '{name}' best by AIC "
                               f"({fmt(best['aic'])}). AIC compares the candidates only; it does not show that any of "
                               "them is the true distribution.", columns=[name])
        if len(ok) > 1 and ok[1]["aic"] - best["aic"] < 2:
            b.finding("limitation", f"{ok[1]['distribution']} is within 2 AIC units of the best fit; the data do not "
                                    "clearly distinguish them.", severity="low", columns=[name])
    # Normality tests
    _tick(progress, cancel, len(req.options.distributions), len(req.options.distributions) + 2, "Testing normality")
    _normality_tests(x, name, alpha, b)
    # Q-Q plot against the normal
    idx = thin(n, 500)
    xs = np.sort(x)
    pp = (np.arange(1, n + 1) - 0.5) / n
    theo = st.norm.ppf(pp)
    mu, sd = float(np.mean(x)), float(np.std(x, ddof=1))
    b.chart(Chart(id="qq", kind="qq", title=f"Normal Q-Q plot of {name}", x_label="Theoretical normal quantile",
                  y_label=name, series=[
                      Series(name="Sample", style="points", points=[Point(x=float(theo[i]), y=float(xs[i])) for i in idx]),
                      Series(name="Normal reference", style="dashed",
                             points=[Point(x=float(theo[0]), y=mu + sd * float(theo[0])),
                                     Point(x=float(theo[-1]), y=mu + sd * float(theo[-1]))])]))
    b.method("Parameters are maximum-likelihood estimates (scipy.stats <dist>.fit). Log-normal, gamma and Weibull fix the "
             "location at 0; the exponential uses location 0 and scale = mean; normal and uniform use closed-form MLE.")
    b.method("AIC = 2k - 2 ln L and BIC = k ln n - 2 ln L, where k counts free parameters. Lower is better; differences "
             "under 2 are not meaningful.")
    b.method("KS p-values are computed against the fitted distribution with parameters estimated from the same data, "
             "which makes them too large (optimistic). Use them to rank, not to accept a distribution.")
    b.summary_parts.append(f"{len(ok)} distribution(s) fitted to {name} (n = {n})")


def _normality_tests(x: np.ndarray, name: str, alpha: float, b: Builder) -> None:
    n = x.size
    note_power = f" With n = {n} the test has low power." if n < 20 else (
        " With large n, even trivial deviations from normality are significant." if n > 1000 else "")
    if 3 <= n <= SHAPIRO_MAX_N:
        w, p = st.shapiro(x)
        b.test(test_result(id="shapiro", name="Shapiro-Wilk normality test", method="scipy.stats.shapiro",
                           null_hypothesis=f"'{name}' comes from a normal distribution", statistic_name="W",
                           statistic=w, p_value=p, alpha=alpha, n=n, assumptions=[],
                           interpretation=("No evidence against normality" if p >= alpha else "Evidence against normality")
                           + f" (p = {fmt_p(float(p))})." + note_power))
    if n >= 8:
        with captured_warnings(b.lib_warnings):
            k2, p = st.normaltest(x)
        b.test(test_result(id="dagostino", name="D'Agostino-Pearson K² test", method="scipy.stats.normaltest",
                           null_hypothesis=f"'{name}' comes from a normal distribution", statistic_name="K²",
                           statistic=k2, p_value=p, df=2, alpha=alpha, n=n, recommended=n >= 20,
                           assumptions=[] if n >= 20 else [
                               _assume("n >= 20 for the kurtosis test", AssumptionStatus.violated, f"n = {n}")],
                           interpretation=("No evidence against normality" if p >= alpha else "Evidence against normality")
                           + f" (p = {fmt_p(float(p))})." + note_power))
    ad = st.anderson(x, "norm", method="interpolate")
    b.test(test_result(id="anderson", name="Anderson-Darling normality test",
                       method="scipy.stats.anderson(dist='norm', method='interpolate')",
                       null_hypothesis=f"'{name}' comes from a normal distribution", statistic_name="A²",
                       statistic=ad.statistic, p_value=ad.pvalue, alpha=alpha, n=n, recommended=False, assumptions=[],
                       interpretation="p-value interpolated from tabulated critical values (between 0.01 and 0.15; "
                                      "values at the ends are bounds)."))
    pvals = [t.p_value for t in b.tests]
    if len(pvals) > 1:
        b.finding("limitation", "Several normality tests are shown; they test the same hypothesis and should not be "
                                "shopped for the preferred answer. Shapiro-Wilk is the reference for n <= 5000.",
                  severity="info", columns=[name])
    rejected = [t.name for t in b.tests if t.p_value is not None and t.p_value < alpha]
    if rejected:
        b.finding("inference", f"'{name}': {', '.join(rejected)} reject normality at alpha = {alpha}.", columns=[name])
    else:
        b.finding("inference", f"'{name}': no normality test rejects normality at alpha = {alpha}. That is not proof of "
                               "normality.", columns=[name])
    b.metric(f"{col_key(name)}.shapiro_p", f"Shapiro-Wilk p of {name}", b.tests[0].p_value if b.tests and b.tests[0].id == "shapiro" else None,
             basis="estimated", group=name)


def _assume(text: str, status: AssumptionStatus, detail: str):
    from app.models.statistics import AssumptionCheck
    return AssumptionCheck(assumption=text, status=status, detail=detail)


# ---------------------------------------------------------------- frequency
def frequency(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    limit = req.options.max_categories
    for i, name in enumerate(req.variables):
        _tick(progress, cancel, i, len(req.variables), f"Counting {name}")
        s = require_column(table, name)
        inferred = table.column_types.get(name, InferredType.empty)
        total, missing = s.len(), s.null_count()
        b.variables.append(VariableSummary(name=name, role="variable", inferred_type=inferred, total=total,
                                           used=total - missing, missing=missing))
        col = numeric(table, name) if inferred in (InferredType.integer, InferredType.float) else None
        binned = col is not None and req.options.bins is not None
        if binned:
            assert col is not None
            bins = histogram(col.values, req.options.bins)
            items = [(f"[{fmt(h.lower)}, {fmt(h.upper)}{']' if j == len(bins) - 1 else ')'}", h.count) for j, h in enumerate(bins)]
            valid = col.n
            extra = col.non_finite
        else:
            labels = text_values(s)
            counts = Counter(v for v in labels if v is not None)
            items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            valid = total - missing
            extra = 0
        shown, rest = items[:limit], items[limit:]
        rows: list[dict[str, Any]] = []
        cum = 0
        for label, c in shown:
            cum += c
            rows.append({"value": label, "count": c, "percent_valid": c / valid if valid else None,
                         "percent_total": c / total if total else None,
                         "cumulative_percent_valid": cum / valid if valid else None})
        if rest:
            oc = sum(c for _, c in rest)
            rows.append({"value": f"(other: {len(rest)} values)", "count": oc, "percent_valid": oc / valid if valid else None,
                         "percent_total": oc / total if total else None, "cumulative_percent_valid": None})
        if missing:
            rows.append({"value": "(missing)", "count": missing, "percent_valid": None,
                         "percent_total": missing / total if total else None, "cumulative_percent_valid": None})
        if extra:
            rows.append({"value": "(NaN / infinite)", "count": extra, "percent_valid": None,
                         "percent_total": extra / total if total else None, "cumulative_percent_valid": None})
        b.table(f"freq-{i}", f"Frequencies of {name}" + (" (binned)" if binned else ""),
                [("value", "Value", "text"), ("count", "Count", "integer"), ("percent_valid", "% of valid", "percent"),
                 ("percent_total", "% of all rows", "percent"), ("cumulative_percent_valid", "Cumulative % of valid", "percent")],
                rows, note="Missing values are listed separately and excluded from '% of valid'.")
        b.chart(Chart(id=f"bar-{i}", kind="bar", title=f"Frequencies of {name}", x_label=name, y_label="Count",
                      bars=[{"label": lbl, "value": c} for lbl, c in shown[:30]],
                      note=f"Top {min(30, len(shown))} of {len(items)} values" if len(items) > 30 else None))
        ck = col_key(name)
        distinct = len(items)
        b.metric(f"{ck}.distinct", f"Distinct values of {name}", distinct if not binned else None, basis="measured", group=name)
        b.metric(f"{ck}.missing", f"Missing values of {name}", missing, basis="measured", group=name)
        if items and not binned:
            top_c = items[0][1]
            modes = [lbl for lbl, c in items if c == top_c]
            probs = np.array([c for _, c in items], dtype=float) / valid
            entropy = float(-np.sum(probs * np.log2(probs)))
            b.metric(f"{ck}.mode", f"Mode of {name}", modes[0] if len(modes) == 1 else None, basis="measured", group=name,
                     note=None if len(modes) == 1 else f"{len(modes)} values tie for the mode")
            b.metric(f"{ck}.mode_share", f"Share of the most frequent value of {name}", top_c / valid, basis="calculated", group=name)
            b.metric(f"{ck}.entropy_bits", f"Shannon entropy of {name}", entropy, unit="bits", basis="calculated", group=name)
            b.finding("fact", f"'{name}': {distinct} distinct value(s) among {valid} non-missing; most frequent "
                              f"{', '.join(repr(m) for m in modes[:5])} ({top_c}, {top_c / valid:.1%}).", columns=[name])
        if missing:
            b.finding("fact", f"'{name}': {missing} of {total} values missing ({missing / total:.1%}).",
                      severity="medium" if missing / total >= 0.05 else "low", columns=[name])
        if not binned and distinct > 0.9 * valid and valid >= 20:
            b.finding("limitation", f"'{name}' is almost unique per row ({distinct} distinct of {valid}); a frequency "
                                    "table says little. For numbers, set histogram bins to tabulate ranges.",
                      severity="low", columns=[name])
    b.method("Counts are exact. Values are compared as displayed text (numbers without trailing .0); case and spacing "
             "differences are distinct values (Data Intelligence reports such variants).")
    b.method("Shannon entropy H = -sum p log2 p over non-missing values; 0 = one value, log2(k) = k equally common values.")
    b.summary_parts.append(f"frequency tables for {len(req.variables)} column(s)")


# ---------------------------------------------------------------- aggregate
_AGG_LABEL = {"count": "Count", "mean": "Mean", "median": "Median", "sum": "Sum", "min": "Min", "max": "Max", "std": "Std dev"}


def aggregate(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    keys = req.group_by
    for k in keys:
        s = require_column(table, k)
        b.variables.append(VariableSummary(name=k, role="group", inferred_type=table.column_types.get(k, InferredType.empty),
                                           total=s.len(), used=s.len(), missing=s.null_count()))
    cols: list[tuple[str, np.ndarray]] = []
    height = table.df.height
    for name in req.variables:
        col = numeric(table, name)
        b.variables.append(col.summary("value"))
        if not col.usable:
            b.skipped.append(name)
            b.finding("limitation", f"'{name}' was skipped: {col.reason}.", severity="low", columns=[name])
            continue
        b.exclusions(col)
        full = np.full(height, np.nan)
        full[col.rows] = col.values
        cols.append((name, full))
    if req.variables and not cols:
        raise AnalysisError("None of the value columns is numeric")
    key_labels = {k: text_values(require_column(table, k)) for k in keys}
    groups: dict[tuple, list[int]] = {}
    for r in range(height):
        groups.setdefault(tuple(key_labels[k][r] for k in keys), []).append(r)
    order = sorted(groups, key=lambda t: tuple((v is None, v or "") for v in t))
    aggs = req.options.aggregations
    rows = []
    for gi, g in enumerate(order):
        if gi % 200 == 0:
            _tick(progress, cancel, gi, len(order), "Aggregating")
        idx = np.array(groups[g])
        row: dict[str, Any] = {k: ("(missing)" if v is None else v) for k, v in zip(keys, g)}
        row["rows"] = len(idx)
        for name, full in cols:
            vals = full[idx]
            vals = vals[np.isfinite(vals)]
            d = describe(vals)
            for a in aggs:
                v = vals.size if a == "count" else d[a] if a != "sum" else (d["sum"] if vals.size else None)
                row[f"{name}::{a}"] = v
        rows.append(row)
    columns = [(k, k, "text") for k in keys] + [("rows", "Rows", "integer")]
    for name, _ in cols:
        for a in aggs:
            columns.append((f"{name}::{a}", f"{_AGG_LABEL[a]} of {name}", "integer" if a == "count" else "number"))
    shown = rows[:1000]
    b.table("aggregate", "Aggregation by " + ", ".join(keys), columns, shown,
            note=f"First 1000 of {len(rows)} groups" if len(rows) > 1000 else None)
    for row in shown[:200]:
        gk = ":".join(f"{col_key(k)}:{value_key(row[k] if row[k] != '(missing)' else None)}" for k in keys)
        b.metric(f"group:{gk}.rows", f"Rows where {', '.join(f'{k} = {row[k]}' for k in keys)}", row["rows"],
                 basis="measured", group=", ".join(str(row[k]) for k in keys))
        for name, _ in cols:
            for a in aggs:
                b.metric(f"{col_key(name)}.{a}:{gk}", f"{_AGG_LABEL[a]} of {name} where "
                         + ", ".join(f"{k} = {row[k]}" for k in keys), row[f"{name}::{a}"],
                         basis="measured" if a in ("count", "min", "max") else "calculated", group=name)
    if len(keys) == 1:
        if cols:
            name, a = cols[0][0], next((a for a in aggs if a != "count"), aggs[0])
            title = f"{_AGG_LABEL[a]} of {name} by {keys[0]}"
            bars = [{"label": str(r[keys[0]]), "value": r[f"{name}::{a}"]} for r in shown[:30]]
        else:
            title, bars = f"Rows by {keys[0]}", [{"label": str(r[keys[0]]), "value": r["rows"]} for r in shown[:30]]
        b.chart(Chart(id="bar", kind="bar", title=title, x_label=keys[0], bars=bars,
                      note=f"First 30 of {len(rows)} groups" if len(rows) > 30 else None))
    if any(None in g for g in order):
        b.finding("fact", "Rows with a missing group value form their own group '(missing)'; they are not dropped.",
                  columns=list(keys))
    empty = [r for r in rows for name, _ in cols if r.get(f"{name}::count", 1) == 0]
    if empty:
        b.finding("fact", f"{len(empty)} group/column combination(s) have no usable value; their statistics are shown "
                          "as not computable (never as 0).", severity="low")
    small = sum(1 for r in rows if r["rows"] < 5)
    if small:
        b.finding("limitation", f"{small} group(s) have fewer than 5 rows; their statistics are unstable.", severity="low",
                  columns=list(keys))
    b.finding("fact", f"{len(rows)} group(s) from {height} rows.", columns=list(keys))
    b.method("Groups are formed by exact (text) values of the grouping columns; a missing key is its own group.")
    b.method("Each statistic uses the finite numeric values of that group only. 'Count' counts usable values; "
             "'Rows' counts rows in the group. A group with no usable value has no sum, mean or other statistic.")
    b.summary_parts.append(f"{len(rows)} groups by {', '.join(keys)}")


# ---------------------------------------------------------------- outliers
def outlier_bounds(x: np.ndarray, method: str, thr: float) -> tuple[np.ndarray, float | None, float | None, str]:
    """Boolean mask of outliers, bounds and a method description."""
    if method == "iqr":
        q1, q3 = np.quantile(x, [0.25, 0.75])
        lo, hi = q1 - thr * (q3 - q1), q3 + thr * (q3 - q1)
        return (x < lo) | (x > hi), float(lo), float(hi), f"Tukey fences: below Q1 - {thr} IQR or above Q3 + {thr} IQR"
    if method == "mad":
        med = float(np.median(x))
        mad = float(np.median(np.abs(x - med)))
        if mad == 0:
            return np.zeros(x.size, dtype=bool), None, None, "MAD is 0 (over half the values are equal): not computable"
        half = thr * mad / 0.6745
        return np.abs(0.6745 * (x - med) / mad) > thr, med - half, med + half, \
            f"modified z-score |0.6745 (x - median) / MAD| > {thr} (Iglewicz-Hoaglin)"
    mean, sd = float(np.mean(x)), float(np.std(x, ddof=1)) if x.size > 1 else 0.0
    if sd == 0:
        return np.zeros(x.size, dtype=bool), None, None, "standard deviation is 0: not computable"
    return np.abs((x - mean) / sd) > thr, mean - thr * sd, mean + thr * sd, f"|z| = |x - mean| / sd > {thr}"


DEFAULT_THRESHOLDS = {"iqr": 1.5, "mad": 3.5, "zscore": 3.0}


def outliers(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    method = req.options.outlier_method
    thr = req.options.outlier_threshold or DEFAULT_THRESHOLDS[method]
    summary_rows, detail_rows, boxes = [], [], []
    for i, name in enumerate(req.variables):
        _tick(progress, cancel, i, len(req.variables), f"Screening {name}")
        col = numeric(table, name)
        b.variables.append(col.summary("variable"))
        if not col.usable:
            b.skipped.append(name)
            b.finding("limitation", f"'{name}' was skipped: {col.reason}.", severity="low", columns=[name])
            continue
        b.exclusions(col)
        if col.n < 4:
            b.skipped.append(name)
            b.finding("limitation", f"'{name}' has {col.n} usable values; outlier screening needs at least 4.",
                      severity="medium", columns=[name])
            continue
        mask, lo, hi, desc = outlier_bounds(col.values, method, thr)
        cnt = int(mask.sum())
        summary_rows.append({"column": name, "n": col.n, "lower": lo, "upper": hi, "outliers": cnt,
                             "fraction": cnt / col.n,
                             "low_count": int((col.values[mask] < lo).sum()) if lo is not None else None,
                             "high_count": int((col.values[mask] > hi).sum()) if hi is not None else None})
        order = np.argsort(-np.abs(col.values[mask] - np.median(col.values)), kind="stable")
        for j in order[:200]:
            detail_rows.append({"column": name, "row": int(col.rows[mask][j]) + 1, "value": float(col.values[mask][j])})
        boxes.append(box(name, col.values))
        ck = col_key(name)
        b.metric(f"{ck}.outlier_count", f"Outliers in {name} ({method})", cnt, basis="calculated", group=name,
                 note=desc)
        b.metric(f"{ck}.outlier_fraction", f"Outlier share in {name} ({method})", cnt / col.n, basis="calculated", group=name)
        if lo is None:
            b.finding("limitation", f"'{name}': {desc}.", severity="low", columns=[name])
        else:
            b.finding("calculation", f"'{name}': {cnt} of {col.n} values ({cnt / col.n:.1%}) are outside "
                                     f"[{fmt(lo)}, {fmt(hi)}] by {desc}.",
                      severity="medium" if cnt / col.n >= 0.05 else ("low" if cnt else "info"), columns=[name])
    b.table("outliers", "Outlier screening", [("column", "Column", "text"), ("n", "n", "integer"), ("lower", "Lower bound", "number"),
            ("upper", "Upper bound", "number"), ("outliers", "Outliers", "integer"), ("fraction", "Share", "percent"),
            ("low_count", "Below", "integer"), ("high_count", "Above", "integer")], summary_rows)
    b.table("outlier-rows", "Flagged values (most extreme first, max 200 per column)",
            [("column", "Column", "text"), ("row", "Data row (1-based)", "integer"), ("value", "Value", "number")], detail_rows)
    if boxes:
        b.chart(Chart(id="box", kind="box", title="Box plots (whiskers at 1.5 IQR)", boxes=boxes))
    if not summary_rows:
        raise AnalysisError("No selected column could be screened for outliers")
    b.finding("limitation", "Outliers are statistical flags, not proof of error. A flagged value can be correct (a rare "
                            "but real case) and an erroneous value can lie inside the bounds. Review flagged rows; never "
                            "delete them automatically.", severity="info")
    if method == "zscore":
        b.finding("assumption", "The z-score rule assumes roughly normal data, and the mean and standard deviation it "
                                "uses are themselves pulled by outliers (masking). IQR or MAD are more robust.", severity="low")
    b.method(f"Method: {method}, threshold {thr}. Data row numbers are 1-based positions among loaded data rows "
             "(header and empty rows excluded), as in Data Intelligence.")
    b.summary_parts.append(f"outlier screening of {len(summary_rows)} column(s) by {method}")


# ---------------------------------------------------------------- missing data
def missing(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    names = req.variables or list(table.df.columns)
    if not names:
        raise AnalysisError("The table has no columns")
    height = table.df.height
    if height == 0:
        raise AnalysisError("The table has no data rows")
    ind: dict[str, np.ndarray] = {}
    rows = []
    for i, name in enumerate(names):
        _tick(progress, cancel, i, len(names) + 2, f"Checking {name}")
        s = require_column(table, name)
        inferred = table.column_types.get(name, InferredType.empty)
        null = s.is_null().to_numpy()
        non_numeric = non_finite = 0
        if inferred in (InferredType.integer, InferredType.float, InferredType.mixed):
            col = numeric(table, name)
            if col.usable:
                non_numeric, non_finite = col.non_numeric, col.non_finite
        ind[name] = null
        m = int(null.sum())
        rows.append({"column": name, "type": inferred.value, "missing": m, "fraction": m / height,
                     "non_numeric": non_numeric or None, "non_finite": non_finite or None})
        b.variables.append(VariableSummary(name=name, role="variable", inferred_type=inferred, total=height,
                                           used=height - m, missing=m, non_numeric=non_numeric, non_finite=non_finite))
        ck = col_key(name)
        b.metric(f"{ck}.missing", f"Missing values of {name}", m, basis="measured", group=name)
        b.metric(f"{ck}.missing_fraction", f"Missing share of {name}", m / height, basis="calculated", group=name)
    rows.sort(key=lambda r: (-r["missing"], r["column"]))
    b.table("missing", "Missing values per column",
            [("column", "Column", "text"), ("type", "Type", "text"), ("missing", "Missing", "integer"),
             ("fraction", "Share", "percent"), ("non_numeric", "Non-numeric text", "integer"),
             ("non_finite", "NaN / inf", "integer")], rows,
            note="Missing = empty cells. Non-numeric text in a mixed column and NaN/inf are listed separately: they are "
                 "present but unusable for numeric analysis.")
    b.chart(Chart(id="bar", kind="bar", title="Missing share per column", y_label="Share missing",
                  bars=[{"label": r["column"], "value": r["fraction"]} for r in rows[:40]]))
    mat = np.column_stack([ind[n] for n in names])
    complete = int((~mat.any(axis=1)).sum())
    b.metric("table.complete_rows", "Rows with no missing value (selected columns)", complete, basis="measured")
    b.metric("table.complete_fraction", "Share of complete rows (selected columns)", complete / height, basis="calculated")
    b.finding("fact", f"{complete} of {height} rows ({complete / height:.1%}) have no missing value in the "
                      f"{len(names)} column(s) analysed. Listwise deletion would keep only these rows.",
              severity="medium" if complete / height < 0.8 else "info")
    for r in rows:
        if r["missing"]:
            b.finding("fact", f"'{r['column']}': {r['missing']} of {height} values missing ({r['fraction']:.1%}).",
                      severity="high" if r["fraction"] >= 0.3 else "medium" if r["fraction"] >= 0.05 else "low",
                      columns=[r["column"]])
    # Patterns
    patterns = Counter(tuple(n for n, f in zip(names, row) if f) for row in mat)
    prow = [{"pattern": ", ".join(p) if p else "(complete)", "columns_missing": len(p), "rows": c, "fraction": c / height}
            for p, c in sorted(patterns.items(), key=lambda kv: (-kv[1], kv[0]))[:20]]
    b.table("patterns", "Missingness patterns (most frequent 20)",
            [("pattern", "Missing columns", "text"), ("columns_missing", "# missing", "integer"),
             ("rows", "Rows", "integer"), ("fraction", "Share", "percent")], prow)
    # Co-occurrence of missingness (phi between indicators)
    _tick(progress, cancel, len(names), len(names) + 2, "Relating missingness")
    with_missing = [n for n in names if 0 < ind[n].sum() < height]
    if len(with_missing) >= 2:
        corr_rows = []
        for a_i, a in enumerate(with_missing[:30]):
            for c in with_missing[a_i + 1:30]:
                phi = float(np.corrcoef(ind[a].astype(float), ind[c].astype(float))[0, 1])
                both = int((ind[a] & ind[c]).sum())
                corr_rows.append({"a": a, "b": c, "phi": clean(phi), "both_missing": both})
        corr_rows.sort(key=lambda r: -(abs(r["phi"]) if r["phi"] is not None else 0))
        b.table("co-missing", "Co-occurrence of missing values (phi coefficient of the missingness indicators)",
                [("a", "Column A", "text"), ("b", "Column B", "text"), ("phi", "phi", "number"),
                 ("both_missing", "Both missing", "integer")], corr_rows[:100])
        strong = [r for r in corr_rows if r["phi"] is not None and abs(r["phi"]) >= 0.5]
        if strong:
            r0 = strong[0]
            b.finding("inference", f"Missing values tend to co-occur: '{r0['a']}' and '{r0['b']}' (phi {r0['phi']:.2f}); "
                                   f"{len(strong)} pair(s) have |phi| >= 0.5. This suggests a common cause, such as "
                                   "records that were only partly filled in.", severity="low", columns=[r0["a"], r0["b"]])
    # Is missingness related to observed values? (evidence against MCAR)
    numeric_cols = {}
    for n in names:
        col = numeric(table, n)
        if col.usable and table.column_types.get(n) in (InferredType.integer, InferredType.float):
            full = np.full(height, np.nan)
            full[col.rows] = col.values
            numeric_cols[n] = full
    assoc = []
    for a in with_missing[:20]:
        for c, full in list(numeric_cols.items())[:20]:
            if c == a:
                continue
            g1 = full[ind[a] & np.isfinite(full)]
            g0 = full[~ind[a] & np.isfinite(full)]
            if g1.size >= 3 and g0.size >= 3 and not (np.ptp(np.concatenate([g0, g1])) == 0):
                u = st.mannwhitneyu(g1, g0, alternative="two-sided")
                assoc.append({"missing_in": a, "compared": c, "n_missing": int(g1.size), "n_present": int(g0.size),
                              "median_when_missing": float(np.median(g1)), "median_when_present": float(np.median(g0)),
                              "p": float(u.pvalue)})
    if assoc:
        adj = adjust_pvalues([r["p"] for r in assoc], req.options.multiple_comparison)
        for r, pa in zip(assoc, adj):
            r["p_adjusted"] = pa
        assoc.sort(key=lambda r: (r["p_adjusted"] if r["p_adjusted"] is not None else 1, r["missing_in"], r["compared"]))
        b.table("mcar", "Is missingness related to other values? (Mann-Whitney U, exploratory)",
                [("missing_in", "Missing in", "text"), ("compared", "Compared column", "text"),
                 ("n_missing", "n (missing)", "integer"), ("n_present", "n (present)", "integer"),
                 ("median_when_missing", "Median when missing", "number"),
                 ("median_when_present", "Median when present", "number"), ("p", "p", "p_value"),
                 ("p_adjusted", f"p ({req.options.multiple_comparison})", "p_value")], assoc[:100])
        sig = [r for r in assoc if r["p_adjusted"] is not None and r["p_adjusted"] < req.options.alpha]
        if sig:
            r0 = sig[0]
            b.finding("inference", f"Rows where '{r0['missing_in']}' is missing differ in '{r0['compared']}' (median "
                                   f"{fmt(r0['median_when_missing'])} vs {fmt(r0['median_when_present'])}, adjusted p = "
                                   f"{fmt_p(r0['p_adjusted'])}). The values are probably not missing completely at random "
                                   "(MCAR); analyses that drop incomplete rows may be biased.", severity="medium",
                      columns=[r0["missing_in"], r0["compared"]])
        else:
            b.finding("inference", "No significant relation between missingness and the other numeric columns was found "
                                   "(after adjustment). This is consistent with, but does not prove, MCAR.", severity="info")
    b.finding("limitation", "Data alone cannot distinguish 'missing at random' from 'missing not at random' (when "
                            "missingness depends on the unobserved value itself). Little's MCAR test is not implemented.",
              severity="info")
    b.method("Missing = null cells as loaded (empty CSV fields, empty Excel cells, JSON null). NaN/inf and non-numeric "
             "text are reported separately and never counted as 0.")
    b.method("phi = Pearson correlation of two 0/1 missingness indicators. The missingness-relation table compares each "
             f"numeric column between rows with and without a missing value (Mann-Whitney U, two-sided), adjusted with "
             f"{req.options.multiple_comparison}.")
    b.summary_parts.append(f"missing-data analysis of {len(names)} column(s), {complete} complete rows of {height}")


# ---------------------------------------------------------------- quality indicators
def quality_indicators(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    rows = []
    conf = req.options.confidence
    for i, name in enumerate(req.variables):
        _tick(progress, cancel, i, len(req.variables), f"Assessing {name}")
        s = require_column(table, name)
        inferred = table.column_types.get(name, InferredType.empty)
        total = s.len()
        col = numeric(table, name)
        ck = col_key(name)
        if not col.usable:
            labels = [v for v in text_values(s) if v is not None]
            counts = Counter(labels)
            b.variables.append(VariableSummary(name=name, role="variable", inferred_type=inferred, total=total,
                                               used=len(labels), missing=s.null_count()))
            rows.append({"column": name, "kind": "categorical", "n": len(labels),
                         "completeness": len(labels) / total if total else None, "validity": None,
                         "distinct_ratio": len(counts) / len(labels) if labels else None,
                         "grade": "n/a", "reason": "categorical: no estimate quality indicators"})
            b.metric(f"{ck}.completeness", f"Completeness of {name}", len(labels) / total if total else None, group=name)
            continue
        b.variables.append(col.summary("variable"))
        b.exclusions(col)
        x = col.values
        d = describe(x, conf)
        non_null = total - col.missing
        validity = col.n / non_null if non_null else None
        out_mask = outlier_bounds(x, "iqr", 1.5)[0] if x.size >= 4 else None
        rse = (d["se"] / abs(d["mean"])) if d["se"] is not None and d["mean"] else None
        norm = normality_check(x, name, req.options.alpha) if x.size >= 3 else None
        reasons = []
        grade = "adequate"
        if col.n < 10 or (rse is not None and rse > 0.5):
            grade = "unreliable"
        elif col.n < 30 or (rse is not None and rse > 0.25):
            grade = "use with caution"
        if col.n < 30:
            reasons.append(f"n = {col.n} < 30")
        if rse is not None and rse > 0.25:
            reasons.append(f"RSE {rse:.0%}")
        if rse is None:
            reasons.append("RSE not computable (mean 0 or n < 2)")
        if total and col.n / total < 0.8:
            reasons.append(f"only {col.n / total:.0%} of rows usable")
            if grade == "adequate":
                grade = "use with caution"
        rows.append({"column": name, "kind": "numeric", "n": col.n, "completeness": col.n / total if total else None,
                     "validity": validity, "distinct_ratio": len(np.unique(x)) / x.size if x.size else None,
                     "outlier_share": float(out_mask.mean()) if out_mask is not None else None,
                     "mean": d["mean"], "se": d["se"], "rse": rse,
                     "ci_half_width": (d["ci_high"] - d["mean"]) if d["ci_high"] is not None else None,
                     "cv": d["cv"], "normality_p": norm.p_value if norm else None, "grade": grade,
                     "reason": "; ".join(reasons) or None})
        for key, label, val in (("completeness", "Completeness", col.n / total if total else None),
                                ("validity", "Numeric validity", validity), ("rse", "Relative standard error", rse),
                                ("se", "Standard error of the mean", d["se"])):
            b.metric(f"{ck}.{key}", f"{label} of {name}", val, basis="estimated" if key in ("rse", "se") else "calculated",
                     group=name)
        b.metric(f"{ck}.reliability", f"Reliability grade of the mean of {name}", grade, basis="calculated", group=name)
        b.finding("calculation", f"'{name}': mean {fmt(d['mean'])} with RSE {('n/a' if rse is None else f'{rse:.1%}')}, "
                                 f"n = {col.n}: {grade}" + (f" ({'; '.join(reasons)})" if reasons else "") + ".",
                  severity="medium" if grade == "unreliable" else "low" if grade != "adequate" else "info", columns=[name])
    b.table("quality", "Statistical quality indicators",
            [("column", "Column", "text"), ("kind", "Kind", "text"), ("n", "n used", "integer"),
             ("completeness", "Completeness", "percent"), ("validity", "Numeric validity", "percent"),
             ("distinct_ratio", "Distinct ratio", "percent"), ("outlier_share", "Outlier share (IQR)", "percent"),
             ("mean", "Mean", "number"), ("se", "SE", "number"), ("rse", "RSE", "percent"),
             ("ci_half_width", f"CI half-width ({int(conf * 100)}%)", "number"), ("cv", "CV", "number"),
             ("normality_p", "Shapiro p", "p_value"), ("grade", "Mean reliability", "text"), ("reason", "Why", "text")], rows)
    if not rows:
        raise AnalysisError("No column to assess")
    b.method("Completeness = usable values / rows. Numeric validity = usable numbers / non-empty cells (text and NaN/inf "
             "are invalid). Distinct ratio = distinct values / usable values.")
    b.method("RSE = (std dev / sqrt(n)) / |mean|. Grading follows a common official-statistics convention: RSE above 25% "
             "'use with caution', above 50% 'unreliable'; n < 30 is 'use with caution' and n < 10 'unreliable'. "
             "These are conventions, not laws, and RSE is meaningless when the mean is near 0.")
    b.method("RSE assumes a simple random sample of independent observations; clustered or time-dependent data have "
             "larger true errors.")
    b.summary_parts.append(f"quality indicators for {len(rows)} column(s)")
