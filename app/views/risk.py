import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analytics import returns_risk as rr
from app.core import ui

D, R = st.session_state["D"], st.session_state["R"]
md, qb, comp, inv, nav, cf = R["md"], R["qb"], R["comp"], R["inv"], R["nav"], R["cf"]

ui.title("Risk lab",
         "Time-weighted quarterly returns (Modified Dietz) with CFA-style risk statistics. Toggle de-smoothing to "
         "remove the appraisal lag that makes private-market NAVs look less volatile than they are.")

c1, c2, c3, c4 = st.columns([1.2, 1.4, 1, 1])
basis = c1.segmented_control("Return basis", ["Reported", "De-smoothed (Geltner)"], default="De-smoothed (Geltner)", key="rk_basis")
bopts = ["Composite (NAV-weighted)"] + list(qb.columns)
bsel = c2.selectbox("Benchmark", bopts, key="rk_bm")
rf = c3.number_input("Risk-free rate (annual)", 0.0, 0.10, 0.025, 0.005, format="%.3f", key="rk_rf")
conf = c4.select_slider("VaR confidence", [0.90, 0.95, 0.975, 0.99], value=0.95, key="rk_conf")
yrs = st.slider("Window (years)", 3, 30, 15, key="rk_yrs")

rp = md.dropna(subset=["ret"]).set_index("quarter_end").ret
rp = rp[rp.index >= rp.index.max() - pd.DateOffset(years=yrs)]
rho = 0.0
if basis and basis.startswith("De"):
    rp, rho = rr.geltner_unsmooth(rp)
    rp = rp.dropna()
rb = (comp if bsel.startswith("Composite") else qb[bsel]).reindex(rp.index)
T = rr.risk_table(rp, rb, rf, 0.0, conf)
if not T:
    st.info("Not enough quarters in this window for risk statistics. Lengthen the window.")
    st.stop()

ui.strip([
    dict(label="Annualised return", value=ui.pct(T["Annualised return"]), hero=True,
         delta=f"benchmark {ui.pct(T['Benchmark annualised return'])}", good=T["Annualised return"] > T["Benchmark annualised return"]),
    dict(label="Volatility", value=ui.pct(T["Volatility (ann.)"]), delta=f"AR(1) rho {rho:.2f}" if rho else "reported NAVs"),
    dict(label="Sharpe", value=ui.num(T["Sharpe ratio"]), delta=f"benchmark {ui.num(T['Benchmark Sharpe'])}",
         good=T["Sharpe ratio"] > T["Benchmark Sharpe"]),
    dict(label="Sortino", value=ui.num(T["Sortino ratio"]), delta="MAR 0%"),
    dict(label="Beta", value=ui.num(T["Beta"]), delta=f"R² {ui.num(T['R-squared'])}"),
    dict(label="Jensen's alpha", value=ui.pct(T["Jensen's alpha (ann.)"], 2, True), good=T["Jensen's alpha (ann.)"] > 0, delta="CAPM, annual"),
    dict(label="Information ratio", value=ui.num(T["Information ratio"]), delta=f"TE {ui.pct(T['Tracking error (ann.)'])}"),
    dict(label="Max drawdown", value=ui.pct(T["Max drawdown"]), good=False, delta=f"Calmar {ui.num(T['Calmar ratio'])}"),
])

c1, c2 = st.columns([1.6, 1])
with c1:
    ui.section("Growth of $1", "Chain-linked time-weighted return against the benchmark.")
    w_p = (1 + rp).cumprod(); w_b = (1 + rb.fillna(0)).cumprod()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=w_p.index, y=w_p, name="Portfolio", line=dict(color=ui.BRASS, width=2.6)))
    fig.add_trace(go.Scatter(x=w_b.index, y=w_b, name=bsel, line=dict(color=ui.SERIES[2], width=2)))
    fig.update_yaxes(tickprefix="$", tickformat=".2f")
    ui.plot(fig, 360)
    ui.section("Underwater chart", "Peak-to-trough drawdown of the portfolio and benchmark.")
    dd_p, dd_b = rr.drawdown(rp), rr.drawdown(rb.fillna(0))
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dd_b.index, y=dd_b, name=bsel, line=dict(color=ui.SERIES[2], width=1.4)))
    fig.add_trace(go.Scatter(x=dd_p.index, y=dd_p, name="Portfolio", fill="tozeroy", line=dict(color=ui.CORAL, width=1.8),
                             fillcolor="rgba(255,107,107,0.15)"))
    fig.update_yaxes(tickformat=".0%")
    ui.plot(fig, 280)
with c2:
    ui.section("Full statistics", "Quarterly data, annualised where noted.")
    fmt_pct = {k for k in T if any(s in k.lower() for s in ["return", "volatility", "deviation", "alpha", "tracking", "drawdown",
                                                             "var", "m-squared", "hit"])}
    tbl = pd.DataFrame([(k, ui.pct(v, 2) if k in fmt_pct else (f"{v:.0f}" if "Observations" in k else ui.num(v, 3)))
                        for k, v in T.items()], columns=["Statistic", "Value"])
    st.dataframe(tbl, hide_index=True, width="stretch", height=690)

