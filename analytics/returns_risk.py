"""Time-weighted returns, appraisal de-smoothing and CFA-curriculum risk statistics.

All return series here are quarterly; annualisation uses periods_per_year = 4.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

PPY = 4


# ------------------------------------------------------------ Modified Dietz / TWR
def modified_dietz(cf: pd.DataFrame, nav: pd.DataFrame, by: str | None = None) -> pd.DataFrame:
    """Quarterly Modified Dietz return:
        R = (EMV - BMV - CF) / (BMV + sum_i w_i * CF_i),   w_i = (D - d_i) / D
    CF are external flows INTO the portfolio (contributions +, distributions -)."""
    keys = ["quarter_end"] + ([by] if by else [])
    n = nav.groupby(keys).nav_usd.sum().rename("emv").reset_index()
    if by:
        n = n.sort_values([by, "quarter_end"])
        n["bmv"] = n.groupby(by).emv.shift(1).fillna(0.0)
    else:
        n = n.sort_values("quarter_end"); n["bmv"] = n.emv.shift(1).fillna(0.0)
    f = cf.copy()
    f["flow_in"] = -f.amount_usd
    q_start = f.quarter_end.dt.to_period("Q").dt.start_time
    D = (f.quarter_end - q_start).dt.days + 1
    f["w"] = (f.quarter_end - f.value_date).dt.days / D
    f["wcf"] = f.flow_in * f.w
    g = f.groupby(keys)[["flow_in", "wcf"]].sum().reset_index()
    r = n.merge(g, on=keys, how="left").fillna({"flow_in": 0.0, "wcf": 0.0})
    denom = r.bmv + r.wcf
    r["ret"] = np.where(denom > 1e-6 * r.emv.abs().max(), (r.emv - r.bmv - r.flow_in) / denom, np.nan)
    return r


def chain_link(r: pd.Series) -> float:
    r = r.dropna()
    return float(np.prod(1 + r) - 1) if len(r) else np.nan


def annualise(total: float, n_periods: int, ppy: int = PPY) -> float:
    return (1 + total) ** (ppy / n_periods) - 1 if n_periods > 0 else np.nan


# ------------------------------------------------------------- appraisal de-smoothing
def geltner_unsmooth(r: pd.Series) -> tuple[pd.Series, float]:
    """Geltner (1993): r*_t = (r_t - rho * r_{t-1}) / (1 - rho), rho = AR(1) coefficient.
    Removes appraisal-lag smoothing that understates volatility and correlation."""
    x = r.dropna()
    rho = float(x.autocorr(lag=1)) if len(x) > 8 else 0.0
    rho = min(max(rho, 0.0), 0.95)
    u = (x - rho * x.shift(1)) / (1 - rho)
    return u.reindex(r.index), rho


# -------------------------------------------------------------------------- risk stats
def drawdown(r: pd.Series) -> pd.Series:
    w = (1 + r.fillna(0)).cumprod()
    return w / w.cummax() - 1


def risk_table(rp: pd.Series, rb: pd.Series, rf_annual: float = 0.025, mar_annual: float = 0.0,
               conf: float = 0.95) -> dict:
    """Return/risk statistics (CFA Level I-III portfolio management & GIPS conventions)."""
    df = pd.concat([rp.rename("p"), rb.rename("b")], axis=1).dropna()
    p, b = df.p, df.b
    n = len(p)
    if n < 6:
        return {}
    rf_q = (1 + rf_annual) ** (1 / PPY) - 1
    mar_q = (1 + mar_annual) ** (1 / PPY) - 1
    ann_p = annualise(chain_link(p), n); ann_b = annualise(chain_link(b), n)
    vol_p = p.std(ddof=1) * np.sqrt(PPY); vol_b = b.std(ddof=1) * np.sqrt(PPY)
    ex = p - rf_q
    downside = np.sqrt(np.mean(np.minimum(p - mar_q, 0) ** 2)) * np.sqrt(PPY)
    slope, intercept, r_val, _, _ = stats.linregress(b - rf_q, p - rf_q)
    beta = slope
    jensen = (1 + intercept) ** PPY - 1                   # annualised Jensen's alpha (CAPM)
    active = p - b
    te = active.std(ddof=1) * np.sqrt(PPY)
    dd = drawdown(p)
    mdd = dd.min()
    sharpe = (ann_p - rf_annual) / vol_p if vol_p else np.nan
    sharpe_b = (ann_b - rf_annual) / vol_b if vol_b else np.nan
    z = stats.norm.ppf(1 - conf)
    s, k = stats.skew(p), stats.kurtosis(p)                 # excess kurtosis
    z_cf = z + (z ** 2 - 1) * s / 6 + (z ** 3 - 3 * z) * k / 24 - (2 * z ** 3 - 5 * z) * s ** 2 / 36
    var_hist = -np.quantile(p, 1 - conf)
    cvar_hist = -p[p <= np.quantile(p, 1 - conf)].mean()
    up, dn = b > 0, b < 0
    return {
        "Annualised return": ann_p, "Benchmark annualised return": ann_b, "Excess return (geometric)": (1 + ann_p) / (1 + ann_b) - 1,
        "Volatility (ann.)": vol_p, "Benchmark volatility (ann.)": vol_b,
        "Sharpe ratio": sharpe, "Benchmark Sharpe": sharpe_b,
        "Sortino ratio": (ann_p - mar_annual) / downside if downside else np.nan,
        "Downside deviation (ann.)": downside,
        "Beta": beta, "Jensen's alpha (ann.)": jensen, "R-squared": r_val ** 2, "Correlation": p.corr(b),
        "Treynor ratio": (ann_p - rf_annual) / beta if beta else np.nan,
        "M-squared (Modigliani)": rf_annual + sharpe * vol_b if vol_p else np.nan,
        "Tracking error (ann.)": te, "Information ratio": (ann_p - ann_b) / te if te else np.nan,
        "Max drawdown": mdd, "Calmar ratio": ann_p / abs(mdd) if mdd < 0 else np.nan,
        f"VaR {int(conf*100)}% - historical (qtr)": var_hist,
        f"VaR {int(conf*100)}% - parametric (qtr)": -(p.mean() + z * p.std(ddof=1)),
        f"VaR {int(conf*100)}% - Cornish-Fisher (qtr)": -(p.mean() + z_cf * p.std(ddof=1)),
        f"CVaR / Expected shortfall {int(conf*100)}% (qtr)": cvar_hist,
        "Skewness": s, "Excess kurtosis": k,
        "Up-capture ratio": (annualise(chain_link(p[up]), up.sum()) / annualise(chain_link(b[up]), up.sum())) if up.sum() > 2 else np.nan,
        "Down-capture ratio": (annualise(chain_link(p[dn]), dn.sum()) / annualise(chain_link(b[dn]), dn.sum())) if dn.sum() > 2 else np.nan,
        "Hit ratio (qtrs beating benchmark)": float((active > 0).mean()),
        "Observations (quarters)": n,
    }


def rolling_stats(rp: pd.Series, rb: pd.Series, window: int = 12) -> pd.DataFrame:
    df = pd.concat([rp.rename("p"), rb.rename("b")], axis=1).dropna()
    out = pd.DataFrame(index=df.index)
    out["vol"] = df.p.rolling(window).std() * np.sqrt(PPY)
    out["bm_vol"] = df.b.rolling(window).std() * np.sqrt(PPY)
    out["corr"] = df.p.rolling(window).corr(df.b)
    cov = df.p.rolling(window).cov(df.b)
    out["beta"] = cov / df.b.rolling(window).var()
    out["ret"] = (1 + df.p).rolling(window).apply(np.prod, raw=True) ** (PPY / window) - 1
    out["bm_ret"] = (1 + df.b).rolling(window).apply(np.prod, raw=True) ** (PPY / window) - 1
    out["excess"] = out.ret - out.bm_ret
    return out


def benchmark_quarterly(bm: pd.DataFrame) -> pd.DataFrame:
    """Quarter-end benchmark returns (wide: one column per index)."""
    w = bm.pivot(index="date", columns="benchmark", values="level").sort_index()
    q = w.groupby(w.index.to_period("Q")).last()
    q.index = q.index.to_timestamp(how="end").normalize()
    return q.pct_change()


def composite_benchmark(qb: pd.DataFrame, weights: dict) -> pd.Series:
    w = pd.Series(weights, dtype=float)
    w = w / w.sum()
    return (qb[w.index] * w).sum(axis=1, min_count=1)
