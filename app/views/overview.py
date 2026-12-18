import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

from app.core import ui

D, R = st.session_state["D"], st.session_state["R"]
p, inv, nav, cf, dim = R["pool"], R["inv"], R["nav"], R["cf"], R["dim"]
asof = R["asof"]

ui.title("Command center",
         f"{p['n_inv']} investments with {p['n_gp']} managers, {p['n_active']} still active. "
         f"Figures in USD as of {asof:%d %B %Y}; benchmark {p['benchmark']}.")

md = R["md"].dropna(subset=["ret"]).set_index("quarter_end")
q_ret = md.ret.iloc[-1] if len(md) else np.nan
ui.strip([
    dict(label="Net asset value", value=ui.money(p["nav"]), delta=f"{ui.pct(q_ret, 1, True)} last quarter",
         good=bool(q_ret >= 0), hero=True),
    dict(label="Commitments", value=ui.money(p["commitment"]), delta=f"Unfunded {ui.money(p['unfunded'])}"),
    dict(label="Paid-in capital", value=ui.money(p["paid_in"]), delta=f"PIC {ui.mult(p['paid_in']/p['commitment'])}"),
    dict(label="Distributed", value=ui.money(p["distributed"]), delta=f"Net gain {ui.money(p['distributed']+p['nav']-p['paid_in'])}",
         good=(p['distributed'] + p['nav'] - p['paid_in']) > 0),
    dict(label="Total exposure", value=ui.money(p["nav"] + p["unfunded"]), delta="NAV + unfunded"),
])
ui.strip([
    dict(label="Net IRR (pooled)", value=ui.pct(p["irr"]), delta=f"vs LN-PME {ui.pct(p['ln_irr'])}",
         good=bool(p["irr"] > (p["ln_irr"] if not np.isnan(p["ln_irr"]) else -1)), hero=True,
         help="XIRR of all aggregated cash flows plus terminal NAV"),
    dict(label="TVPI", value=ui.mult(p["TVPI"]), delta="(D + NAV) / paid-in"),
    dict(label="DPI", value=ui.mult(p["DPI"]), delta="Realised multiple"),
    dict(label="KS-PME", value=ui.mult(p["ks_pme"]), delta="above 1.0x beats public market" if p["ks_pme"] > 1 else "below public market",
         good=bool(p["ks_pme"] > 1)),
    dict(label="Direct alpha", value=ui.pct(p["direct_alpha"], 2, True), delta="annual, vs index", good=bool(p["direct_alpha"] > 0)),
])

# ---------------------------------------------------------------- NAV bridge + exposure
c1, c2 = st.columns([1.35, 1])
with c1:
    ui.section("NAV bridge", "How net asset value moved over the chosen window.")
    qs = sorted(nav.quarter_end.unique())
    win = st.segmented_control("Window", ["1Q", "1Y", "3Y", "5Y"], default="1Y", key="bridge_win",
                               label_visibility="collapsed")
    nq = {"1Q": 1, "1Y": 4, "3Y": 12, "5Y": 20}[win or "1Y"]
    t1 = qs[-1]; t0 = qs[max(len(qs) - 1 - nq, 0)]
    nav0 = nav[nav.quarter_end == t0].nav_usd.sum(); nav1 = nav[nav.quarter_end == t1].nav_usd.sum()
    w = cf[(cf.value_date > t0) & (cf.value_date <= t1)]
    calls = -w[w.txn_type.eq("Capital Call")].amount_usd.sum()
    fees = -w[w.txn_type.eq("Management Fee")].amount_usd.sum()
    dists = w[w.flow.eq("Distribution")].amount_usd.sum()
    val = nav1 - nav0 - calls + dists
    fig = go.Figure(go.Waterfall(
        x=[f"Opening {pd.Timestamp(t0):%b %Y}", "Capital calls", "Distributions", "Valuation change", f"Closing {pd.Timestamp(t1):%b %Y}"],
        measure=["absolute", "relative", "relative", "relative", "total"],
        y=[nav0, calls, -dists, val, nav1], text=[ui.money(v) for v in [nav0, calls, -dists, val, nav1]],
        textposition="outside", connector=dict(line=dict(color=ui.LINE)),
        increasing=dict(marker=dict(color=ui.MINT)), decreasing=dict(marker=dict(color=ui.CORAL)),
        totals=dict(marker=dict(color=ui.BRASS))))
    fig.update_layout(showlegend=False, yaxis_title=None, hovermode="closest")
    fig.update_yaxes(tickformat="$,.2s")
    ui.plot(fig, 380)
    st.markdown(f'<span class="note">Management fees paid in window: {ui.money(fees)} (called against commitments, not added to NAV).</span>',
                unsafe_allow_html=True)
