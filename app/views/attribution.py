import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analytics import attribution as at, returns_risk as rr
from app.core import ui

D, R = st.session_state["D"], st.session_state["R"]
inv, nav, cf, qb = R["inv"], R["nav"], R["cf"], R["qb"]
pol = D["policy"]

ui.title("Attribution",
         "Brinson-Fachler decomposition of active return against the policy benchmark, by strategy, "
         "linked across quarters with Carino smoothing so the effects add up exactly.")

qs = sorted(nav.quarter_end.unique())
c1, c2 = st.columns([2, 1])
rng_ = c1.select_slider("Period", options=qs, value=(qs[max(len(qs) - 21, 0)], qs[-1]),
                        format_func=lambda d: f"{pd.Timestamp(d).year} Q{pd.Timestamp(d).quarter}", key="at_rng")
with c2.popover("Policy weights", width="stretch"):
    st.caption("Edit the strategic policy mix. Weights are renormalised to the strategies in scope.")
    pe = st.data_editor(pol[["strategy", "policy_weight", "benchmark"]], hide_index=True, key="at_pol",
                        disabled=["strategy", "benchmark"],
                        column_config={"policy_weight": st.column_config.NumberColumn("Weight", min_value=0.0, max_value=1.0, step=0.01, format="%.2f")})

n2 = nav.merge(inv[["strategy"]], left_on="investment_id", right_index=True)
c2_ = cf.merge(inv[["strategy"]], left_on="investment_id", right_index=True)
seg = rr.modified_dietz(c2_, n2, by="strategy").rename(columns={"strategy": "segment"})
seg = seg[(seg.quarter_end > rng_[0]) & (seg.quarter_end <= rng_[1]) & (seg.bmv > 0)]
policy = dict(zip(pe.strategy, pe.policy_weight))
seg_bm = pd.DataFrame({s: qb[b] for s, b in zip(pe.strategy, pe.benchmark)})
summ, per = at.brinson_fachler(seg, policy, seg_bm)
if summ.empty:
    st.info("No overlapping quarters for this period and scope.")
    st.stop()
A = summ.attrs
ui.strip([
    dict(label="Portfolio return", value=ui.pct(A["R_p"]), hero=True, delta="cumulative, time-weighted"),
    dict(label="Policy benchmark", value=ui.pct(A["R_b"]), delta="policy-weighted indices"),
    dict(label="Active return", value=ui.pct(A["active"], 1, True), good=A["active"] > 0, delta="sum of effects"),
    dict(label="Allocation", value=ui.pct(summ.allocation.sum(), 2, True), good=summ.allocation.sum() > 0, delta="over/underweights"),
    dict(label="Selection", value=ui.pct(summ.selection.sum(), 2, True), good=summ.selection.sum() > 0, delta="manager picking"),
    dict(label="Interaction", value=ui.pct(summ.interaction.sum(), 2, True), good=summ.interaction.sum() > 0, delta="joint effect"),
])

c1, c2 = st.columns([1, 1.4])
with c1:
    ui.section("From benchmark to portfolio", "Linked effects stack from the policy return to the portfolio return.")
    fig = go.Figure(go.Waterfall(
        x=["Policy benchmark", "Allocation", "Selection", "Interaction", "Portfolio"],
        measure=["absolute", "relative", "relative", "relative", "total"],
        y=[A["R_b"], summ.allocation.sum(), summ.selection.sum(), summ.interaction.sum(), A["R_p"]],
        text=[ui.pct(v, 1) for v in [A["R_b"], summ.allocation.sum(), summ.selection.sum(), summ.interaction.sum(), A["R_p"]]],
        textposition="outside", increasing=dict(marker=dict(color=ui.MINT)), decreasing=dict(marker=dict(color=ui.CORAL)),
        totals=dict(marker=dict(color=ui.BRASS)), connector=dict(line=dict(color=ui.LINE))))
    fig.update_yaxes(tickformat=".0%"); fig.update_layout(hovermode="closest", showlegend=False)
    ui.plot(fig, 420)
with c2:
    ui.section("Effects by strategy", "Where the active return came from.")
    s = summ.reset_index()
    fig = go.Figure()
    for e, col in [("allocation", ui.SERIES[1]), ("selection", ui.BRASS), ("interaction", ui.SERIES[2])]:
        fig.add_trace(go.Bar(y=s.segment, x=s[e], name=e.capitalize(), orientation="h", marker_color=col))
    fig.update_layout(barmode="relative", hovermode="y unified"); fig.update_xaxes(tickformat=".1%")
    ui.plot(fig, 420)

ui.section("Segment detail")
st.dataframe(summ.reset_index(), hide_index=True, width="stretch", column_config={
    "segment": "Strategy", "avg_w_p": st.column_config.NumberColumn("Avg portfolio weight", format="percent"),
    "avg_w_b": st.column_config.NumberColumn("Avg policy weight", format="percent"),
    **{c: st.column_config.NumberColumn(c.capitalize(), format="%.2f%%") for c in []},
    "allocation": st.column_config.NumberColumn("Allocation", format="percent"),
    "selection": st.column_config.NumberColumn("Selection", format="percent"),
    "interaction": st.column_config.NumberColumn("Interaction", format="percent"),
    "total": st.column_config.NumberColumn("Total", format="percent")})

ui.section("Quarterly active return", "Portfolio minus policy benchmark each quarter.")
fig = go.Figure(go.Bar(x=per.index, y=per.active, marker_color=np.where(per.active >= 0, ui.MINT, ui.CORAL)))
fig.update_yaxes(tickformat=".1%"); fig.update_layout(showlegend=False)
ui.plot(fig, 300)
