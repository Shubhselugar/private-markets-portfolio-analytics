import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from analytics import pe_metrics as pm
from app.core import ui

D, R = st.session_state["D"], st.session_state["R"]
p, inv, cf, nav, dim, asof = R["pool"], R["inv"], R["cf"], R["nav"], R["dim"], R["asof"]
bm = D["bm"]

ui.title("Performance & PME",
         "Money-weighted returns, multiples and public-market equivalents, at fund, vintage and portfolio level.")

# ---------------------------------------------------------------- PME scoreboard
lnv = p["ln_irr"]
ui.strip([
    dict(label="Net IRR", value=ui.pct(p["irr"]), hero=True, delta="pooled XIRR"),
    dict(label="Long-Nickels PME IRR", value=ui.pct(lnv), delta=f"spread {ui.pct(p['irr'] - lnv, 1, True)}",
         good=bool(p["irr"] > lnv)),
    dict(label="PME+ IRR", value=ui.pct(p["pme_plus"]), delta=f"spread {ui.pct(p['irr'] - p['pme_plus'], 1, True)}",
         good=bool(p["irr"] > p["pme_plus"])),
    dict(label="Kaplan-Schoar PME", value=ui.mult(p["ks_pme"]), good=bool(p["ks_pme"] > 1),
         delta="wealth ratio vs index"),
    dict(label="Direct alpha", value=ui.pct(p["direct_alpha"], 2, True), good=bool(p["direct_alpha"] > 0),
         delta=f"continuous {ui.pct(np.log1p(p['direct_alpha']), 2, True)}"),
    dict(label="MIRR", value=ui.pct(p["mirr"]), delta="finance 6%, reinvest 8%"),
])

tab1, tab2, tab3, tab4 = st.tabs(["Fund dispersion", "Vintage analysis", "J-curve", "Horizon returns"])

with tab1:
    c1, c2 = st.columns([1.5, 1])
    with c1:
        ui.section("IRR against TVPI", "Bubble size is commitment. The dashed lines mark the portfolio's pooled IRR and TVPI.")
        x = inv.dropna(subset=["irr"]).reset_index()
        x["size"] = np.sqrt(x.commitment_usd.clip(lower=1))
        fig = px.scatter(x, x="TVPI", y="irr", size="size", color="asset_class", color_discrete_map=ui.AC_COLORS,
                         hover_name="investment_name",
                         hover_data={"size": False, "vintage": True, "strategy": True, "ks_pme": ":.2f", "irr": ":.1%", "TVPI": ":.2f"},
                         size_max=26, opacity=0.78)
        fig.add_vline(x=p["TVPI"], line=dict(color=ui.BRASS, dash="dash", width=1))
        fig.add_hline(y=p["irr"], line=dict(color=ui.BRASS, dash="dash", width=1))
        fig.update_layout(hovermode="closest", legend_title_text=None)
        fig.update_yaxes(tickformat=".0%", title="Net IRR")
        fig.update_xaxes(type="log", title="TVPI (log scale)", tickvals=[0.5, 0.75, 1, 1.5, 2, 3, 5, 8], ticksuffix="x")
        ui.plot(fig, 470)
    with c2:
        ui.section("Strategy scorecard", "Pooled within each strategy.")
        rows = []
        for s_, g in inv.groupby("strategy"):
            c = cf[cf.investment_id.isin(g.index)]
            b = bm[bm.benchmark == g.benchmark.iloc[0]]
            pl = pm.pooled(c, g.nav.sum(), asof, b.date.to_numpy(), b.level.to_numpy())
            rows.append(dict(Strategy=s_, n=len(g), IRR=pl["irr"], TVPI=pl["TVPI"], DPI=pl["DPI"],
                             KS_PME=pl["ks_pme"], Alpha=pl["direct_alpha"]))
        sc = pd.DataFrame(rows).sort_values("IRR", ascending=False)
        st.dataframe(sc, hide_index=True, width="stretch", height=36 * (len(sc) + 1) + 4, column_config={
            "n": st.column_config.NumberColumn("Funds"),
            "IRR": st.column_config.NumberColumn("IRR", format="percent"),
            "TVPI": st.column_config.NumberColumn(format="%.2fx"), "DPI": st.column_config.NumberColumn(format="%.2fx"),
            "KS_PME": st.column_config.NumberColumn("KS-PME", format="%.2fx"),
            "Alpha": st.column_config.NumberColumn("Direct α", format="percent")})

    ui.section("Quartile map", "Each investment is ranked against peers of the same vintage and asset class (Q1 = top quartile).")
    qm = inv.dropna(subset=["irr_quartile"]).groupby(["strategy", "irr_quartile"]).size().unstack(fill_value=0)
    qm.columns = [f"Q{int(c)}" for c in qm.columns]
    qm_pct = qm.div(qm.sum(axis=1), axis=0)
    fig = go.Figure(go.Heatmap(z=qm_pct.values, x=qm_pct.columns, y=qm_pct.index, text=qm.values,
                               texttemplate="%{text} funds<br>%{z:.0%}", textfont=dict(color="#FFFFFF", size=12), colorscale=[[0, ui.PANEL], [1, ui.BRASS]],
                               showscale=False, hovertemplate="%{y} %{x}: %{z:.0%}<extra></extra>"))
    fig.update_layout(hovermode="closest")
    ui.plot(fig, 320)