c1, c2 = st.columns(2)
with c1:
    ui.section("Return distribution", f"Quarterly returns with {int(conf*100)}% VaR and expected shortfall.")
    var = T[[k for k in T if "historical" in k][0]]; cvar = T[[k for k in T if "CVaR" in k][0]]
    fig = go.Figure(go.Histogram(x=rp, nbinsx=30, marker_color=ui.SERIES[1], opacity=0.85, name="Quarterly return"))
    fig.add_vline(x=-var, line=dict(color=ui.BRASS, width=2), annotation_text=f"VaR {ui.pct(var)}", annotation_font_color=ui.BRASS)
    fig.add_vline(x=-cvar, line=dict(color=ui.CORAL, width=2, dash="dash"), annotation_text=f"CVaR {ui.pct(cvar)}",
                  annotation_position="bottom left", annotation_font_color=ui.CORAL)
    fig.update_xaxes(tickformat=".0%"); fig.update_layout(hovermode="closest", showlegend=False)
    ui.plot(fig, 340)
with c2:
    ui.section("Rolling 3-year profile", "12-quarter rolling beta, correlation and volatility.")
    rs = rr.rolling_stats(rp, rb, 12)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=rs.index, y=rs.beta, name="Beta", line=dict(color=ui.BRASS, width=2)))
    fig.add_trace(go.Scatter(x=rs.index, y=rs["corr"], name="Correlation", line=dict(color=ui.SERIES[1], width=2)))
    fig.add_trace(go.Scatter(x=rs.index, y=rs.vol, name="Volatility", line=dict(color=ui.SERIES[2], width=2, dash="dot")))
    ui.plot(fig, 340)

# ------------------------------------------------- strategy / manager correlation
ui.section("Correlation across strategies", "Quarterly time-weighted returns by strategy, plus the public indices. "
           "De-smoothing applies here too.")
n2 = nav.merge(inv[["strategy"]], left_on="investment_id", right_index=True)
c2_ = cf.merge(inv[["strategy"]], left_on="investment_id", right_index=True)
seg = rr.modified_dietz(c2_, n2, by="strategy")
wide = seg.pivot(index="quarter_end", columns="strategy", values="ret")
wide = wide[wide.index >= rp.index.min()]
if basis and basis.startswith("De"):
    wide = wide.apply(lambda s: rr.geltner_unsmooth(s)[0])
wide = wide.join(qb.rename(columns=lambda c: c.replace(" TR", " index")))
cm = wide.dropna(thresh=12, axis=1).corr(min_periods=8)
fig = go.Figure(go.Heatmap(z=cm.values, x=cm.columns, y=cm.index, zmin=-1, zmax=1,
                           colorscale=[[0, ui.CORAL], [0.5, ui.PANEL], [1, ui.BRASS]],
                           text=np.round(cm.values, 2), texttemplate="%{text}", hovertemplate="%{y} / %{x}: %{z:.2f}<extra></extra>"))
fig.update_layout(hovermode="closest", margin=dict(b=90)); fig.update_xaxes(tickangle=-35)
ui.plot(fig, 520)

ui.section("Manager risk league table", "Managers with at least 16 quarters of history in the window.")
gp_n = nav.merge(inv[["gp"]], left_on="investment_id", right_index=True)
gp_c = cf.merge(inv[["gp"]], left_on="investment_id", right_index=True)
gs = rr.modified_dietz(gp_c, gp_n, by="gp")
gs = gs[gs.quarter_end >= rp.index.min()]
rows = []
for g, s in gs.groupby("gp"):
    r = s.set_index("quarter_end").ret.dropna()
    r = r[(r.abs() < 1.5)]
    if len(r) < 16:
        continue
    if basis and basis.startswith("De"):
        r = rr.geltner_unsmooth(r)[0].dropna()
    t = rr.risk_table(r, (comp if bsel.startswith("Composite") else qb[bsel]).reindex(r.index), rf, 0.0, conf)
    if t:
        rows.append(dict(Manager=g, Return=t["Annualised return"], Vol=t["Volatility (ann.)"], Sharpe=t["Sharpe ratio"],
                         Beta=t["Beta"], Alpha=t["Jensen's alpha (ann.)"], IR=t["Information ratio"],
                         MDD=t["Max drawdown"], Quarters=t["Observations (quarters)"]))
lg = pd.DataFrame(rows).sort_values("Sharpe", ascending=False)
st.dataframe(lg, hide_index=True, width="stretch", height=420, column_config={
    "Return": st.column_config.NumberColumn(format="percent"), "Vol": st.column_config.NumberColumn("Volatility", format="percent"),
    "Sharpe": st.column_config.ProgressColumn(format="%.2f", min_value=float(min(lg.Sharpe.min(), 0)) if len(lg) else 0,
                                              max_value=float(lg.Sharpe.max()) if len(lg) else 1),
    "Beta": st.column_config.NumberColumn(format="%.2f"), "Alpha": st.column_config.NumberColumn("Jensen α", format="percent"),
    "IR": st.column_config.NumberColumn("Info ratio", format="%.2f"), "MDD": st.column_config.NumberColumn("Max DD", format="percent"),
    "Quarters": st.column_config.NumberColumn(format="%d")})
