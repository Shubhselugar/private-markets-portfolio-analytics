"""Private-markets performance mathematics.

Conventions: cash flows from the investor's (LP's) perspective - contributions negative,
distributions positive; a terminal NAV is treated as a positive (hypothetical) inflow.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import brentq

DAYS = 365.25


# ------------------------------------------------------------------------------ IRR
def _yearfrac(dates: np.ndarray) -> np.ndarray:
    d = dates.astype("datetime64[D]").astype("int64")
    return (d - d.min()) / DAYS


def xnpv(rate: float, t: np.ndarray, cf: np.ndarray) -> float:
    return float(np.sum(cf / (1.0 + rate) ** t))


def xirr(dates, amounts) -> float:
    """Money-weighted return (XIRR): solves  sum CF_i / (1+r)^((d_i-d_0)/365.25) = 0."""
    cf = np.asarray(amounts, dtype=float)
    if cf.size < 2 or not (np.any(cf > 0) and np.any(cf < 0)):
        return np.nan
    t = _yearfrac(np.asarray(dates, dtype="datetime64[ns]"))
    f = lambda r: xnpv(r, t, cf)
    grid = np.array([-0.95, -0.8, -0.6, -0.4, -0.25, -0.1, 0.0, 0.05, 0.1, 0.2, 0.35, 0.6, 1.0, 2.0, 5.0, 10.0])
    with np.errstate(all="ignore"):
        vals = np.array([f(r) for r in grid])
    ok = np.isfinite(vals)
    g, v = grid[ok], vals[ok]
    exact = np.where(np.abs(v) < 1e-9 * np.abs(cf).sum())[0]
    if exact.size:
        return float(g[exact[0]])
    # choose the sign change closest to 0% (economically meaningful root when several exist)
    idx = [i for i in range(len(g) - 1) if v[i] * v[i + 1] < 0]
    if not idx:
        return np.nan
    i = min(idx, key=lambda k: abs(g[k]))
    try:
        return brentq(f, g[i], g[i + 1], xtol=1e-10, maxiter=500)
    except (ValueError, OverflowError, ZeroDivisionError):
        return np.nan


def mirr(dates, amounts, finance_rate: float, reinvest_rate: float) -> float:
    """Modified IRR: contributions discounted at the finance rate, distributions (and
    terminal NAV) compounded at the reinvestment rate.  MIRR = (FV+/PV-)^(1/n) - 1."""
    cf = np.asarray(amounts, dtype=float)
    t = _yearfrac(np.asarray(dates, dtype="datetime64[ns]"))
    n = t.max()
    if n <= 0:
        return np.nan
    pv_neg = -np.sum(np.where(cf < 0, cf / (1 + finance_rate) ** t, 0))
    fv_pos = np.sum(np.where(cf > 0, cf * (1 + reinvest_rate) ** (n - t), 0))
    if pv_neg <= 0:
        return np.nan
    return (fv_pos / pv_neg) ** (1 / n) - 1


# ------------------------------------------------------------------- multiples & PMEs
def multiples(paid_in: float, distributed: float, nav: float) -> dict:
    pi = paid_in if paid_in > 0 else np.nan
    return dict(TVPI=(distributed + nav) / pi, DPI=distributed / pi, RVPI=nav / pi)


def _fv_factor(dates, idx_dates, idx_levels, asof):
    """I_T / I_t for each cash-flow date using the index level at month-end <= date."""
    idd = np.asarray(idx_dates, dtype="datetime64[ns]")
    lvl = np.asarray(idx_levels, dtype=float)
    o = np.argsort(idd); idd, lvl = idd[o], lvl[o]
    pos = np.searchsorted(idd, np.asarray(dates, dtype="datetime64[ns]"), side="right") - 1
    lv = lvl[np.clip(pos, 0, None)]
    i_T = lvl[max(np.searchsorted(idd, np.datetime64(pd.Timestamp(asof), "ns"), side="right") - 1, 0)]
    return i_T / lv


def ks_pme(dates, amounts, nav_T, asof, idx_dates, idx_levels) -> float:
    """Kaplan-Schoar PME = sum(D_t * I_T/I_t) + NAV_T  /  sum(C_t * I_T/I_t).  >1 => beat the index."""
    cf = np.asarray(amounts, float)
    g = _fv_factor(dates, idx_dates, idx_levels, asof)
    fv_d = np.sum(np.where(cf > 0, cf, 0) * g)
    fv_c = -np.sum(np.where(cf < 0, cf, 0) * g)
    return (fv_d + nav_T) / fv_c if fv_c > 0 else np.nan


def direct_alpha(dates, amounts, nav_T, asof, idx_dates, idx_levels) -> float:
    """Gredil-Griffiths-Stucke Direct Alpha: IRR of index-compounded cash flows (+NAV_T).
    Returned as an annual discrete rate; continuous form = ln(1+alpha)."""
    cf = np.asarray(amounts, float)
    g = _fv_factor(dates, idx_dates, idx_levels, asof)
    d = list(pd.DatetimeIndex(dates)) + [pd.Timestamp(asof)]
    return xirr(d, list(cf * g) + [nav_T])


def ln_pme(dates, amounts, nav_T, asof, idx_dates, idx_levels) -> dict:
    """Long-Nickels PME: replicate the fund's cash flows in the index; the IRR of
    (actual flows + replicated terminal value) is the index-equivalent IRR."""
    cf = np.asarray(amounts, float)
    g = _fv_factor(dates, idx_dates, idx_levels, asof)
    pme_nav = -np.sum(cf * g)               # contributions buy index, distributions sell it
    d = list(pd.DatetimeIndex(dates)) + [pd.Timestamp(asof)]
    return dict(ln_irr=xirr(d, list(cf) + [pme_nav]), pme_nav=pme_nav)


def pme_plus(dates, amounts, nav_T, asof, idx_dates, idx_levels) -> float:
    """Capital Dynamics PME+: scale distributions by lambda so the index portfolio ends at NAV_T."""
    cf = np.asarray(amounts, float)
    g = _fv_factor(dates, idx_dates, idx_levels, asof)
    fv_c = -np.sum(np.where(cf < 0, cf, 0) * g)
    fv_d = np.sum(np.where(cf > 0, cf, 0) * g)
    if fv_d <= 0:
        return np.nan
    lam = (fv_c - nav_T) / fv_d
    adj = np.where(cf > 0, cf * lam, cf)
    d = list(pd.DatetimeIndex(dates)) + [pd.Timestamp(asof)]
    return xirr(d, list(adj) + [nav_T])


def horizon_irr(cf: pd.DataFrame, nav: pd.DataFrame, start, end) -> float:
    """Horizon (point-to-point) IRR: NAV at start treated as a contribution, NAV at end as a distribution."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    nav0 = nav.loc[nav.quarter_end.eq(start), "nav_usd"].sum()
    nav1 = nav.loc[nav.quarter_end.eq(end), "nav_usd"].sum()
    w = cf[(cf.value_date > start) & (cf.value_date <= end)]
    d = [start] + list(w.value_date) + [end]
    a = [-nav0] + list(w.amount_usd) + [nav1]
    return xirr(d, a)