with tab2:
    ui.section("Vintage-year performance", "Pooled IRR by vintage (bars) with KS-PME (line). Recent vintages are still in the J-curve.")
    vrows = []
    for v, g in inv.groupby("vintage"):
        c = cf[cf.investment_id.isin(g.index)]
        b = bm[bm.benchmark == g.benchmark.mode().iloc[0]]
        pl = pm.pooled(c, g.nav.sum(), asof, b.date.to_numpy(), b.level.to_numpy())
        vrows.append(dict(vintage=v, irr=pl["irr"], tvpi=pl["TVPI"], dpi=pl["DPI"], ks=pl["ks_pme"],
                          commit=g.commitment_usd.sum(), n=len(g), q1=(g.irr_quartile == 1).mean()))
    vt = pd.DataFrame(vrows)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Bar(x=vt.vintage, y=vt.irr, name="Pooled IRR",
                         marker_color=np.where(vt.irr >= 0, ui.BRASS, ui.CORAL)), secondary_y=False)
    fig.add_trace(go.Scatter(x=vt.vintage, y=vt.ks, name="KS-PME", mode="lines+markers",
                             line=dict(color=ui.SERIES[1], width=2)), secondary_y=True)
    fig.add_hline(y=1, line=dict(color=ui.SERIES[1], dash="dot", width=1), secondary_y=True)
    fig.update_yaxes(tickformat=".0%", secondary_y=False, title="IRR")
    fig.update_yaxes(ticksuffix="x", secondary_y=True, title="KS-PME", showgrid=False)
    ui.plot(fig, 420)
    c1, c2 = st.columns(2)
    with c1:
        ui.section("DPI vs RVPI by vintage", "How much of each vintage's value has been realised.")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=vt.vintage, y=vt.dpi, name="DPI", marker_color=ui.MINT))
        fig.add_trace(go.Bar(x=vt.vintage, y=vt.tvpi - vt.dpi, name="RVPI", marker_color=ui.SERIES[2]))
        fig.update_layout(barmode="stack"); fig.update_yaxes(ticksuffix="x")
        ui.plot(fig, 340)
    with c2:
        ui.section("Commitment pacing history", "Capital committed per vintage year.")
        fig = go.Figure(go.Bar(x=vt.vintage, y=vt.commit, marker_color=ui.SERIES[5], text=vt.n,
                               texttemplate="%{text}", textposition="outside", name="Commitments"))
        fig.update_yaxes(tickformat="$,.2s")
        ui.plot(fig, 340)

