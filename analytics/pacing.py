"""Takahashi-Alexander (Yale) commitment-pacing model for forward cash-flow projection.

    Contributions  C_t   = RC_age * U_t                       (U = unfunded commitment)
    Distributions  D_t   = RD_t * NAV_t * (1 + G)
                   RD_t  = max(Y, (age / L) ** B)              (Y yield, L life, B bow)
    NAV roll       NAV_{t+1} = NAV_t * (1 + G) + C_t - D_t
    Unfunded       U_{t+1}   = U_t - C_t
All rates are annual in the inputs and converted to quarterly inside the engine.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULTS = {  # by asset class: growth G, yield Y, bow B, life L, contribution rates by fund age (yrs)
    "Private Equity": dict(G=0.11, Y=0.00, B=2.5, L=12, RC=[0.25, 0.33, 0.50, 0.60, 0.70]),
    "Private Debt":   dict(G=0.07, Y=0.08, B=1.6, L=8,  RC=[0.35, 0.45, 0.55, 0.65]),
    "Real Assets":    dict(G=0.08, Y=0.05, B=2.2, L=11, RC=[0.30, 0.40, 0.50, 0.55]),
}


def _q(rate_annual: float) -> float:
    return 1 - (1 - min(max(rate_annual, 0.0), 0.999)) ** 0.25


def project(book: pd.DataFrame, quarters: int = 32, growth_shift: float = 0.0, rc_mult: float = 1.0,
            bow_shift: float = 0.0, nav_shock: float = 0.0, new_commit_annual: float = 0.0,
            new_mix: dict | None = None, start: str = "2026-06-30") -> pd.DataFrame:
    """book: one row per active investment with nav, unfunded, age_years, asset_class."""
    rows = []
    items = [dict(nav=r.nav * (1 + nav_shock), unf=r.unfunded, age=r.age_years, ac=r.asset_class, new=False)
             for r in book.itertuples()]
    mix = new_mix or {"Private Equity": 0.55, "Private Debt": 0.25, "Real Assets": 0.20}
    q0 = pd.Timestamp(start)
    for t in range(1, quarters + 1):
        qe = (q0 + pd.offsets.QuarterEnd(t)).normalize()
        if new_commit_annual > 0:
            for ac, w in mix.items():
                items.append(dict(nav=0.0, unf=new_commit_annual / 4 * w, age=0.0, ac=ac, new=True))
        C = D = N = U = 0.0
        Cn = Dn = 0.0
        for it in items:
            p = DEFAULTS[it["ac"]]
            g = (1 + p["G"] + growth_shift) ** 0.25 - 1
            rc = p["RC"][min(int(it["age"]), len(p["RC"]) - 1)] * rc_mult if it["age"] < len(p["RC"]) + 1 else 0.1
            c = _q(rc) * it["unf"]
            rd = max(p["Y"], (it["age"] / p["L"]) ** max(p["B"] + bow_shift, 0.3))
            grown = it["nav"] * (1 + g)
            d = _q(min(rd, 1.0)) * grown if it["age"] < p["L"] + 3 else grown
            it["nav"] = max(grown + c - d, 0.0)
            it["unf"] -= c
            it["age"] += 0.25
            C += c; D += d; N += it["nav"]; U += it["unf"]
            if it["new"]:
                Cn += c; Dn += d
        rows.append(dict(quarter_end=qe, calls=C, distributions=D, net_cf=D - C, nav=N, unfunded=U,
                         calls_new=Cn, dists_new=Dn))
    out = pd.DataFrame(rows)
    out["cum_net_cf"] = out.net_cf.cumsum()
    return out
