"""Brinson-Fachler performance attribution with Carino multi-period linking."""
from __future__ import annotations

import numpy as np
import pandas as pd


def brinson_fachler(seg: pd.DataFrame, policy: dict, seg_bm: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    seg     : rows (quarter_end, segment, bmv, ret)  - portfolio segment beginning value & return
    policy  : {segment: policy weight}
    seg_bm  : wide frame index=quarter_end, columns=segment -> benchmark return of that segment

    Per period t and segment i (w = weight, R = return, p = portfolio, b = benchmark):
        Allocation  A_i = (w_p,i - w_b,i) * (R_b,i - R_b)
        Selection   S_i =  w_b,i * (R_p,i - R_b,i)
        Interaction I_i = (w_p,i - w_b,i) * (R_p,i - R_b,i)
    Sum_i (A+S+I) = R_p - R_b exactly (R_p = sum w_p,i R_p,i ; R_b = sum w_b,i R_b,i).

    Multi-period: Carino (1999) log-linking.
        k_t = [ln(1+R_p,t) - ln(1+R_b,t)] / (R_p,t - R_b,t),  K = [ln(1+R_p) - ln(1+R_b)] / (R_p - R_b)
        linked effect = sum_t effect_t * k_t / K
    """
    s = seg.dropna(subset=["ret"]).copy()
    s = s[s.segment.isin(policy)]
    tot = s.groupby("quarter_end").bmv.transform("sum")
    s = s[tot > 0]
    s["w_p"] = s.bmv / s.groupby("quarter_end").bmv.transform("sum")
    pol = pd.Series(policy, dtype=float)
    s["w_b"] = s.segment.map(pol)
    s["w_b"] = s.w_b / s.groupby("quarter_end").w_b.transform("sum")
    long_bm = seg_bm.stack().rename("r_b").reset_index().rename(columns={"level_0": "quarter_end", "level_1": "segment"})
    long_bm.columns = ["quarter_end", "segment", "r_b"]
    s = s.merge(long_bm, on=["quarter_end", "segment"], how="left").dropna(subset=["r_b"])
    s = s.rename(columns={"ret": "r_p"})
    Rb = (s.w_b * s.r_b).groupby(s.quarter_end).sum().rename("R_b")
    Rp = (s.w_p * s.r_p).groupby(s.quarter_end).sum().rename("R_p")
    s = s.merge(Rb, on="quarter_end").merge(Rp, on="quarter_end")
    s["allocation"] = (s.w_p - s.w_b) * (s.r_b - s.R_b)
    s["selection"] = s.w_b * (s.r_p - s.r_b)
    s["interaction"] = (s.w_p - s.w_b) * (s.r_p - s.r_b)

    per = pd.concat([Rp, Rb], axis=1)
    def kfac(rp, rb):
        return np.where(np.abs(rp - rb) > 1e-12, (np.log1p(rp) - np.log1p(rb)) / (rp - rb), 1 / (1 + rp))
    per["k_t"] = kfac(per.R_p.values, per.R_b.values)
    Rp_tot = np.prod(1 + per.R_p) - 1; Rb_tot = np.prod(1 + per.R_b) - 1
    K = float(kfac(np.array([Rp_tot]), np.array([Rb_tot]))[0])
    s = s.merge(per[["k_t"]], left_on="quarter_end", right_index=True)
    for e in ["allocation", "selection", "interaction"]:
        s[e + "_linked"] = s[e] * s.k_t / K
    summ = s.groupby("segment").agg(avg_w_p=("w_p", "mean"), avg_w_b=("w_b", "mean"),
                                    allocation=("allocation_linked", "sum"), selection=("selection_linked", "sum"),
                                    interaction=("interaction_linked", "sum"))
    summ["total"] = summ[["allocation", "selection", "interaction"]].sum(axis=1)
    summ.attrs.update(R_p=Rp_tot, R_b=Rb_tot, active=Rp_tot - Rb_tot)
    per["active"] = per.R_p - per.R_b
    return summ.sort_values("total", ascending=False), per