with tab3:
    ui.section("J-curve", "Cumulative net cash flow as a share of commitment, by years since first call.")
    vs = sorted(inv.vintage.unique())
    default = [v for v in vs if v in (2004, 2008, 2012, 2016, 2020)] or vs[-4:]
    pick = st.multiselect("Vintages", vs, default=default, key="jc_v")
    j = pm.jcurve(cf[cf.investment_id.isin(inv[inv.vintage.isin(pick)].index)], dim, "vintage")
    fig = go.Figure()
    for i, v in enumerate(pick):
        s = j[j.vintage == v]
        fig.add_trace(go.Scatter(x=s.age_years, y=s.cum_net_pct, name=str(v), mode="lines",
                                 line=dict(width=2.4, color=ui.SERIES[i % len(ui.SERIES)], shape="spline")))
    fig.add_hline(y=0, line=dict(color=ui.MUTED, width=1))
    fig.update_xaxes(title="Years since first cash flow"); fig.update_yaxes(tickformat=".0%", title="Cumulative net CF / commitment")
    ui.plot(fig, 460)
    be = []
    for v in pick:
        s = j[j.vintage == v]
        trough = s.cum_net_pct.min(); t_age = s.loc[s.cum_net_pct.idxmin(), "age_years"] if len(s) else np.nan
        pos = s[(s.age_years > t_age) & (s.cum_net_pct >= 0)]
        be.append(dict(Vintage=v, Trough=trough, **{"Trough year": t_age,
                                                   "Breakeven year": pos.age_years.min() if len(pos) else np.nan}))
    st.dataframe(pd.DataFrame(be), hide_index=True, width="stretch", column_config={
        "Vintage": st.column_config.NumberColumn(format="%d"),
        "Trough": st.column_config.NumberColumn("Deepest point", format="percent"),
        "Trough year": st.column_config.NumberColumn(format="%.2f yrs"),
        "Breakeven year": st.column_config.NumberColumn("Payback", format="%.2f yrs")})

with tab4:
    ui.section("Horizon IRRs", "Point-to-point IRR: opening NAV treated as a contribution, closing NAV as a distribution, "
                               "compared with the index return over the same window.")
    qs = sorted(nav.quarter_end.unique())
    b = bm[bm.benchmark == p["benchmark"]].set_index("date").level.sort_index()
    rows = []
    for lab, n in [("1 year", 4), ("3 years", 12), ("5 years", 20), ("10 years", 40), ("15 years", 60)]:
        if len(qs) <= n:
            continue
        t0, t1 = qs[-1 - n], qs[-1]
        h = pm.horizon_irr(cf, nav, t0, t1)
        i0 = b[:t0].iloc[-1]; i1 = b[:t1].iloc[-1]
        bi = (i1 / i0) ** (4 / n) - 1
        rows.append(dict(Horizon=lab, Portfolio=h, Index=bi, Spread=h - bi))
    hz = pd.DataFrame(rows)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=hz.Horizon, y=hz.Portfolio, name="Portfolio horizon IRR", marker_color=ui.BRASS,
                         text=[ui.pct(v) for v in hz.Portfolio], textposition="outside"))
    fig.add_trace(go.Bar(x=hz.Horizon, y=hz.Index, name=f"{p['benchmark']} (annualised)", marker_color=ui.SERIES[2],
                         text=[ui.pct(v) for v in hz.Index], textposition="outside"))
    fig.update_yaxes(tickformat=".0%")
    ui.plot(fig, 400)
    c1, c2, c3 = st.columns(3)
    fr = c1.slider("MIRR finance rate", 0.0, 0.15, 0.06, 0.005, format="%.3f")
    rr_ = c2.slider("MIRR reinvestment rate", 0.0, 0.15, 0.08, 0.005, format="%.3f")
    a = cf.groupby("value_date").amount_usd.sum()
    m = pm.mirr(list(a.index) + [asof], list(a.values) + [p["nav"]], fr, rr_)
    c3.metric("Portfolio MIRR", ui.pct(m, 2), delta=f"{(m - p['irr']) * 1e4:+.0f} bp vs IRR")