with c2:
    ui.section("Where the money sits", "NAV by asset class, strategy and manager. Click to zoom in.")
    ex = inv[inv.nav > 0].reset_index()
    if len(ex):
        ex["gp_short"] = ex.gp.str.split().str[0]
        fig = px.sunburst(ex, path=["asset_class", "strategy", "gp_short"], values="nav", color="asset_class",
                          color_discrete_map=ui.AC_COLORS, maxdepth=2)
        fig.update_traces(textfont=dict(color="#0E1A2B", size=12))
        fig.update_traces(insidetextorientation="radial", hovertemplate="%{label}<br>%{value:$,.3s}<extra></extra>",
                          marker=dict(line=dict(color=ui.INK, width=1)))
        fig.update_layout(margin=dict(l=0, r=0, t=10, b=0))
        ui.plot(fig, 430)

# ---------------------------------------------------------------- NAV through time
ui.section("Three decades of capital", "Quarterly NAV by asset class, with cumulative contributions and distributions.")
n2 = nav.merge(dim[["asset_class"]], left_on="investment_id", right_index=True)
area = n2.groupby(["quarter_end", "asset_class"]).nav_usd.sum().reset_index()
cum = cf.assign(c=np.where(cf.amount_usd < 0, -cf.amount_usd, 0), d=np.where(cf.amount_usd > 0, cf.amount_usd, 0)) \
        .groupby("quarter_end")[["c", "d"]].sum().cumsum()
fig = go.Figure()
for a in area.asset_class.unique():
    s = area[area.asset_class == a]
    fig.add_trace(go.Scatter(x=s.quarter_end, y=s.nav_usd, name=f"NAV {a}", stackgroup="nav", mode="lines",
                             line=dict(width=0.5, color=ui.AC_COLORS.get(a)), hovertemplate="%{y:$,.3s}"))
fig.add_trace(go.Scatter(x=cum.index, y=cum.c, name="Cumulative paid-in", line=dict(color="#FFFFFF", width=1.6, dash="dot"),
                         hovertemplate="%{y:$,.3s}"))
fig.add_trace(go.Scatter(x=cum.index, y=cum.d, name="Cumulative distributions", line=dict(color=ui.MINT, width=2),
                         hovertemplate="%{y:$,.3s}"))
fig.update_yaxes(tickformat="$,.2s")
ui.plot(fig, 420)

c1, c2 = st.columns(2)
with c1:
    ui.section("Multiples since inception", "TVPI and DPI of the pooled portfolio at each quarter-end.")
    si = R["si"]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=si.quarter_end, y=si.tvpi, name="TVPI", line=dict(color=ui.BRASS, width=2.5)))
    fig.add_trace(go.Scatter(x=si.quarter_end, y=si.dpi, name="DPI", line=dict(color=ui.MINT, width=2), fill="tozeroy",
                             fillcolor="rgba(61,220,151,0.08)"))
    fig.add_hline(y=1, line=dict(color=ui.MUTED, dash="dash", width=1))
    fig.update_yaxes(tickformat=".2f", ticksuffix="x")
    ui.plot(fig, 340)
with c2:
    ui.section("Since-inception IRR", "Pooled net IRR measured at each quarter-end.")
    fig = go.Figure(go.Scatter(x=si.quarter_end, y=si.si_irr, line=dict(color=ui.SERIES[1], width=2.5),
                               fill="tozeroy", fillcolor="rgba(79,195,201,0.08)", name="SI IRR"))
    fig.update_yaxes(tickformat=".1%")
    ui.plot(fig, 340)

ui.section("Largest positions", "Top 15 by NAV. Quartile ranks are within vintage and asset-class peers (1 = top).")
top = inv.sort_values("nav", ascending=False).head(15).reset_index()
top["nav_share"] = top.nav / max(p["nav"], 1)
top[["nav", "unfunded"]] = top[["nav", "unfunded"]] / 1e6
st.dataframe(
    top[["investment_name", "gp", "strategy", "vintage", "nav", "nav_share", "unfunded", "irr", "TVPI", "DPI", "ks_pme", "irr_quartile"]],
    hide_index=True, width="stretch", height=520,
    column_config={
        "investment_name": st.column_config.TextColumn("Investment", width="large"),
        "gp": "Manager", "strategy": "Strategy", "vintage": st.column_config.NumberColumn("Vintage", format="%d"),
        "nav": st.column_config.NumberColumn("NAV ($m)", format="%.1f"),
        "nav_share": st.column_config.ProgressColumn("Share of NAV", format="percent", min_value=0, max_value=float(top.nav_share.max())),
        "unfunded": st.column_config.NumberColumn("Unfunded ($m)", format="%.1f"),
        "irr": st.column_config.NumberColumn("Net IRR", format="percent"),
        "TVPI": st.column_config.NumberColumn("TVPI", format="%.2fx"), "DPI": st.column_config.NumberColumn("DPI", format="%.2fx"),
        "ks_pme": st.column_config.NumberColumn("KS-PME", format="%.2fx"),
        "irr_quartile": st.column_config.NumberColumn("Quartile", format="Q%d"),
    })