# --------------------------------------------------------------- investment table
def investment_table(cf: pd.DataFrame, nav_T: pd.Series, dim: pd.DataFrame, asof, bm: pd.DataFrame,
                     unfunded: pd.Series) -> pd.DataFrame:
    """One row per investment with the full metric set (USD)."""
    rows = []
    bm_by = {b: (g.date.to_numpy(), g.level.to_numpy()) for b, g in bm.groupby("benchmark")}
    asof = pd.Timestamp(asof)
    for inv, g in cf.groupby("investment_id", sort=False):
        d = dim.loc[inv]
        nav = float(nav_T.get(inv, 0.0))
        dates, amt = g.value_date.to_numpy(), g.amount_usd.to_numpy()
        pi = -amt[amt < 0].sum(); di = amt[amt > 0].sum()
        irr = xirr(list(dates) + [asof], list(amt) + [nav]) if nav > 0 else xirr(dates, amt)
        bd, bl = bm_by[d.benchmark]
        ln = ln_pme(dates, amt, nav, asof, bd, bl)
        rows.append(dict(
            investment_id=inv, paid_in=pi, distributed=di, nav=nav, unfunded=float(unfunded.get(inv, 0.0)),
            irr=irr, **multiples(pi, di, nav),
            ks_pme=ks_pme(dates, amt, nav, asof, bd, bl),
            direct_alpha=direct_alpha(dates, amt, nav, asof, bd, bl),
            ln_irr=ln["ln_irr"], first_cf=g.value_date.min(), n_cf=len(g)))
    t = pd.DataFrame(rows).set_index("investment_id")
    t = t.join(dim[["investment_name", "gp", "entity_code", "strategy", "asset_class", "region", "fund_type",
                    "vintage", "commitment_usd", "custody", "status", "benchmark", "domicile"]])
    t["irr_spread_ln"] = t.irr - t.ln_irr
    t["total_value"] = t.distributed + t.nav
    t["value_gain"] = t.total_value - t.paid_in
    t["pic"] = t.paid_in / t.commitment_usd
    # peer quartiles within vintage x asset class (1 = top quartile)
    t["peer_group"] = t.vintage.astype(str) + " · " + t.asset_class
    def quart(s):
        if s.notna().sum() < 4:
            return pd.Series(np.nan, index=s.index)
        return pd.qcut(s.rank(method="first", ascending=False), 4, labels=[1, 2, 3, 4]).astype(float)
    t["irr_quartile"] = t.groupby("peer_group").irr.transform(quart)
    t["tvpi_quartile"] = t.groupby("peer_group").TVPI.transform(quart)
    return t


