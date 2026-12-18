import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from analytics import pacing as pc
from app.core import ui

D, R = st.session_state["D"], st.session_state["R"]
inv, cf, asof, p = R["inv"], R["cf"], R["asof"], R["pool"]

ui.title("Pacing & liquidity",
         "Forward projection of capital calls, distributions and NAV using the Takahashi-Alexander (Yale) model, "
         "with a stress lever for the denominator effect.")

act = inv[(inv.nav > 0) | (inv.unfunded > 0)].copy()
first = cf.groupby("investment_id").value_date.min()
act["age_years"] = pd.Series((asof - pd.DatetimeIndex(act.index.map(first))).days / 365.25, index=act.index).clip(lower=0)
act = act[act.age_years < 20]

with st.container(border=True):
    c1, c2, c3, c4 = st.columns(4)
    horizon = c1.slider("Horizon (quarters)", 8, 60, 32, 4)
    g_shift = c2.slider("Growth vs base case", -0.10, 0.10, 0.0, 0.01, format="%+.2f")
    rc_mult = c3.slider("Call speed multiplier", 0.5, 1.5, 1.0, 0.05)
    bow = c4.slider("Distribution bow shift", -1.0, 1.0, 0.0, 0.1, help="Higher bow delays distributions")
    c1, c2, c3, c4 = st.columns(4)
    shock = c1.slider("Day-one NAV shock", -0.40, 0.10, 0.0, 0.05, format="%+.2f")
    new_c = c2.number_input("New commitments per year ($m)", 0, 10000, int(round(p["commitment"] / 30 / 1e6, -1)), 50) * 1e6
    plan = c3.number_input("Total plan assets ($bn)", 1.0, 500.0, float(round(p["nav"] / 0.15 / 1e9, 1)), 1.0) * 1e9
    target = c4.slider("Target private-markets allocation", 0.05, 0.40, 0.15, 0.01, format="%.2f")
    plan_g = st.slider("Plan asset growth outside private markets (annual)", -0.05, 0.12, 0.05, 0.01, format="%.2f")

proj = pc.project(act[["nav", "unfunded", "age_years", "asset_class"]], horizon, g_shift, rc_mult, bow, shock, new_c, start=str(asof.date()))
proj["plan_assets"] = (plan - p["nav"]) * (1 + plan_g) ** (np.arange(1, len(proj) + 1) / 4) + proj.nav
proj["alloc"] = proj.nav / proj.plan_assets
peak_need = -proj.cum_net_cf.min() if proj.cum_net_cf.min() < 0 else 0.0
be = proj[proj.cum_net_cf >= 0].quarter_end.min() if (proj.cum_net_cf >= 0).any() else None
ui.strip([
    dict(label="Projected calls", value=ui.money(proj.calls.sum()), delta=f"over {horizon} quarters"),
    dict(label="Projected distributions", value=ui.money(proj.distributions.sum())),
    dict(label="Net cash flow", value=ui.money(proj.net_cf.sum()), good=proj.net_cf.sum() >= 0, hero=True),
    dict(label="Peak cumulative cash need", value=ui.money(peak_need), good=peak_need == 0, delta="liquidity buffer required" if peak_need > 0 else "self-funding over horizon"),
    dict(label="Ending NAV", value=ui.money(proj.nav.iloc[-1]), delta=f"from {ui.money(p['nav'] * (1 + shock))}"),
    dict(label="Ending allocation", value=ui.pct(proj.alloc.iloc[-1]), delta=f"target {ui.pct(target)}",
         good=abs(proj.alloc.iloc[-1] - target) < 0.03),
])

c1, c2 = st.columns([1.5, 1])
with c1:
    ui.section("Cash-flow forecast", "Calls below the line, distributions above; the line is cumulative net cash flow.")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Bar(x=proj.quarter_end, y=-proj.calls, name="Capital calls", marker_color=ui.CORAL), secondary_y=False)
    fig.add_trace(go.Bar(x=proj.quarter_end, y=proj.distributions, name="Distributions", marker_color=ui.MINT), secondary_y=False)
    fig.add_trace(go.Scatter(x=proj.quarter_end, y=proj.cum_net_cf, name="Cumulative net", line=dict(color=ui.BRASS, width=2.6)),
                  secondary_y=True)
    fig.update_layout(barmode="relative", margin=dict(r=70))
    fig.update_yaxes(tickformat="$,.2s", secondary_y=False); fig.update_yaxes(tickformat="$,.2s", secondary_y=True, showgrid=False)
    ui.plot(fig, 420)
with c2:
    ui.section("Allocation drift", "Private-markets NAV as a share of total plan assets, against target.")
    fig = go.Figure()
    fig.add_hrect(y0=target - 0.02, y1=target + 0.02, fillcolor="rgba(201,162,39,0.10)", line_width=0)
    fig.add_hline(y=target, line=dict(color=ui.BRASS, dash="dash", width=1))
    fig.add_trace(go.Scatter(x=proj.quarter_end, y=proj.alloc, line=dict(color=ui.SERIES[1], width=2.6), name="Allocation"))
    fig.update_yaxes(tickformat=".1%")
    ui.plot(fig, 420)

ui.section("NAV and unfunded commitments")
fig = go.Figure()
fig.add_trace(go.Scatter(x=proj.quarter_end, y=proj.nav, name="NAV", stackgroup="a", line=dict(color=ui.BRASS, width=0.5)))
fig.add_trace(go.Scatter(x=proj.quarter_end, y=proj.unfunded, name="Unfunded", stackgroup="a", line=dict(color=ui.SERIES[2], width=0.5)))
fig.update_yaxes(tickformat="$,.2s")
ui.plot(fig, 320)
st.markdown('<span class="note">Model parameters by asset class (growth, yield, bow, fund life, call rates) are listed on the '
            'Methodology page. New commitments are split 55% private equity, 25% private debt, 20% real assets.</span>',
            unsafe_allow_html=True)
