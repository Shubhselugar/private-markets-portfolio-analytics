"""Data access + cached computation layer for the dashboard."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from analytics import pe_metrics as pm, returns_risk as rr  # noqa: E402

TABLES = ROOT / "warehouse" / "tables"


@st.cache_data(show_spinner=False)
def table(name: str) -> pd.DataFrame:
    """Warehouse tables exported as compressed CSV (no native DB driver needed on locked-down PCs)."""
    df = pd.read_csv(TABLES / f"{name}.csv.gz", low_memory=False)
    for c in df.columns:
        if any(k in c for k in ("date", "quarter_end", "period_", "month_end", "first_q", "last_q", "first_cf")):
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


@st.cache_data(show_spinner="Loading warehouse…")
def load() -> dict:
    dim = table("dim_investment").copy()
    cf = table("fact_cashflow").copy()
    nav = table("fact_nav")[["investment_id", "quarter_end", "nav_local", "nav_usd", "nav_source", "usd_per_ccy"]].copy()
    fx = table("fact_fx").copy()
    bm = table("fact_benchmark").copy()
    pol = table("ref_policy").copy()
    meta = table("etl_meta").iloc[0].to_dict()
    for c in ("value_date", "quarter_end"):
        cf[c] = pd.to_datetime(cf[c])
    nav["quarter_end"] = pd.to_datetime(nav.quarter_end)
    bm["date"] = pd.to_datetime(bm.date)
    fx["month_end"] = pd.to_datetime(fx.month_end)
    asof = pd.Timestamp(meta["asof"])
    # commitment & unfunded in USD at the as-of FX rate
    fx_T = fx[fx.month_end == fx.month_end.max()].set_index("currency").usd_per_ccy
    dim["fx_T"] = dim.currency.map(fx_T)
    dim["commitment_usd"] = dim.commitment * dim.fx_T
    dim = dim.set_index("investment_id")
    quarters = sorted(nav.quarter_end.unique())
    return dict(dim=dim, cf=cf, nav=nav, fx=fx, bm=bm, policy=pol, meta=meta, asof=asof, quarters=quarters)


def unfunded_local(cf: pd.DataFrame, dim: pd.DataFrame) -> pd.Series:
    """Unfunded = commitment - contributions (calls + fees within commitment) + recallable distributions."""
    contrib = -cf[cf.flow.eq("Contribution")].groupby("investment_id").amount_local.sum()
    recall = cf[cf.txn_type.eq("Recallable Distribution")].groupby("investment_id").amount_local.sum()
    u = dim.commitment.sub(contrib, fill_value=0).add(recall, fill_value=0)
    return u.clip(lower=0).reindex(dim.index).fillna(dim.commitment)


def apply_filters(D: dict, f: dict) -> dict:
    dim = D["dim"]
    m = pd.Series(True, index=dim.index)
    for col, key in [("entity_name", "entities"), ("domicile", "domicile"), ("asset_class", "asset_class"),
                     ("strategy", "strategy"), ("fund_type", "fund_type"), ("region", "region"), ("status", "status")]:
        if f.get(key):
            m &= dim[col].isin(f[key])
    if f.get("custody") and len(f["custody"]) == 1:
        m &= dim.custody == (f["custody"][0] == "Custody")
    v0, v1 = f.get("vintage", (dim.vintage.min(), dim.vintage.max()))
    m &= dim.vintage.between(v0, v1)
    ids = tuple(sorted(dim.index[m]))
    return dict(ids=ids, asof=pd.Timestamp(f.get("asof", D["asof"])))


@st.cache_data(show_spinner="Crunching IRRs, PMEs and risk stats…", max_entries=64)
def compute(ids: tuple, asof: pd.Timestamp, bench_override: str | None = None) -> dict:
    D = load()
    dim = D["dim"].loc[list(ids)].copy()
    cf = D["cf"][D["cf"].investment_id.isin(ids) & (D["cf"].value_date <= asof)].copy()
    nav = D["nav"][D["nav"].investment_id.isin(ids) & (D["nav"].quarter_end <= asof)].copy()
    if cf.empty:
        return dict(empty=True)
    nav_T = nav[nav.quarter_end.eq(asof)].set_index("investment_id").nav_usd
    unf = unfunded_local(cf, dim) * dim.fx_T
    # status as of the selected date
    dim["status"] = np.where(dim.index.isin(nav_T[nav_T > 0].index), "Active", "Liquidated")
    bm = D["bm"]
    if bench_override:
        dim["benchmark"] = bench_override
    inv = pm.investment_table(cf, nav_T, dim, asof, bm, unf)
    # portfolio benchmark = commitment-weighted blend of the investments' benchmarks
    bw = inv.groupby("benchmark").paid_in.sum()
    main_bm = bw.idxmax()
    b = bm[bm.benchmark == main_bm]
    pool = pm.pooled(cf, float(nav_T.sum()), asof, b.date.to_numpy(), b.level.to_numpy())
    pool["commitment"] = dim.commitment_usd.sum()
    pool["unfunded"] = float(unf.sum())
    pool["n_inv"] = len(dim); pool["n_active"] = int((dim.status == "Active").sum())
    pool["n_gp"] = dim.gp.nunique(); pool["benchmark"] = main_bm
    # quarterly series
    md = rr.modified_dietz(cf, nav)
    qb = rr.benchmark_quarterly(bm)
    comp_w = (inv.groupby("benchmark").nav.sum() + inv.groupby("benchmark").paid_in.sum() * 1e-9)
    comp = rr.composite_benchmark(qb, comp_w.to_dict())
    si = pm.rolling_since_inception_irr(cf, nav, [q for q in D["quarters"] if q <= asof][-80:])
    return dict(empty=False, dim=dim, cf=cf, nav=nav, nav_T=nav_T, inv=inv, pool=pool, md=md, qb=qb,
                comp=comp, si=si, asof=asof)