def pooled(cf: pd.DataFrame, nav_total: float, asof, bm_dates=None, bm_levels=None) -> dict:
    """Portfolio-level (pooled) metrics: all cash flows aggregated as if one fund."""
    asof = pd.Timestamp(asof)
    a = cf.groupby("value_date").amount_usd.sum()
    pi = -cf.amount_usd[cf.amount_usd < 0].sum(); di = cf.amount_usd[cf.amount_usd > 0].sum()
    d = list(a.index) + [asof]; v = list(a.values) + [nav_total]
    out = dict(paid_in=pi, distributed=di, nav=nav_total, irr=xirr(d, v), **multiples(pi, di, nav_total))
    if bm_dates is not None:
        out["ks_pme"] = ks_pme(a.index, a.values, nav_total, asof, bm_dates, bm_levels)
        out["direct_alpha"] = direct_alpha(a.index, a.values, nav_total, asof, bm_dates, bm_levels)
        out["ln_irr"] = ln_pme(a.index, a.values, nav_total, asof, bm_dates, bm_levels)["ln_irr"]
        out["pme_plus"] = pme_plus(a.index, a.values, nav_total, asof, bm_dates, bm_levels)
    out["mirr"] = mirr(d, v, 0.06, 0.08)
    return out


def jcurve(cf: pd.DataFrame, dim: pd.DataFrame, by: str = "vintage") -> pd.DataFrame:
    """Cumulative net cash flow / commitment by years since first cash flow."""
    x = cf.merge(dim[["commitment_usd", by]], left_on="investment_id", right_index=True)
    first = x.groupby("investment_id").value_date.transform("min")
    x["age_q"] = ((x.value_date - first).dt.days // 91.3125).astype(int)
    g = x.groupby([by, "age_q"]).amount_usd.sum().groupby(level=0).cumsum().rename("cum_net").reset_index()
    cm = x.drop_duplicates("investment_id").groupby(by).commitment_usd.sum()
    g["cum_net_pct"] = g.cum_net / g[by].map(cm)
    g["age_years"] = g.age_q / 4
    return g


def rolling_since_inception_irr(cf: pd.DataFrame, nav_panel: pd.DataFrame, quarters) -> pd.DataFrame:
    out = []
    agg = cf.groupby("value_date").amount_usd.sum()
    navq = nav_panel.groupby("quarter_end").nav_usd.sum()
    for q in quarters:
        a = agg[agg.index <= q]
        if len(a) < 2:
            continue
        n = float(navq.get(q, 0.0))
        pi = -a[a < 0].sum(); di = a[a > 0].sum()
        out.append(dict(quarter_end=q, si_irr=xirr(list(a.index) + [q], list(a.values) + [n]),
                        tvpi=(di + n) / pi if pi else np.nan, dpi=di / pi if pi else np.nan, nav=n,
                        paid_in=pi, distributed=di))
    return pd.DataFrame(out)
