"""Ordinary least squares regression with diagnostics (statsmodels)."""

from __future__ import annotations

import math

import numpy as np
from scipy import stats as st

from app.engines.datasets import LoadedTable
from app.models.files import InferredType
from app.models.statistics import (AssumptionCheck, AssumptionStatus, Chart, Point, Series, StatisticsRequest,
                                   VariableSummary)

from .common import (AnalysisError, Builder, CancelCheck, Progress, captured_warnings, col_key, fmt, fmt_p,
                     independence_assumption, numeric, require_column, test_result, text_values, thin)
from .inference import CAUSATION

MAX_LEVELS = 20


def regression(table: LoadedTable, req: StatisticsRequest, b: Builder, cancel: CancelCheck, progress: Progress) -> None:
    import statsmodels.api as sm
    from statsmodels.stats.diagnostic import het_breuschpagan
    from statsmodels.stats.outliers_influence import variance_inflation_factor
    from statsmodels.stats.stattools import durbin_watson, jarque_bera

    alpha, conf = req.options.alpha, req.options.confidence
    height = table.df.height
    yname = req.variables[0]
    ycol = numeric(table, yname)
    b.variables.append(ycol.summary("outcome"))
    if not ycol.usable:
        raise AnalysisError(ycol.reason or f"'{yname}' is not numeric")
    b.exclusions(ycol)
    mask = np.zeros(height, dtype=bool)
    mask[ycol.rows] = True
    yfull = np.full(height, np.nan)
    yfull[ycol.rows] = ycol.values
    blocks: list[tuple[str, list[str], np.ndarray]] = []  # (predictor, design column names, matrix)
    for pname in req.predictors:
        s = require_column(table, pname)
        inferred = table.column_types.get(pname, InferredType.empty)
        pc = numeric(table, pname)
        if pc.usable and inferred in (InferredType.integer, InferredType.float):
            b.variables.append(pc.summary("predictor"))
            b.exclusions(pc)
            m = np.zeros(height, dtype=bool)
            m[pc.rows] = True
            mask &= m
            full = np.full(height, np.nan)
            full[pc.rows] = pc.values
            blocks.append((pname, [pname], full[:, None]))
            continue
        if inferred in (InferredType.string, InferredType.mixed, InferredType.boolean):
            labels = text_values(s)
            b.variables.append(VariableSummary(name=pname, role="predictor (categorical)", inferred_type=inferred,
                                               total=height, used=height - s.null_count(), missing=s.null_count()))
            mask &= np.array([v is not None for v in labels])
            levels = sorted({v for v in labels if v is not None})
            if len(levels) < 2:
                raise AnalysisError(f"Categorical predictor '{pname}' has fewer than two levels")
            if len(levels) > MAX_LEVELS:
                raise AnalysisError(f"Categorical predictor '{pname}' has {len(levels)} levels (at most {MAX_LEVELS})")
            ref = levels[0]
            dummies = [lv for lv in levels[1:]]
            mat = np.array([[1.0 if v == lv else 0.0 for lv in dummies] for v in labels]) if height else np.empty((0, len(dummies)))
            blocks.append((pname, [f"{pname}[{lv}]" for lv in dummies], mat))
            b.finding("assumption", f"'{pname}' is dummy-coded with reference level '{ref}'; each coefficient is the "
                                    f"difference from '{ref}' holding the other predictors fixed.", columns=[pname])
            continue
        raise AnalysisError(f"Predictor '{pname}' is {inferred.value}; use numeric or categorical predictors")
    rows = np.flatnonzero(mask)
    names = [n for _, cols, _ in blocks for n in cols]
    X = np.column_stack([mat[rows] for _, _, mat in blocks]) if blocks else np.empty((rows.size, 0))
    y = yfull[rows]
    n, p = X.shape
    b.finding("fact", f"{n} of {height} rows are complete for '{yname}' and all predictors (listwise deletion).",
              severity="medium" if height and n / height < 0.8 else "info")
    if n < p + 3:
        raise AnalysisError(f"Regression with {p} predictor term(s) needs at least {p + 3} complete rows; found {n}")
    const_cols = [names[j] for j in range(p) if np.ptp(X[:, j]) == 0]
    if const_cols:
        raise AnalysisError(f"Predictor term(s) {', '.join(const_cols)} are constant among complete rows")
    exog = sm.add_constant(X, has_constant="add")
    if np.linalg.matrix_rank(exog) < exog.shape[1]:
        raise AnalysisError("Predictors are perfectly collinear (one is a linear combination of others)")
    if progress:
        progress(0.3, "Fitting OLS")
    with captured_warnings(b.lib_warnings):
        model = sm.OLS(y, exog)
        fit = model.fit(cov_type="HC3") if req.options.robust_se else model.fit()
    terms = ["(intercept)"] + names
    ci = fit.conf_int(alpha=1 - conf)
    coef_rows = []
    for j, term in enumerate(terms):
        coef_rows.append({"term": term, "coef": fit.params[j], "se": fit.bse[j], "t": fit.tvalues[j], "p": fit.pvalues[j],
                          "ci_low": ci[j, 0], "ci_high": ci[j, 1]})
    b.table("coefficients", "Coefficients" + (" (HC3 robust standard errors)" if req.options.robust_se else ""),
            [("term", "Term", "text"), ("coef", "Coefficient", "number"), ("se", "Std error", "number"),
             ("t", "z" if req.options.robust_se else "t", "number"), ("p", "p", "p_value"),
             ("ci_low", "CI low", "number"), ("ci_high", "CI high", "number")], coef_rows)
    resid = np.asarray(fit.resid)
    fitted = np.asarray(fit.fittedvalues)
    # Diagnostics
    if progress:
        progress(0.6, "Diagnostics")
    with captured_warnings(b.lib_warnings):
        bp = het_breuschpagan(resid, exog)
        jb, jb_p, _, _ = jarque_bera(resid)
        dw = float(durbin_watson(resid))
        infl = fit.get_influence() if not req.options.robust_se else sm.OLS(y, exog).fit().get_influence()
        cooks = np.asarray(infl.cooks_distance[0])
    vifs = []
    if p >= 2:
        for j in range(1, exog.shape[1]):
            with captured_warnings(b.lib_warnings):
                vifs.append({"term": terms[j], "vif": float(variance_inflation_factor(exog, j))})
        b.table("vif", "Variance inflation factors", [("term", "Term", "text"), ("vif", "VIF", "number")], vifs,
                note="VIF above 5 (and especially 10) indicates strong collinearity: coefficients are unstable.")
    het = AssumptionCheck(assumption="Constant residual variance (homoscedasticity)",
                          status=AssumptionStatus.met if bp[1] >= alpha else AssumptionStatus.violated,
                          method="Breusch-Pagan (statsmodels het_breuschpagan)", statistic=float(bp[0]), p_value=float(bp[1]),
                          detail=f"p = {fmt_p(float(bp[1]))}" + ("" if bp[1] >= alpha else
                                 (": robust (HC3) standard errors are in use." if req.options.robust_se else
                                  ": standard errors may be wrong; consider robust (HC3) standard errors.")))
    if req.options.robust_se and het.status == AssumptionStatus.violated:
        het = het.model_copy(update={"status": AssumptionStatus.questionable})
    norm = AssumptionCheck(assumption="Normally distributed residuals", status=AssumptionStatus.met if jb_p >= alpha else
                           (AssumptionStatus.questionable if n >= 100 else AssumptionStatus.violated),
                           method="Jarque-Bera", statistic=float(jb), p_value=float(jb_p),
                           detail=f"p = {fmt_p(float(jb_p))}" + ("; with large n inference is fairly robust." if n >= 100 else ""))
    auto = AssumptionCheck(assumption="Independent residuals", status=AssumptionStatus.met if 1.5 <= dw <= 2.5 else AssumptionStatus.violated,
                           method="Durbin-Watson (row order)", statistic=dw,
                           detail=f"DW = {dw:.2f}; meaningful only when rows have a natural order (for example time).")
    max_vif = max((v["vif"] for v in vifs), default=None)
    coll = AssumptionCheck(assumption="No strong multicollinearity",
                           status=AssumptionStatus.not_checked if max_vif is None else
                           AssumptionStatus.met if max_vif < 5 else AssumptionStatus.questionable if max_vif < 10 else AssumptionStatus.violated,
                           method="VIF", statistic=max_vif,
                           detail="One predictor term." if max_vif is None else f"Largest VIF {max_vif:.2f}.")
    lin = AssumptionCheck(assumption="Linear relationship in the parameters", status=AssumptionStatus.not_checked,
                          detail="Inspect the residuals-vs-fitted plot: a curved pattern means the linear model misses structure.")
    influential = int((cooks > 4 / n).sum())
    infl_check = AssumptionCheck(assumption="No unduly influential observations",
                                 status=AssumptionStatus.met if influential == 0 else AssumptionStatus.questionable,
                                 method="Cook's distance > 4/n", statistic=float(cooks.max()) if cooks.size else None,
                                 detail=f"{influential} observation(s) above 4/n = {4 / n:.3f}.")
    assumptions = [lin, independence_assumption(), auto, het, norm, coll, infl_check]
    b.test(test_result(id="ols_f", name="Overall F-test of the regression", method="statsmodels OLS" + (" (HC3, Wald F)" if req.options.robust_se else ""),
                       null_hypothesis="All slope coefficients are 0", statistic_name="F", statistic=fit.fvalue,
                       df=fit.df_model, df2=fit.df_resid, p_value=fit.f_pvalue, alpha=alpha, n=n, effect_size_name="R²",
                       effect_size=fit.rsquared, assumptions=assumptions,
                       interpretation=f"R² = {fit.rsquared:.3f} (adjusted {fit.rsquared_adj:.3f}): the predictors account for "
                                      f"{fit.rsquared:.1%} of the variance of '{yname}' in this sample; the model is "
                                      f"{'statistically significant' if fit.f_pvalue < alpha else 'not statistically significant'} "
                                      f"(p = {fmt_p(float(fit.f_pvalue))})."))
    b.table("fit", "Model fit", [("stat", "Statistic", "text"), ("value", "Value", "number")], [
        {"stat": "Observations", "value": n}, {"stat": "R²", "value": fit.rsquared},
        {"stat": "Adjusted R²", "value": fit.rsquared_adj}, {"stat": "Residual std error", "value": math.sqrt(fit.scale)},
        {"stat": "F", "value": fit.fvalue}, {"stat": "AIC", "value": fit.aic}, {"stat": "BIC", "value": fit.bic},
        {"stat": "Condition number", "value": fit.condition_number}, {"stat": "Durbin-Watson", "value": dw},
        {"stat": "Breusch-Pagan p", "value": bp[1]}, {"stat": "Jarque-Bera p", "value": jb_p},
        {"stat": "Influential points (Cook > 4/n)", "value": influential}])
    yk = col_key(yname)
    b.metric(f"ols:{yk}.r2", f"R² of OLS for {yname}", fit.rsquared, basis="estimated")
    b.metric(f"ols:{yk}.adj_r2", f"Adjusted R² of OLS for {yname}", fit.rsquared_adj, basis="estimated")
    b.metric(f"ols:{yk}.n", f"Observations in OLS for {yname}", n, basis="measured")
    b.metric(f"ols:{yk}.f_p_value", f"F-test p of OLS for {yname}", fit.f_pvalue, basis="estimated")
    for r in coef_rows:
        tk = "intercept" if r["term"] == "(intercept)" else col_key(r["term"])
        b.metric(f"ols:{yk}.coef:{tk}", f"Coefficient of {r['term']} (OLS for {yname})", r["coef"], basis="estimated", group=r["term"])
        b.metric(f"ols:{yk}.p:{tk}", f"p-value of {r['term']} (OLS for {yname})", r["p"], basis="estimated", group=r["term"])
    # Charts
    idx = thin(n)
    b.chart(Chart(id="resid", kind="scatter", title="Residuals against fitted values", x_label="Fitted", y_label="Residual",
                  series=[Series(name="Residuals", style="points", points=[Point(x=float(fitted[i]), y=float(resid[i])) for i in idx]),
                          Series(name="Zero", style="dashed", points=[Point(x=float(fitted.min()), y=0.0), Point(x=float(fitted.max()), y=0.0)])]))
    if p == 1 and len(blocks) == 1 and blocks[0][1] == [blocks[0][0]]:
        x = X[:, 0]
        lo, hi = float(x.min()), float(x.max())
        b0, b1 = float(fit.params[0]), float(fit.params[1])
        b.chart(Chart(id="fit", kind="scatter", title=f"{yname} against {names[0]} with fitted line", x_label=names[0], y_label=yname,
                      series=[Series(name="Observations", style="points", points=[Point(x=float(x[i]), y=float(y[i])) for i in idx]),
                              Series(name=f"Fitted: {yname} = {b0:.4g} + {b1:.4g} x {names[0]}", style="line",
                                     points=[Point(x=lo, y=b0 + b1 * lo), Point(x=hi, y=b0 + b1 * hi)])]))
    sr = np.sort(resid / math.sqrt(fit.scale))
    pp = (np.arange(1, n + 1) - 0.5) / n
    th = st.norm.ppf(pp)
    qidx = thin(n, 500)
    b.chart(Chart(id="qq", kind="qq", title="Normal Q-Q plot of standardised residuals", x_label="Theoretical quantile",
                  y_label="Standardised residual", series=[
                      Series(name="Residuals", style="points", points=[Point(x=float(th[i]), y=float(sr[i])) for i in qidx]),
                      Series(name="Reference", style="dashed", points=[Point(x=float(th[0]), y=float(th[0])), Point(x=float(th[-1]), y=float(th[-1]))])]))
    if influential:
        top = np.argsort(-cooks, kind="stable")[:20]
        b.table("influence", "Most influential observations (Cook's distance)",
                [("row", "Data row (1-based)", "integer"), ("cooks", "Cook's distance", "number"), ("residual", "Residual", "number")],
                [{"row": int(rows[i]) + 1, "cooks": float(cooks[i]), "residual": float(resid[i])} for i in top if cooks[i] > 4 / n])
    # Findings
    for r in coef_rows[1:]:
        sig = r["p"] < alpha
        b.finding("inference", f"'{r['term']}': coefficient {fmt(r['coef'])} ({int(conf * 100)}% CI {fmt(r['ci_low'])} to "
                               f"{fmt(r['ci_high'])}), p = {fmt_p(r['p'])}: holding the other predictors fixed, a one-unit "
                               f"higher '{r['term']}' is associated with a {fmt(r['coef'])} difference in '{yname}' "
                               f"({'statistically significant' if sig else 'not statistically significant'}).", columns=[yname])
    b.finding("calculation", f"R² = {fit.rsquared:.3f}, adjusted R² = {fit.rsquared_adj:.3f}, n = {n}.", columns=[yname])
    bad = [a for a in assumptions if a.status == AssumptionStatus.violated]
    if bad:
        b.finding("limitation", "Diagnostics flag: " + "; ".join(f"{a.assumption} ({a.detail})" for a in bad) +
                  ". Interpret p-values and intervals with caution.", severity="medium", columns=[yname])
    if n < 10 * p:
        b.finding("limitation", f"{n} observations for {p} predictor term(s) is fewer than the rule of thumb of 10 per term; "
                                "estimates may be unstable and overfitted.", severity="medium")
    if len(coef_rows) > 2:
        b.finding("limitation", f"{len(coef_rows) - 1} coefficients are tested; with several tests some may be significant by "
                                "chance. The p-values are not adjusted.", severity="low")
    b.finding("limitation", CAUSATION + " Regression coefficients describe associations in this data, conditional on the "
                            "chosen predictors; omitted variables can bias them.", severity="info", columns=[yname, *req.predictors])
    b.method("Ordinary least squares (statsmodels OLS) with an intercept, on rows complete for all variables (listwise "
             "deletion). Text predictors are dummy-coded against their first level in sorted order.")
    b.method("Diagnostics: Breusch-Pagan (heteroscedasticity), Jarque-Bera (residual normality), Durbin-Watson (residual "
             "autocorrelation in row order), VIF (collinearity), condition number and Cook's distance (influence, > 4/n)."
             + (" Standard errors are HC3 heteroscedasticity-robust." if req.options.robust_se else ""))
    b.summary_parts.append(f"OLS of {yname} on {', '.join(req.predictors)} (n = {n}, R² = {fit.rsquared:.3f})")
