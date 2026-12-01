"""Correlation, group comparisons and hypothesis tests. Every test states and checks its assumptions."""

from __future__ import annotations

import math
from collections import Counter

import numpy as np
from scipy import stats as st

from app.engines.datasets import LoadedTable
from app.models.files import InferredType
from app.models.statistics import (AssumptionCheck, AssumptionStatus, Chart, Point, Series, StatisticsRequest,
                                   VariableSummary)

from .common import (AnalysisError, Builder, CancelCheck, Progress, adjust_pvalues, box, captured_warnings, col_key,
                     describe, fmt, fmt_p, histogram, independence_assumption, magnitude, normality_check, numeric, numeric_frame,
                     require_column, test_result, text_values, thin)

CAUSATION = ("Correlation is not causation: an association between two variables does not show that one causes the "
             "other. Both may depend on a third factor, the direction may be reversed, or the pattern may be chance.")


def _sig_word(p: float | None, alpha: float) -> str:
    if p is None:
        return "not computable"
    return "statistically significant" if p < alpha else "not statistically significant"


# ---------------------------------------------------------------- correlation
def correlation(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    method = req.options.correlation_method
    alpha, conf = req.options.alpha, req.options.confidence
    cols = []
    height = table.df.height
    for name in req.variables:
        col = numeric(table, name)
        b.variables.append(col.summary("variable"))
        if not col.usable:
            b.skipped.append(name)
            b.finding("limitation", f"'{name}' was skipped: {col.reason}.", severity="low", columns=[name])
            continue
        b.exclusions(col)
        full = np.full(height, np.nan)
        full[col.rows] = col.values
        cols.append((name, full))
    if len(cols) < 2:
        raise AnalysisError("Correlation needs at least two numeric variables")
    pairs = []
    k = len(cols)
    total = k * (k - 1) // 2
    done = 0
    for i in range(k):
        for j in range(i + 1, k):
            if cancel:
                cancel()
            done += 1
            if progress:
                progress(done / total, "Correlating")
            (a, xa), (c, xc) = cols[i], cols[j]
            m = np.isfinite(xa) & np.isfinite(xc)
            x, y = xa[m], xc[m]
            n = int(m.sum())
            row = {"a": a, "b": c, "n": n, "r": None, "p": None, "ci_low": None, "ci_high": None}
            if n < 3 or np.ptp(x) == 0 or np.ptp(y) == 0:
                row["note"] = "n < 3" if n < 3 else "a constant column"
                pairs.append(row)
                continue
            with captured_warnings(b.lib_warnings):
                if method == "pearson":
                    res = st.pearsonr(x, y)
                    ci = res.confidence_interval(conf) if n > 3 else None
                    row.update(r=float(res.statistic), p=float(res.pvalue),
                               ci_low=float(ci.low) if ci else None, ci_high=float(ci.high) if ci else None)
                elif method == "spearman":
                    res = st.spearmanr(x, y)
                    row.update(r=float(res.statistic), p=float(res.pvalue))
                    if n > 3 and abs(row["r"]) < 1:
                        z, se = math.atanh(row["r"]), math.sqrt(1.06 / (n - 3))
                        zc = float(st.norm.ppf(0.5 + conf / 2))
                        row.update(ci_low=math.tanh(z - zc * se), ci_high=math.tanh(z + zc * se))
                else:
                    res = st.kendalltau(x, y)
                    row.update(r=float(res.statistic), p=float(res.pvalue))
            row["note"] = None
            pairs.append(row)
    adj = adjust_pvalues([p["p"] for p in pairs], req.options.multiple_comparison)
    for p, a in zip(pairs, adj):
        p["p_adjusted"] = a
        p["strength"] = magnitude("r", p["r"])
    label = {"pearson": "Pearson r", "spearman": "Spearman rho", "kendall": "Kendall tau-b"}[method]
    b.table("pairs", f"Pairwise correlations ({label})",
            [("a", "Variable A", "text"), ("b", "Variable B", "text"), ("n", "n (pairs)", "integer"),
             ("r", label, "number"), ("ci_low", "CI low", "number"), ("ci_high", "CI high", "number"),
             ("p", "p", "p_value"), ("p_adjusted", f"p ({req.options.multiple_comparison})", "p_value"),
             ("strength", "Strength (convention)", "text"), ("note", "Note", "text")],
            sorted(pairs, key=lambda p: -(abs(p["r"]) if p["r"] is not None else -1)))
    names = [c[0] for c in cols]
    lookup = {(p["a"], p["b"]): p["r"] for p in pairs}
    b.table("matrix", f"Correlation matrix ({label})", [("row", "", "text")] + [(n, n, "number") for n in names],
            [{"row": r, **{c: (1.0 if r == c else lookup.get((r, c), lookup.get((c, r)))) for c in names}} for r in names])
    for p in pairs:
        a_k, b_k = sorted([col_key(p["a"]), col_key(p["b"])])
        b.metric(f"corr.{method}:{a_k}:{b_k}", f"{label} of {p['a']} and {p['b']}", p["r"], basis="estimated",
                 group=f"{p['a']} ~ {p['b']}")
        b.metric(f"corr.{method}:{a_k}:{b_k}.p_value", f"p-value of {label} of {p['a']} and {p['b']}", p["p"],
                 basis="estimated", group=f"{p['a']} ~ {p['b']}")
        if p["r"] is not None:
            sig = p["p_adjusted"] is not None and p["p_adjusted"] < alpha
            b.finding("inference", f"'{p['a']}' and '{p['b']}': {label} = {p['r']:.3f} (n = {p['n']}, "
                                   f"{magnitude('r', p['r'])}), {'adjusted ' if len(pairs) > 1 else ''}p = "
                                   f"{fmt_p(p['p_adjusted'])}: {'statistically significant' if sig else 'not statistically significant'}"
                                   f" at alpha = {alpha}.", columns=[p["a"], p["b"]])
        else:
            b.finding("limitation", f"'{p['a']}' and '{p['b']}': correlation not computable ({p['note']}).",
                      severity="low", columns=[p["a"], p["b"]])
    if len(cols) == 2:
        x, y = cols[0][1], cols[1][1]
        m = np.isfinite(x) & np.isfinite(y)
        _scatter(b, cols[0][0], cols[1][0], x[m], y[m])
    if len(pairs) > 1:
        b.finding("limitation", f"{len(pairs)} correlations were tested. p-values are adjusted with "
                                f"{req.options.multiple_comparison} to limit false positives; unadjusted p-values "
                                "overstate significance.", severity="low")
    b.finding("limitation", CAUSATION, severity="info", columns=names)
    if method == "pearson":
        b.finding("assumption", "Pearson r measures linear association and is sensitive to outliers; a non-linear "
                                "relation can have r near 0. The p-value and interval assume approximately bivariate "
                                "normal data. Spearman or Kendall are rank-based alternatives.", severity="info")
    b.method(f"Pairwise-complete observations: each pair uses the rows where both values are usable. Method: "
             f"scipy.stats.{'pearsonr' if method == 'pearson' else 'spearmanr' if method == 'spearman' else 'kendalltau'}.")
    if method == "pearson":
        b.method("The confidence interval uses the Fisher z transformation (PearsonRResult.confidence_interval).")
    elif method == "spearman":
        b.method("The interval for Spearman rho uses Fisher z with the Bonett-Wright variance 1.06 / (n - 3) (approximate).")
    else:
        b.method("No confidence interval is given for Kendall tau.")
    b.summary_parts.append(f"{len(pairs)} pairwise {label} correlation(s)")


def _scatter(b: Builder, xname: str, yname: str, x: np.ndarray, y: np.ndarray) -> None:
    idx = thin(x.size)
    series = [Series(name="Observations", style="points", points=[Point(x=float(x[i]), y=float(y[i])) for i in idx])]
    if x.size >= 3 and np.ptp(x) > 0:
        lr = st.linregress(x, y)
        lo, hi = float(x.min()), float(x.max())
        series.append(Series(name=f"Least-squares line (y = {lr.intercept:.4g} + {lr.slope:.4g} x)", style="line",
                             points=[Point(x=lo, y=lr.intercept + lr.slope * lo), Point(x=hi, y=lr.intercept + lr.slope * hi)]))
    b.chart(Chart(id="scatter", kind="scatter", title=f"{yname} against {xname}", x_label=xname, y_label=yname,
                  series=series, note=f"{idx.size} of {x.size} points shown (even stride)" if idx.size < x.size else None))


# ---------------------------------------------------------------- group comparison
def _levene(groups: list[np.ndarray], alpha: float) -> AssumptionCheck:
    if any(g.size < 2 for g in groups):
        return AssumptionCheck(assumption="Equal variances", status=AssumptionStatus.not_checked,
                               detail="A group has fewer than 2 values.")
    if all(np.ptp(g) == 0 for g in groups):
        return AssumptionCheck(assumption="Equal variances", status=AssumptionStatus.not_checked,
                               detail="All groups are constant.")
    stat, p = st.levene(*groups, center="median")
    ok = p >= alpha
    return AssumptionCheck(assumption="Equal variances", status=AssumptionStatus.met if ok else AssumptionStatus.violated,
                           method="scipy.stats.levene(center='median') (Brown-Forsythe)", statistic=float(stat),
                           p_value=float(p), detail=f"p = {fmt_p(float(p))}: " +
                           ("no evidence of unequal variances." if ok else "variances differ."))


def group_comparison(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    alpha = req.options.alpha
    yname, gname = req.variables[0], req.group_by[0]
    col = numeric(table, yname)
    b.variables.append(col.summary("outcome"))
    if not col.usable:
        raise AnalysisError(col.reason or f"'{yname}' is not numeric")
    b.exclusions(col)
    gs = require_column(table, gname)
    labels = text_values(gs)
    b.variables.append(VariableSummary(name=gname, role="group", inferred_type=table.column_types.get(gname, InferredType.empty),
                                       total=gs.len(), used=gs.len() - gs.null_count(), missing=gs.null_count()))
    by: dict[str, list[float]] = {}
    dropped = 0
    for r, v in zip(col.rows, col.values):
        lab = labels[int(r)]
        if lab is None:
            dropped += 1
            continue
        by.setdefault(lab, []).append(float(v))
    if dropped:
        b.finding("fact", f"{dropped} row(s) with a usable '{yname}' but a missing '{gname}' were excluded.",
                  severity="low", columns=[gname])
    names = sorted(by)
    if len(names) < 2:
        raise AnalysisError(f"'{gname}' has fewer than two groups with usable values")
    if len(names) > 50:
        raise AnalysisError(f"'{gname}' has {len(names)} groups; group comparison supports at most 50")
    groups = [np.array(by[n]) for n in names]
    tiny = [n for n, g in zip(names, groups) if g.size < 2]
    if tiny:
        raise AnalysisError(f"Group(s) {', '.join(repr(t) for t in tiny[:5])} have fewer than 2 values")
    if progress:
        progress(0.2, "Describing groups")
    rows = []
    for n, g in zip(names, groups):
        d = describe(g, req.options.confidence)
        rows.append({"group": n, **{k: d[k] for k in ("n", "mean", "std", "ci_low", "ci_high", "median", "q1", "q3", "min", "max")}})
        b.metric(f"{col_key(yname)}.mean:{col_key(gname)}:{col_key(n)}", f"Mean of {yname} where {gname} = {n}", d["mean"],
                 group=yname)
        b.metric(f"{col_key(yname)}.median:{col_key(gname)}:{col_key(n)}", f"Median of {yname} where {gname} = {n}",
                 d["median"], group=yname)
        b.metric(f"{col_key(yname)}.n:{col_key(gname)}:{col_key(n)}", f"n of {yname} where {gname} = {n}", d["n"],
                 basis="measured", group=yname)
    b.table("groups", f"{yname} by {gname}", [("group", gname, "text"), ("n", "n", "integer"), ("mean", "Mean", "number"),
            ("std", "Std dev", "number"), ("ci_low", "Mean CI low", "number"), ("ci_high", "Mean CI high", "number"),
            ("median", "Median", "number"), ("q1", "Q1", "number"), ("q3", "Q3", "number"), ("min", "Min", "number"),
            ("max", "Max", "number")], rows)
    b.chart(Chart(id="box", kind="box", title=f"{yname} by {gname}", y_label=yname, boxes=[box(n, g) for n, g in zip(names, groups)]))
    norms = [normality_check(g, f"{yname} in group '{n}'", alpha) for n, g in zip(names, groups)]
    lev = _levene(groups, alpha)
    indep = independence_assumption("observations within and between groups")
    normal_ok = all(c.status in (AssumptionStatus.met, AssumptionStatus.questionable) for c in norms)
    min_n = min(g.size for g in groups)
    ytag, gtag = col_key(yname), col_key(gname)
    if progress:
        progress(0.5, "Testing")
    if len(groups) == 2:
        g1, g2 = groups
        n1, n2 = g1.size, g2.size
        diff = float(np.mean(g1) - np.mean(g2))
        s_p = math.sqrt(((n1 - 1) * np.var(g1, ddof=1) + (n2 - 1) * np.var(g2, ddof=1)) / (n1 + n2 - 2))
        d = diff / s_p if s_p > 0 else None
        g_corr = d * (1 - 3 / (4 * (n1 + n2) - 9)) if d is not None else None
        with captured_warnings(b.lib_warnings):
            welch = st.ttest_ind(g1, g2, equal_var=False)
            student = st.ttest_ind(g1, g2, equal_var=True)
            mwu = st.mannwhitneyu(g1, g2, alternative="two-sided")
        conf = req.options.confidence
        ci_w = welch.confidence_interval(conf)
        ci_s = student.confidence_interval(conf)
        rb = 2 * float(mwu.statistic) / (n1 * n2) - 1
        h0 = f"The mean of {yname} is equal in '{names[0]}' and '{names[1]}'"
        common = dict(alpha=alpha, n=n1 + n2, estimate_name=f"Mean difference ({names[0]} - {names[1]})", estimate=diff)
        b.test(test_result(id="welch_t", name="Welch's t-test", method="scipy.stats.ttest_ind(equal_var=False)",
                           null_hypothesis=h0, statistic_name="t", statistic=welch.statistic, df=welch.df,
                           p_value=welch.pvalue, ci_low=ci_w.low, ci_high=ci_w.high, effect_size_name="Hedges' g",
                           effect_size=g_corr, effect_size_magnitude=magnitude("d", g_corr),
                           recommended=normal_ok or min_n >= 30, assumptions=[indep, *norms,
                               AssumptionCheck(assumption="Equal variances", status=AssumptionStatus.met,
                                               detail="Not required: Welch's test allows unequal variances.")],
                           interpretation=f"Mean difference {fmt(diff)}; {_sig_word(float(welch.pvalue), alpha)} "
                                          f"(p = {fmt_p(float(welch.pvalue))}).", **common))
        b.test(test_result(id="student_t", name="Student's t-test (pooled variance)", method="scipy.stats.ttest_ind(equal_var=True)",
                           null_hypothesis=h0, statistic_name="t", statistic=student.statistic, df=student.df,
                           p_value=student.pvalue, ci_low=ci_s.low, ci_high=ci_s.high, effect_size_name="Cohen's d",
                           effect_size=d, effect_size_magnitude=magnitude("d", d), recommended=False,
                           assumptions=[indep, *norms, lev],
                           interpretation="Shown for reference; Welch's test is preferred unless variances are known "
                                          f"to be equal (p = {fmt_p(float(student.pvalue))}).", **common))
        b.test(test_result(id="mann_whitney", name="Mann-Whitney U test", method="scipy.stats.mannwhitneyu(two-sided)",
                           null_hypothesis=f"{yname} values in '{names[0]}' and '{names[1]}' come from the same distribution",
                           statistic_name="U", statistic=mwu.statistic, p_value=mwu.pvalue, alpha=alpha, n=n1 + n2,
                           effect_size_name="Rank-biserial r", effect_size=rb, effect_size_magnitude=magnitude("r", rb),
                           recommended=not (normal_ok or min_n >= 30),
                           assumptions=[indep, AssumptionCheck(assumption="Similar distribution shapes (to read it as a "
                                        "difference in medians)", status=AssumptionStatus.not_checked,
                                        detail="Otherwise it tests stochastic dominance (P(X > Y) != 0.5).")],
                           interpretation=f"{_sig_word(float(mwu.pvalue), alpha).capitalize()} (p = {fmt_p(float(mwu.pvalue))}); "
                                          f"medians {fmt(float(np.median(g1)))} vs {fmt(float(np.median(g2)))}."))
        b.metric(f"test.welch_t:{ytag}:by:{gtag}.p_value", f"Welch t-test p ({yname} by {gname})", welch.pvalue, basis="estimated")
        b.metric(f"test.welch_t:{ytag}:by:{gtag}.hedges_g", f"Hedges' g ({yname} by {gname})", g_corr, basis="estimated")
        b.metric(f"test.mann_whitney:{ytag}:by:{gtag}.p_value", f"Mann-Whitney p ({yname} by {gname})", mwu.pvalue, basis="estimated")
    else:
        k, n = len(groups), sum(g.size for g in groups)
        allv = np.concatenate(groups)
        grand = float(np.mean(allv))
        ss_b = float(sum(g.size * (np.mean(g) - grand) ** 2 for g in groups))
        ss_t = float(np.sum((allv - grand) ** 2))
        ms_w = (ss_t - ss_b) / (n - k)
        eta2 = ss_b / ss_t if ss_t > 0 else None
        omega2 = (ss_b - (k - 1) * ms_w) / (ss_t + ms_w) if ss_t > 0 else None
        from statsmodels.stats.oneway import anova_oneway
        with captured_warnings(b.lib_warnings):
            f1 = st.f_oneway(*groups)
            welch = anova_oneway(groups, use_var="unequal")
            kw = st.kruskal(*groups)
        eps2 = float(kw.statistic) / (n - 1)
        h0 = f"The mean of {yname} is equal in all {k} groups of '{gname}'"
        b.test(test_result(id="welch_anova", name="Welch's ANOVA", method="statsmodels anova_oneway(use_var='unequal')",
                           null_hypothesis=h0, statistic_name="F", statistic=welch.statistic, df=welch.df_num,
                           df2=welch.df_denom, p_value=welch.pvalue, alpha=alpha, n=n, effect_size_name="omega²",
                           effect_size=omega2, effect_size_magnitude=magnitude("eta2", omega2),
                           recommended=normal_ok or min_n >= 30, assumptions=[indep, *norms,
                               AssumptionCheck(assumption="Equal variances", status=AssumptionStatus.met,
                                               detail="Not required by Welch's ANOVA.")],
                           interpretation=f"{_sig_word(float(welch.pvalue), alpha).capitalize()} (p = {fmt_p(float(welch.pvalue))})."))
        b.test(test_result(id="anova", name="One-way ANOVA", method="scipy.stats.f_oneway", null_hypothesis=h0,
                           statistic_name="F", statistic=f1.statistic, df=k - 1, df2=n - k, p_value=f1.pvalue, alpha=alpha,
                           n=n, effect_size_name="eta²", effect_size=eta2, effect_size_magnitude=magnitude("eta2", eta2),
                           recommended=False, assumptions=[indep, *norms, lev],
                           interpretation=f"Classic ANOVA, valid when variances are equal (p = {fmt_p(float(f1.pvalue))})."))
        b.test(test_result(id="kruskal", name="Kruskal-Wallis H test", method="scipy.stats.kruskal",
                           null_hypothesis=f"{yname} has the same distribution in all groups", statistic_name="H",
                           statistic=kw.statistic, df=k - 1, p_value=kw.pvalue, alpha=alpha, n=n,
                           effect_size_name="epsilon²", effect_size=eps2, effect_size_magnitude=magnitude("eta2", eps2),
                           recommended=not (normal_ok or min_n >= 30), assumptions=[indep],
                           interpretation=f"Rank-based; {_sig_word(float(kw.pvalue), alpha)} (p = {fmt_p(float(kw.pvalue))})."))
        b.metric(f"test.welch_anova:{ytag}:by:{gtag}.p_value", f"Welch ANOVA p ({yname} by {gname})", welch.pvalue, basis="estimated")
        b.metric(f"test.anova:{ytag}:by:{gtag}.eta2", f"eta² ({yname} by {gname})", eta2, basis="estimated")
        b.metric(f"test.kruskal:{ytag}:by:{gtag}.p_value", f"Kruskal-Wallis p ({yname} by {gname})", kw.pvalue, basis="estimated")
        # Post hoc: Tukey HSD (family-wise error controlled)
        with captured_warnings(b.lib_warnings):
            tk = st.tukey_hsd(*groups)
            ci = tk.confidence_interval(req.options.confidence)
        ph = []
        for i in range(k):
            for j in range(i + 1, k):
                ph.append({"a": names[i], "b": names[j], "diff": float(tk.statistic[i, j]), "ci_low": float(ci.low[i, j]),
                           "ci_high": float(ci.high[i, j]), "p_adjusted": float(tk.pvalue[i, j])})
        b.table("posthoc", "Pairwise comparisons (Tukey HSD, family-wise adjusted)",
                [("a", "Group A", "text"), ("b", "Group B", "text"), ("diff", "Mean A - B", "number"),
                 ("ci_low", "CI low", "number"), ("ci_high", "CI high", "number"), ("p_adjusted", "Adjusted p", "p_value")], ph,
                note="Tukey HSD assumes equal variances and normality; with unequal variances treat it as approximate.")
        b.finding("limitation", f"{len(ph)} pairwise comparisons: Tukey HSD p-values are adjusted for multiple "
                                "comparisons. Do not run separate t-tests per pair.", severity="low")
    rec = [t for t in b.tests if t.recommended]
    if rec:
        t0 = rec[0]
        effect = f", {t0.effect_size_name} = {fmt(t0.effect_size, 3)} ({t0.effect_size_magnitude})" if t0.effect_size is not None else ""
        b.finding("inference", f"{t0.name}: the difference in '{yname}' between groups of '{gname}' is "
                               f"{_sig_word(t0.p_value, alpha)} (p = {fmt_p(t0.p_value)}{effect}). A p-value measures "
                               "evidence against 'no difference', not the size or importance of the difference.",
                  columns=[yname, gname])
    violated = [c for c in [*norms, lev] if c.status == AssumptionStatus.violated]
    if violated:
        b.finding("limitation", "Assumption check(s) failed: " + "; ".join(f"{c.assumption} ({c.detail})" for c in violated[:4])
                  + " The recommended test is chosen accordingly.", severity="medium", columns=[yname])
    if min_n < 10:
        b.finding("limitation", f"The smallest group has {min_n} values: tests have low power, so a non-significant "
                                "result is not evidence of no difference.", severity="medium", columns=[gname])
    b.finding("limitation", "Several tests of the same hypothesis are shown. Use the one marked recommended (chosen from "
                            "the assumption checks), not the one with the smallest p-value.", severity="info")
    b.finding("limitation", "A difference between groups in observational data does not show that group membership "
                            "causes it; groups may differ in other ways.", severity="info", columns=[yname, gname])
    b.method("Recommended test: the mean-based Welch test (2 groups) or Welch ANOVA (3+ groups) when every group passes "
             "the normality check or every group has n >= 30; otherwise the rank-based Mann-Whitney / Kruskal-Wallis.")
    b.method("Effect sizes: Hedges' g = Cohen's d (pooled SD) x (1 - 3 / (4(n1 + n2) - 9)); rank-biserial r = 2U / (n1 n2) - 1; "
             "eta² = SS_between / SS_total; omega² = (SS_b - (k - 1) MS_w) / (SS_t + MS_w); epsilon² = H / (n - 1). "
             "Magnitude labels follow Cohen (1988) conventions.")
    b.summary_parts.append(f"{yname} compared across {len(names)} groups of {gname}")


# ---------------------------------------------------------------- hypothesis tests
def hypothesis_test(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    kind = req.options.test
    {"one_sample": _one_sample, "paired": _paired, "chi_square": _chi_square, "normality": _normality}[kind](table, req, b)


def _one_sample(table: LoadedTable, req: StatisticsRequest, b: Builder) -> None:
    alpha, mu0, conf = req.options.alpha, req.options.mu0, req.options.confidence
    name = req.variables[0]
    col = numeric(table, name)
    b.variables.append(col.summary("variable"))
    if not col.usable:
        raise AnalysisError(col.reason or f"'{name}' is not numeric")
    b.exclusions(col)
    x = col.values
    n = x.size
    if n < 3:
        raise AnalysisError(f"A one-sample test needs at least 3 values; '{name}' has {n}")
    if np.ptp(x) == 0:
        raise AnalysisError(f"All values of '{name}' are equal; the test is not defined")
    norm = normality_check(x, name, alpha)
    indep = independence_assumption()
    tt = st.ttest_1samp(x, mu0)
    ci = tt.confidence_interval(conf)
    d = (float(np.mean(x)) - mu0) / float(np.std(x, ddof=1))
    normal_ok = norm.status in (AssumptionStatus.met, AssumptionStatus.questionable) or n >= 30
    b.test(test_result(id="one_sample_t", name="One-sample t-test", method="scipy.stats.ttest_1samp",
                       null_hypothesis=f"The mean of {name} equals {mu0}", statistic_name="t", statistic=tt.statistic,
                       df=tt.df, p_value=tt.pvalue, alpha=alpha, n=n, estimate_name="Mean", estimate=float(np.mean(x)),
                       ci_low=ci.low, ci_high=ci.high, effect_size_name="Cohen's d", effect_size=d,
                       effect_size_magnitude=magnitude("d", d), recommended=normal_ok, assumptions=[indep, norm],
                       interpretation=f"Mean {fmt(float(np.mean(x)))} vs {mu0}: {_sig_word(float(tt.pvalue), alpha)} "
                                      f"(p = {fmt_p(float(tt.pvalue))})."))
    diffs = x - mu0
    if np.all(diffs == 0):
        b.finding("limitation", "Every value equals the hypothesised value; the Wilcoxon test is not defined.", severity="low")
    else:
        with captured_warnings(b.lib_warnings):
            w = st.wilcoxon(diffs)
        nz = int(np.count_nonzero(diffs))
        r_rb = None
        pos = float(np.sum(st.rankdata(np.abs(diffs[diffs != 0]))[diffs[diffs != 0] > 0]))
        total_rank = nz * (nz + 1) / 2
        r_rb = (2 * pos - total_rank) / total_rank if total_rank else None
        b.test(test_result(id="wilcoxon", name="Wilcoxon signed-rank test", method="scipy.stats.wilcoxon (zero differences dropped)",
                           null_hypothesis=f"The distribution of {name} is symmetric about {mu0}", statistic_name="W",
                           statistic=w.statistic, p_value=w.pvalue, alpha=alpha, n=nz, estimate_name="Median",
                           estimate=float(np.median(x)), effect_size_name="Matched rank-biserial r", effect_size=r_rb,
                           effect_size_magnitude=magnitude("r", r_rb), recommended=not normal_ok,
                           assumptions=[indep, AssumptionCheck(assumption="Symmetric distribution about the median",
                                        status=AssumptionStatus.not_checked, detail="Needed to read it as a test of the median.")],
                           interpretation=f"Median {fmt(float(np.median(x)))}: {_sig_word(float(w.pvalue), alpha)} "
                                          f"(p = {fmt_p(float(w.pvalue))})."))
    b.metric(f"test.one_sample_t:{col_key(name)}.p_value", f"One-sample t-test p ({name} vs {mu0})", tt.pvalue, basis="estimated")
    b.metric(f"test.one_sample_t:{col_key(name)}.cohens_d", f"Cohen's d ({name} vs {mu0})", d, basis="estimated")
    _test_findings(b, alpha, [name])
    b.method(f"H0: mean = {mu0} (two-sided). The t-test assumes independent, approximately normal values (or n >= 30); "
             "the Wilcoxon signed-rank test is the rank-based alternative. Cohen's d = (mean - mu0) / sd.")
    b.summary_parts.append(f"one-sample tests of {name} against {mu0}")


def _paired(table: LoadedTable, req: StatisticsRequest, b: Builder) -> None:
    alpha, conf = req.options.alpha, req.options.confidence
    a, c = req.variables
    mat, rows, cols = numeric_frame(table, [a, c])
    for col in cols:
        b.variables.append(col.summary("variable"))
        b.exclusions(col)
    n = mat.shape[0]
    if n < 3:
        raise AnalysisError(f"A paired test needs at least 3 complete pairs; found {n}")
    diffs = mat[:, 0] - mat[:, 1]
    if np.ptp(diffs) == 0:
        raise AnalysisError("All paired differences are equal; the test is not defined")
    b.finding("fact", f"{n} complete pairs used (rows where both '{a}' and '{c}' are usable).", columns=[a, c])
    norm = normality_check(diffs, f"the differences {a} - {c}", alpha)
    indep = independence_assumption("pairs")
    tt = st.ttest_rel(mat[:, 0], mat[:, 1])
    ci = tt.confidence_interval(conf)
    dz = float(np.mean(diffs) / np.std(diffs, ddof=1))
    normal_ok = norm.status in (AssumptionStatus.met, AssumptionStatus.questionable) or n >= 30
    b.test(test_result(id="paired_t", name="Paired t-test", method="scipy.stats.ttest_rel",
                       null_hypothesis=f"The mean difference {a} - {c} is 0", statistic_name="t", statistic=tt.statistic,
                       df=tt.df, p_value=tt.pvalue, alpha=alpha, n=n, estimate_name="Mean difference",
                       estimate=float(np.mean(diffs)), ci_low=ci.low, ci_high=ci.high, effect_size_name="Cohen's dz",
                       effect_size=dz, effect_size_magnitude=magnitude("d", dz), recommended=normal_ok,
                       assumptions=[indep, norm], interpretation=f"Mean difference {fmt(float(np.mean(diffs)))}: "
                       f"{_sig_word(float(tt.pvalue), alpha)} (p = {fmt_p(float(tt.pvalue))})."))
    if np.any(diffs != 0):
        with captured_warnings(b.lib_warnings):
            w = st.wilcoxon(mat[:, 0], mat[:, 1])
        b.test(test_result(id="wilcoxon_paired", name="Wilcoxon signed-rank test (paired)", method="scipy.stats.wilcoxon",
                           null_hypothesis=f"The differences {a} - {c} are symmetric about 0", statistic_name="W",
                           statistic=w.statistic, p_value=w.pvalue, alpha=alpha, n=int(np.count_nonzero(diffs)),
                           estimate_name="Median difference", estimate=float(np.median(diffs)), recommended=not normal_ok,
                           assumptions=[indep], interpretation=f"{_sig_word(float(w.pvalue), alpha).capitalize()} "
                                                               f"(p = {fmt_p(float(w.pvalue))})."))
    b.chart(Chart(id="hist", kind="histogram", title=f"Paired differences {a} - {c}", x_label="Difference", y_label="Count",
                  bins=histogram(diffs)))
    b.metric(f"test.paired_t:{col_key(a)}:{col_key(c)}.p_value", f"Paired t-test p ({a} - {c})", tt.pvalue, basis="estimated")
    b.metric(f"test.paired_t:{col_key(a)}:{col_key(c)}.mean_diff", f"Mean difference ({a} - {c})", float(np.mean(diffs)), basis="estimated")
    _test_findings(b, alpha, [a, c])
    b.method("Pairs are the rows where both columns are usable. The paired t-test assumes independent pairs and "
             "approximately normal differences (or n >= 30). Cohen's dz = mean difference / sd of differences.")
    b.summary_parts.append(f"paired tests of {a} and {c} ({n} pairs)")


def _chi_square(table: LoadedTable, req: StatisticsRequest, b: Builder) -> None:
    alpha = req.options.alpha
    a, c = req.variables
    la, lc = text_values(require_column(table, a)), text_values(require_column(table, c))
    for name, labels in ((a, la), (c, lc)):
        miss = sum(1 for v in labels if v is None)
        b.variables.append(VariableSummary(name=name, role="variable", inferred_type=table.column_types.get(name, InferredType.empty),
                                           total=len(labels), used=len(labels) - miss, missing=miss))
    pairs = [(x, y) for x, y in zip(la, lc) if x is not None and y is not None]
    dropped = len(la) - len(pairs)
    ra, rc = sorted({p[0] for p in pairs}), sorted({p[1] for p in pairs})
    if len(ra) < 2 or len(rc) < 2:
        raise AnalysisError("Both columns need at least two categories among complete rows")
    if len(ra) > 50 or len(rc) > 50:
        raise AnalysisError("A contingency table supports at most 50 categories per column")
    cnt = Counter(pairs)
    obs = np.array([[cnt.get((x, y), 0) for y in rc] for x in ra], dtype=float)
    n = int(obs.sum())
    if dropped:
        b.finding("fact", f"{dropped} row(s) with a missing value in either column were excluded.", severity="low", columns=[a, c])
    chi2, p, dof, exp = st.chi2_contingency(obs, correction=True)
    chi2_u = st.chi2_contingency(obs, correction=False)[0]
    v = math.sqrt(chi2_u / (n * (min(obs.shape) - 1)))
    low5 = float((exp < 5).mean())
    below1 = int((exp < 1).sum())
    ok = low5 <= 0.2 and below1 == 0
    exp_check = AssumptionCheck(assumption="Expected counts large enough (>= 5 in at least 80% of cells, none < 1)",
                                status=AssumptionStatus.met if ok else AssumptionStatus.violated,
                                detail=f"{low5:.0%} of cells have expected count < 5; {below1} below 1.")
    indep = independence_assumption("rows (each row counted once)")
    is2x2 = obs.shape == (2, 2)
    b.test(test_result(id="chi_square", name="Pearson chi-square test of independence",
                       method="scipy.stats.chi2_contingency" + (" (Yates continuity correction for 2x2)" if is2x2 else ""),
                       null_hypothesis=f"'{a}' and '{c}' are independent", statistic_name="chi²", statistic=chi2, df=dof,
                       p_value=p, alpha=alpha, n=n, effect_size_name="Cramér's V", effect_size=v,
                       effect_size_magnitude=magnitude("v", v), recommended=ok or not is2x2, assumptions=[indep, exp_check],
                       interpretation=f"Association {_sig_word(float(p), alpha)} (p = {fmt_p(float(p))}); Cramér's V = {v:.3f}."))
    if is2x2:
        odds, fp = st.fisher_exact(obs)
        b.test(test_result(id="fisher_exact", name="Fisher's exact test", method="scipy.stats.fisher_exact (two-sided)",
                           null_hypothesis=f"'{a}' and '{c}' are independent", statistic_name="odds ratio", statistic=odds,
                           p_value=fp, alpha=alpha, n=n, estimate_name="Odds ratio", estimate=odds, recommended=not ok,
                           assumptions=[indep, AssumptionCheck(assumption="Fixed margins", status=AssumptionStatus.not_checked,
                                        detail="Exact conditional test; conservative otherwise.")],
                           interpretation=f"Exact p = {fmt_p(float(fp))}."))
    elif not ok:
        b.finding("limitation", "Expected counts are too small for the chi-square approximation; merge sparse categories "
                                "or collect more data. The p-value may be inaccurate.", severity="medium", columns=[a, c])
    b.table("contingency", f"Observed counts: {a} (rows) x {c} (columns)",
            [("row", a, "text")] + [(f"c{j}", str(y), "integer") for j, y in enumerate(rc)] + [("total", "Total", "integer")],
            [{"row": x, **{f"c{j}": int(obs[i, j]) for j in range(len(rc))}, "total": int(obs[i].sum())} for i, x in enumerate(ra)])
    b.table("expected", "Expected counts under independence",
            [("row", a, "text")] + [(f"c{j}", str(y), "number") for j, y in enumerate(rc)],
            [{"row": x, **{f"c{j}": float(exp[i, j]) for j in range(len(rc))}} for i, x in enumerate(ra)])
    b.metric(f"test.chi_square:{col_key(a)}:{col_key(c)}.p_value", f"Chi-square p ({a} x {c})", p, basis="estimated")
    b.metric(f"test.chi_square:{col_key(a)}:{col_key(c)}.cramers_v", f"Cramér's V ({a} x {c})", v, basis="estimated")
    _test_findings(b, alpha, [a, c])
    b.finding("limitation", CAUSATION, severity="info", columns=[a, c])
    b.method("Categories are compared as text. Cramér's V = sqrt(chi² / (n (min(r, c) - 1))) using the uncorrected chi². "
             "For 2x2 tables the reported chi² uses Yates' correction and Fisher's exact test is shown.")
    b.summary_parts.append(f"chi-square test of {a} x {c} ({len(ra)}x{len(rc)}, n = {n})")


def _normality(table: LoadedTable, req: StatisticsRequest, b: Builder) -> None:
    from .basic import _normality_tests
    alpha = req.options.alpha
    tested = 0
    for name in req.variables:
        col = numeric(table, name)
        b.variables.append(col.summary("variable"))
        if not col.usable or col.n < 3 or np.ptp(col.values) == 0:
            b.skipped.append(name)
            b.finding("limitation", f"'{name}' was skipped: " + (col.reason or "fewer than 3 values or constant") + ".",
                      severity="low", columns=[name])
            continue
        b.exclusions(col)
        sub = Builder(prefix="tmp")
        _normality_tests(col.values, name, alpha, sub)
        for t in sub.tests:
            b.test(t.model_copy(update={"id": f"{t.id}:{col_key(name)}", "name": f"{t.name}: {name}"}))
        b.metric(f"{col_key(name)}.shapiro_p", f"Shapiro-Wilk p of {name}",
                 next((t.p_value for t in sub.tests if t.id == "shapiro"), None), basis="estimated", group=name)
        tested += 1
    if not tested:
        raise AnalysisError("No selected column could be tested for normality")
    _test_findings(b, alpha, req.variables)
    b.method("Shapiro-Wilk (3 <= n <= 5000), D'Agostino-Pearson K² (n >= 8; reliable from n >= 20) and Anderson-Darling. "
             "Failing to reject normality is not proof of normality; with large n trivial deviations are significant.")
    b.summary_parts.append(f"normality tests for {tested} column(s)")


def _test_findings(b: Builder, alpha: float, columns: list[str]) -> None:
    rec = [t for t in b.tests if t.recommended] or b.tests
    for t in rec:
        effect = f"; {t.effect_size_name} = {fmt(t.effect_size, 3)} ({t.effect_size_magnitude})" if t.effect_size is not None and t.effect_size_magnitude else ""
        b.finding("inference", f"{t.name}: {_sig_word(t.p_value, alpha)} at alpha = {alpha} (p = {fmt_p(t.p_value)}{effect}).",
                  columns=columns)
    violated = [a for t in b.tests for a in t.assumptions if a.status == AssumptionStatus.violated]
    if violated:
        seen = []
        for a in violated:
            if a.assumption not in seen:
                seen.append(a.assumption)
        b.finding("limitation", "Violated assumption(s): " + "; ".join(seen[:5]) + ". Prefer the test marked recommended.",
                  severity="medium", columns=columns)
    if len(b.tests) > 1:
        b.finding("limitation", f"{len(b.tests)} tests are reported. When several hypotheses are tested, some will be "
                                "significant by chance (about 1 in 20 at alpha = 0.05); alternatives of the same hypothesis "
                                "should not be chosen by their p-value.", severity="info")
