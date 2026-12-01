"""Trend analysis and time-series analysis (resampling, trend, seasonality, autocorrelation, stationarity)."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
from scipy import stats as st

from app.engines.datasets import LoadedTable
from app.models.files import InferredType
from app.models.statistics import (AssumptionCheck, AssumptionStatus, Chart, Point, Series, StatisticsRequest,
                                   VariableSummary)

from .common import (AnalysisError, Builder, CancelCheck, Progress, captured_warnings, col_key, fmt, fmt_p,
                     independence_assumption, numeric, require_column, test_result, thin)

EPOCH = dt.datetime(1970, 1, 1)
_INTERVAL = {"day": "1d", "week": "1w", "month": "1mo", "quarter": "1q", "year": "1y"}
_SEASON = {"day": 7, "week": 52, "month": 12, "quarter": 4}
_SEASON_NAME = {"day": "day of week", "week": "week of year", "month": "month of year", "quarter": "quarter of year"}


def time_values(table: LoadedTable, name: str) -> tuple[pl.Series, int, int]:
    """Datetime view of a column (nulls kept), unparseable text count, null count."""
    s = require_column(table, name)
    inferred = table.column_types.get(name, InferredType.empty)
    nulls = s.null_count()
    if s.dtype == pl.Date:
        return s.cast(pl.Datetime("us")), 0, nulls
    if isinstance(s.dtype, pl.Datetime):
        return s.dt.replace_time_zone(None).cast(pl.Datetime("us")) if s.dtype.time_zone else s.cast(pl.Datetime("us")), 0, nulls
    if s.dtype == pl.String:
        parsed = s.str.strip_chars().str.to_datetime(strict=False, time_unit="us")
        bad = int(parsed.null_count() - nulls)
        if parsed.len() == parsed.null_count():
            raise AnalysisError(f"'{name}' holds text that is not a recognisable date or time")
        return parsed, bad, nulls
    raise AnalysisError(f"'{name}' is {inferred.value}, not a date or datetime column")


def _epoch_days(s: pl.Series) -> np.ndarray:
    us = s.dt.epoch("us").cast(pl.Float64).to_numpy(allow_copy=True)
    return us / 86_400_000_000.0


def _durbin_watson(resid: np.ndarray) -> float | None:
    from statsmodels.stats.stattools import durbin_watson
    return float(durbin_watson(resid)) if resid.size >= 3 else None


def _dw_check(dw: float | None) -> AssumptionCheck:
    if dw is None:
        return AssumptionCheck(assumption="Independent residuals (no autocorrelation)", status=AssumptionStatus.not_checked,
                               detail="Too few points.")
    ok = 1.5 <= dw <= 2.5
    return AssumptionCheck(assumption="Independent residuals (no autocorrelation)",
                           status=AssumptionStatus.met if ok else AssumptionStatus.violated,
                           method="Durbin-Watson", statistic=dw,
                           detail=f"DW = {dw:.2f} ({'about 2: little autocorrelation' if ok else 'far from 2: autocorrelated residuals'}). "
                                  "Autocorrelation makes the OLS p-value too small.")


def _trend_tests(b: Builder, x: np.ndarray, y: np.ndarray, unit: str, yname: str, alpha: float, conf: float,
                 key_prefix: str) -> dict:
    lr = st.linregress(x, y)
    n = x.size
    t = float(st.t.ppf(0.5 + conf / 2, n - 2))
    resid = y - (lr.intercept + lr.slope * x)
    dw = _durbin_watson(resid)
    dwc = _dw_check(dw)
    lin = AssumptionCheck(assumption="Linear trend", status=AssumptionStatus.not_checked,
                          detail="A straight line summarises the average change; inspect the chart for curvature or breaks.")
    b.test(test_result(id="ols_trend", name="Linear trend (least squares)", method="scipy.stats.linregress",
                       null_hypothesis=f"The slope of {yname} over {unit} is 0", statistic_name="t",
                       statistic=lr.slope / lr.stderr if lr.stderr else None, df=n - 2, p_value=lr.pvalue, alpha=alpha, n=n,
                       estimate_name=f"Slope per {unit}", estimate=lr.slope, ci_low=lr.slope - t * lr.stderr,
                       ci_high=lr.slope + t * lr.stderr, effect_size_name="R²", effect_size=lr.rvalue ** 2,
                       recommended=dwc.status != AssumptionStatus.violated,
                       assumptions=[lin, dwc, AssumptionCheck(assumption="Constant variance and roughly normal residuals",
                                    status=AssumptionStatus.not_checked, detail="Affects the p-value and interval, not the slope.")],
                       interpretation=f"Average change {fmt(lr.slope)} per {unit}; {('statistically significant' if lr.pvalue < alpha else 'not statistically significant')} "
                                      f"(p = {fmt_p(float(lr.pvalue))})."))
    kt = st.kendalltau(x, y)
    ts = st.theilslopes(y, x, alpha=conf)
    b.test(test_result(id="mann_kendall", name="Mann-Kendall trend test", method="scipy.stats.kendalltau(time, value) (tau-b)",
                       null_hypothesis=f"No monotonic trend in {yname}", statistic_name="Kendall tau", statistic=kt.statistic,
                       p_value=kt.pvalue, alpha=alpha, n=n, estimate_name=f"Theil-Sen slope per {unit}", estimate=ts.slope,
                       ci_low=ts.low_slope, ci_high=ts.high_slope, recommended=dwc.status == AssumptionStatus.violated,
                       assumptions=[AssumptionCheck(assumption="Independent observations (no serial correlation)",
                                    status=AssumptionStatus.questionable if dwc.status == AssumptionStatus.violated else AssumptionStatus.not_checked,
                                    detail="Positive autocorrelation inflates the significance of Mann-Kendall too, though less "
                                           "than OLS; it is robust to outliers and non-normality.")],
                       interpretation=f"Monotonic trend {('statistically significant' if kt.pvalue < alpha else 'not statistically significant')} "
                                      f"(tau = {kt.statistic:.3f}, p = {fmt_p(float(kt.pvalue))}); robust slope {fmt(ts.slope)} per {unit}."))
    b.metric(f"{key_prefix}.trend_slope_per_{col_key(unit.replace(' ', '_'))}", f"Least-squares slope of {yname} per {unit}", lr.slope,
             basis="estimated", group=yname)
    b.metric(f"{key_prefix}.trend_p_value", f"Trend p-value of {yname} (OLS)", lr.pvalue, basis="estimated", group=yname)
    b.metric(f"{key_prefix}.theil_sen_slope_per_{col_key(unit.replace(' ', '_'))}", f"Theil-Sen slope of {yname} per {unit}", ts.slope,
             basis="estimated", group=yname)
    b.metric(f"{key_prefix}.mann_kendall_p", f"Mann-Kendall p of {yname}", kt.pvalue, basis="estimated", group=yname)
    if dwc.status == AssumptionStatus.violated:
        b.finding("limitation", f"Residuals are autocorrelated (Durbin-Watson {dw:.2f}); the OLS p-value for the trend is too "
                                "optimistic. The Mann-Kendall result is marked recommended, and should also be read with care.",
                  severity="medium", columns=[yname])
    return {"lr": lr, "ts": ts, "kt": kt, "dw": dw}


# ---------------------------------------------------------------- trend
def trend(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    alpha, conf = req.options.alpha, req.options.confidence
    yname = req.variables[0]
    col = numeric(table, yname)
    b.variables.append(col.summary("outcome"))
    if not col.usable:
        raise AnalysisError(col.reason or f"'{yname}' is not numeric")
    b.exclusions(col)
    height = table.df.height
    y_full = np.full(height, np.nan)
    y_full[col.rows] = col.values
    x_is_time = False
    if req.x_column is None:
        x_full = np.arange(height, dtype=float)
        unit, xlabel = "row", "Row order"
        b.finding("assumption", "No x column was chosen: rows are assumed to be in time order and equally spaced.",
                  severity="low", columns=[yname])
    else:
        xname = req.x_column
        xs = require_column(table, xname)
        inferred = table.column_types.get(xname, InferredType.empty)
        if xs.dtype in (pl.Date,) or isinstance(xs.dtype, pl.Datetime) or (inferred in (InferredType.date, InferredType.datetime)):
            ts_, bad, nulls = time_values(table, xname)
            x_full = _epoch_days(ts_)
            unit, xlabel, x_is_time = "day", xname, True
            b.variables.append(VariableSummary(name=xname, role="time", inferred_type=inferred, total=height,
                                               used=height - ts_.null_count(), missing=nulls, non_numeric=bad))
        else:
            xc = numeric(table, xname)
            b.variables.append(xc.summary("x"))
            if not xc.usable:
                raise AnalysisError(xc.reason or f"'{xname}' is neither numeric nor a date")
            x_full = np.full(height, np.nan)
            x_full[xc.rows] = xc.values
            unit, xlabel = f"unit of {xname}", xname
    m = np.isfinite(x_full) & np.isfinite(y_full)
    x, y = x_full[m], y_full[m]
    order = np.argsort(x, kind="stable")
    x, y = x[order], y[order]
    n = x.size
    if n < 4:
        raise AnalysisError(f"Trend analysis needs at least 4 complete points; found {n}")
    if np.ptp(x) == 0:
        raise AnalysisError("All x values are equal; no trend can be estimated")
    if progress:
        progress(0.3, "Estimating trend")
    res = _trend_tests(b, x, y, unit, yname, alpha, conf, col_key(yname))
    lr, ts = res["lr"], res["ts"]
    idx = thin(n)
    lo, hi = float(x[0]), float(x[-1])
    b.chart(Chart(id="trend", kind="scatter", title=f"{yname} over {xlabel}", x_label=xlabel, y_label=yname, x_is_time=x_is_time,
                  series=[Series(name="Observations", style="points" if n > 60 else "line",
                                 points=[Point(x=float(x[i]), y=float(y[i])) for i in idx]),
                          Series(name="Least-squares trend", style="line",
                                 points=[Point(x=lo, y=lr.intercept + lr.slope * lo), Point(x=hi, y=lr.intercept + lr.slope * hi)]),
                          Series(name="Theil-Sen trend", style="dashed",
                                 points=[Point(x=lo, y=ts.intercept + ts.slope * lo), Point(x=hi, y=ts.intercept + ts.slope * hi)])]))
    b.table("trend", "Trend estimates", [("method", "Method", "text"), ("slope", f"Slope per {unit}", "number"),
            ("ci_low", "CI low", "number"), ("ci_high", "CI high", "number"), ("p", "p", "p_value")],
            [{"method": t.name, "slope": t.estimate, "ci_low": t.ci_low, "ci_high": t.ci_high, "p": t.p_value} for t in b.tests])
    rec = next((t for t in b.tests if t.recommended), b.tests[0])
    b.finding("inference", f"{rec.name}: '{yname}' changes by {fmt(rec.estimate)} per {unit} on average "
                           f"({int(conf * 100)}% CI {fmt(rec.ci_low)} to {fmt(rec.ci_high)}); "
                           f"{'statistically significant' if rec.significant else 'not statistically significant'} (p = {fmt_p(rec.p_value)}).",
              columns=[yname])
    b.finding("limitation", "A trend describes how values changed over the observed range. It does not explain why, and "
                            "extrapolating it beyond the data is not a forecast.", severity="info", columns=[yname])
    if n < 10:
        b.finding("limitation", f"Only {n} points: trend estimates are very uncertain.", severity="medium", columns=[yname])
    b.method("Least-squares slope with a t-interval (scipy.stats.linregress), Mann-Kendall test as Kendall's tau-b between "
             "x and the value, and Theil-Sen median-of-slopes estimator with its confidence interval (scipy.stats.theilslopes). "
             "Durbin-Watson on least-squares residuals checks autocorrelation." + (" Dates are converted to days." if x_is_time else ""))
    b.summary_parts.append(f"trend of {yname} over {xlabel} (n = {n})")


# ---------------------------------------------------------------- time series
def timeseries(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    alpha, conf = req.options.alpha, req.options.confidence
    tname = req.x_column or ""
    period = req.options.period
    agg = req.options.period_aggregation if req.variables else "count"
    times, bad, nulls = time_values(table, tname)
    height = table.df.height
    b.variables.append(VariableSummary(name=tname, role="time", inferred_type=table.column_types.get(tname, InferredType.empty),
                                       total=height, used=height - times.null_count(), missing=nulls, non_numeric=bad))
    if bad:
        b.finding("fact", f"{bad} value(s) of '{tname}' could not be read as dates and were excluded.", severity="medium",
                  columns=[tname])
    if req.variables:
        yname = req.variables[0]
        col = numeric(table, yname)
        b.variables.append(col.summary("value"))
        if not col.usable:
            raise AnalysisError(col.reason or f"'{yname}' is not numeric")
        b.exclusions(col)
        vals = np.full(height, np.nan)
        vals[col.rows] = col.values
        yname_label = yname
    else:
        yname = "rows"
        yname_label = "Row count"
        vals = np.ones(height)
        if req.options.period_aggregation != "count":
            b.finding("assumption", "No value column was chosen: the series counts rows per period.", severity="low")
    df = pl.DataFrame({"t": times, "v": pl.Series(vals, dtype=pl.Float64)}).with_columns(
        pl.when(pl.col("v").is_nan()).then(None).otherwise(pl.col("v")).alias("v"))
    df = df.filter(pl.col("t").is_not_null())
    if req.variables:
        df_rows = df.height
        df = df.filter(pl.col("v").is_not_null())
        if df_rows - df.height:
            b.finding("fact", f"{df_rows - df.height} dated row(s) without a usable value were excluded.", severity="low")
    if df.height < 2:
        raise AnalysisError("Fewer than two dated observations")
    interval = _INTERVAL[period]
    df = df.with_columns(pl.col("t").dt.truncate(interval).alias("p"))
    expr = {"mean": pl.col("v").mean(), "sum": pl.col("v").sum(), "count": pl.col("v").count(),
            "median": pl.col("v").median(), "min": pl.col("v").min(), "max": pl.col("v").max()}[agg]
    grouped = df.group_by("p").agg(expr.alias("y"), pl.len().alias("n"))
    full = pl.DataFrame({"p": pl.datetime_range(df["p"].min(), df["p"].max(), interval, eager=True, time_unit="us")})
    series = full.join(grouped, on="p", how="left").sort("p")
    if agg == "count":
        series = series.with_columns(pl.col("y").fill_null(0), pl.col("n").fill_null(0))
    else:
        series = series.with_columns(pl.col("n").fill_null(0))  # y stays null for empty periods
    if series.height > 5000:
        raise AnalysisError(f"{series.height} periods: choose a coarser period (at most 5000)")
    periods = series["p"]
    y = series["y"].cast(pl.Float64).to_numpy(allow_copy=True).astype(float)
    counts = series["n"].to_numpy()
    gaps = int(np.isnan(y).sum())
    npts = int(np.isfinite(y).sum())
    if progress:
        progress(0.3, "Resampled")
    label_fmt = {"day": "%Y-%m-%d", "week": "%Y-%m-%d", "month": "%Y-%m", "quarter": "%Y-%m", "year": "%Y"}[period]
    labels = [p.strftime(label_fmt) + (f" (Q{(p.month - 1) // 3 + 1})" if period == "quarter" else "") for p in periods.to_list()]
    b.table("series", f"{yname_label} per {period} ({agg})", [("period", "Period start", "text"), ("rows", "Rows", "integer"),
            ("value", f"{agg.capitalize()} of {yname_label}", "number")],
            [{"period": lbl, "rows": int(c), "value": (None if np.isnan(v) else float(v))} for lbl, c, v in zip(labels, counts, y)][:2000],
            note="Periods with no observations are shown without a value (not 0)" + (", except that their count is 0" if agg == "count" else "") + ".")
    x_days = _epoch_days(periods)
    b.chart(Chart(id="series", kind="line", title=f"{agg.capitalize()} of {yname_label} per {period}", x_label=tname,
                  y_label=yname_label, x_is_time=True,
                  series=[Series(name=yname_label, style="line", points=[Point(x=float(xd), y=float(v)) for xd, v in zip(x_days, y) if np.isfinite(v)])],
                  note=f"{gaps} empty period(s): the line bridges them." if gaps else None))
    ck = col_key(yname)
    b.metric(f"{ck}.periods:{period}", f"Number of {period}s", int(series.height), basis="measured", group=yname)
    b.metric(f"{ck}.empty_periods:{period}", f"Empty {period}s", gaps, basis="measured", group=yname)
    b.finding("fact", f"{series.height} {period}(s) from {labels[0]} to {labels[-1]}; {gaps} without observations.",
              severity="low" if gaps else "info", columns=[tname])
    if npts < 4:
        b.finding("limitation", f"Only {npts} period(s) with values: no trend or seasonality analysis.", severity="medium")
        b.summary_parts.append(f"{yname_label} resampled to {series.height} {period}(s)")
        return
    idx = np.arange(series.height, dtype=float)
    ok = np.isfinite(y)
    res = _trend_tests(b, idx[ok], y[ok], period, yname_label, alpha, conf, f"{ck}.{agg}:{period}")
    lr = res["lr"]
    b.chart(Chart(id="trend", kind="line", title=f"Trend of {yname_label} per {period}", x_label=tname, y_label=yname_label,
                  x_is_time=True, series=[
                      Series(name=yname_label, style="line", points=[Point(x=float(xd), y=float(v)) for xd, v in zip(x_days, y) if np.isfinite(v)]),
                      Series(name="Least-squares trend", style="dashed", points=[
                          Point(x=float(x_days[0]), y=float(lr.intercept)),
                          Point(x=float(x_days[-1]), y=float(lr.intercept + lr.slope * idx[-1]))])]))
    if progress:
        progress(0.6, "Seasonality and autocorrelation")
    m = _SEASON.get(period)
    if m is None:
        b.finding("limitation", "Yearly data: seasonality within a year cannot be assessed.", severity="info")
    elif gaps:
        b.finding("limitation", f"Seasonal decomposition needs a complete series; {gaps} empty period(s) prevent it. "
                                "Gaps are not filled with invented values.", severity="low")
    elif series.height < 2 * m:
        b.finding("limitation", f"Seasonality by {_SEASON_NAME[period]} needs at least two full cycles ({2 * m} {period}s); "
                                f"the series has {series.height}. Seasonality is not assessed.", severity="info")
    else:
        from statsmodels.tsa.seasonal import seasonal_decompose
        with captured_warnings(b.lib_warnings):
            dec = seasonal_decompose(y, model="additive", period=m)
        seas, resid = np.asarray(dec.seasonal), np.asarray(dec.resid)
        okr = np.isfinite(resid)
        var_r = float(np.var(resid[okr]))
        var_sr = float(np.var(seas[okr] + resid[okr]))
        strength = max(0.0, 1 - var_r / var_sr) if var_sr > 0 else None
        pos = [(i % m) for i in range(m)]
        def pos_label(i: int) -> str:
            p = periods.to_list()[i]
            return {"day": p.strftime("%A"), "week": f"week {p.isocalendar()[1]}", "month": p.strftime("%B"),
                    "quarter": f"Q{(p.month - 1) // 3 + 1}"}[period]
        b.table("seasonal", f"Seasonal effects ({_SEASON_NAME[period]}, additive)",
                [("position", "Position", "text"), ("effect", "Seasonal effect", "number")],
                [{"position": pos_label(i), "effect": float(seas[i])} for i in pos])
        b.chart(Chart(id="seasonal", kind="bar", title=f"Seasonal effect by {_SEASON_NAME[period]}",
                      bars=[{"label": pos_label(i), "value": float(seas[i])} for i in pos]))
        b.metric(f"{ck}.seasonal_strength:{period}", f"Seasonal strength of {yname_label}", strength, basis="estimated", group=yname)
        word = "strong" if strength is not None and strength >= 0.64 else "moderate" if strength is not None and strength >= 0.3 else "weak"
        b.finding("inference", f"Seasonal strength {fmt(strength, 3)} ({word}) by {_SEASON_NAME[period]}, from an additive "
                               f"decomposition of {series.height // m} cycle(s). With few cycles the seasonal pattern may be chance.",
                  severity="info", columns=[yname])
    # Autocorrelation and stationarity (complete series only)
    if not gaps and npts >= 8:
        from statsmodels.tsa.stattools import acf, adfuller
        from statsmodels.stats.diagnostic import acorr_ljungbox
        nlags = int(min(12, npts // 2 - 1))
        with captured_warnings(b.lib_warnings):
            ac = acf(y, nlags=nlags, fft=False)
        bound = 1.96 / math.sqrt(npts)
        b.table("acf", "Autocorrelation function", [("lag", "Lag", "integer"), ("acf", "Autocorrelation", "number"),
                ("beyond", "Beyond +/-1.96/sqrt(n)", "text")],
                [{"lag": k, "acf": float(ac[k]), "beyond": "yes" if abs(ac[k]) > bound else "no"} for k in range(1, nlags + 1)])
        b.chart(Chart(id="acf", kind="bar", title="Autocorrelation by lag", bars=[{"label": str(k), "value": float(ac[k])} for k in range(1, nlags + 1)],
                      note=f"Approximate 95% band for white noise: +/-{bound:.3f}"))
        lb_lag = int(max(1, min(10, npts // 5)))
        with captured_warnings(b.lib_warnings):
            lb = acorr_ljungbox(y, lags=[lb_lag])
        b.test(test_result(id="ljung_box", name="Ljung-Box test for autocorrelation", method=f"statsmodels acorr_ljungbox(lags={lb_lag})",
                           null_hypothesis=f"No autocorrelation up to lag {lb_lag}", statistic_name="Q",
                           statistic=float(lb["lb_stat"].iloc[0]), df=lb_lag, p_value=float(lb["lb_pvalue"].iloc[0]), alpha=alpha,
                           n=npts, recommended=True, assumptions=[],
                           interpretation="Significant autocorrelation means consecutive periods are related; standard "
                                          "tests that assume independence are then too optimistic."))
        if npts >= 20:
            with captured_warnings(b.lib_warnings):
                adf = adfuller(y, autolag="AIC")
            b.test(test_result(id="adf", name="Augmented Dickey-Fuller test", method="statsmodels adfuller(autolag='AIC')",
                               null_hypothesis="The series has a unit root (is non-stationary)", statistic_name="ADF",
                               statistic=adf[0], p_value=adf[1], alpha=alpha, n=npts, recommended=True,
                               assumptions=[AssumptionCheck(assumption="Enough observations", status=AssumptionStatus.questionable if npts < 50 else AssumptionStatus.met,
                                                            detail=f"n = {npts}; the test has low power on short series.")],
                               interpretation=("Evidence of stationarity" if adf[1] < alpha else "No evidence of stationarity (a trend or "
                                               "random walk may be present)") + f" (p = {fmt_p(float(adf[1]))})."))
        else:
            b.finding("limitation", "Stationarity (ADF) is not tested with fewer than 20 periods.", severity="info")
    elif gaps:
        b.finding("limitation", "Autocorrelation and stationarity tests need a series without gaps.", severity="low")
    b.finding("limitation", "Time-series results describe the past. They are not forecasts, and a trend in time does not "
                            "identify its cause.", severity="info")
    b.method(f"Observations are grouped into calendar {period}s (polars dt.truncate('{interval}'); weeks start on Monday) and "
             f"aggregated by {agg}. Every period between the first and last is listed; periods without observations have no "
             f"value{' (count 0)' if agg == 'count' else ''} and are never filled with 0 or interpolated.")
    b.method("Trend: least squares and Theil-Sen against the period index, Mann-Kendall test. Seasonality: additive "
             "decomposition (statsmodels seasonal_decompose, centred moving average) only with at least two full cycles and "
             "no gaps; strength = max(0, 1 - Var(remainder) / Var(seasonal + remainder)) (Hyndman & Athanasopoulos).")
    b.method("Autocorrelation: statsmodels acf; Ljung-Box test; ADF unit-root test (n >= 20).")
    b.summary_parts.append(f"{yname_label} resampled to {series.height} {period}(s) by {agg}")
