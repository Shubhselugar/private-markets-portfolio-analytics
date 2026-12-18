import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analytics import pe_metrics as pm
from app.core import data as dl, ui

D, R = st.session_state["D"], st.session_state["R"]
inv, cf, nav, asof = R["inv"], R["cf"], R["nav"], R["asof"]

ui.title("Fund x-ray", "Everything about one investment, down to the source spreadsheet row.")
opts = inv.sort_values("nav", ascending=False)
pick = st.selectbox("Investment", opts.index, format_func=lambda i: f"{opts.loc[i, 'investment_name']}  ({opts.loc[i, 'entity_code']}, {opts.loc[i, 'vintage']})",
                    key="fx_pick")
r = inv.loc[pick]
c = cf[cf.investment_id == pick].sort_values("value_date")
n = nav[nav.investment_id == pick].sort_values("quarter_end")

q = r.irr_quartile
qpill = f'<span class="pill {"gold" if q == 1 else ""}">Quartile {int(q)}</span>' if not np.isnan(q) else ""
st.markdown(f'<span class="pill">{r.strategy}</span><span class="pill">{r.region}</span><span class="pill">{r.fund_type}</span>'
            f'<span class="pill">{"Custody" if r.custody else "Non-custody"}</span>'
            f'<span class="pill {"mint" if r.status == "Active" else ""}">{r.status}</span>{qpill}'
            f'<span class="note">Manager {r.gp}. Benchmark {r.benchmark}.</span>', unsafe_allow_html=True)
st.write("")
ui.strip([
    dict(label="NAV", value=ui.money(r.nav), hero=True, delta=f"{n.nav_source.iloc[-1] if len(n) else ''}"),
    dict(label="Commitment", value=ui.money(r.commitment_usd), delta=f"Unfunded {ui.money(r.unfunded)}"),
    dict(label="Net IRR", value=ui.pct(r.irr), delta=f"LN-PME {ui.pct(r.ln_irr)}", good=bool(r.irr > r.ln_irr) if not np.isnan(r.ln_irr) else None),
    dict(label="TVPI", value=ui.mult(r.TVPI), delta=f"DPI {ui.mult(r.DPI)}"),
    dict(label="KS-PME", value=ui.mult(r.ks_pme), good=bool(r.ks_pme > 1)),
    dict(label="Direct alpha", value=ui.pct(r.direct_alpha, 2, True), good=bool(r.direct_alpha > 0)),
])

c1, c2 = st.columns([1.6, 1])
with c1:
    ui.section("Value creation", "Cumulative paid-in and distributions against NAV; markers show NAV source.")
    cc = c.assign(paid=np.where(c.amount_usd < 0, -c.amount_usd, 0), dist=np.where(c.amount_usd > 0, c.amount_usd, 0))
    cq = cc.groupby("quarter_end")[["paid", "dist"]].sum().cumsum().reindex(n.quarter_end).ffill().fillna(0)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=n.quarter_end, y=cq.dist.values + n.nav_usd.values, name="Total value (D + NAV)",
                             line=dict(color=ui.BRASS, width=2.6)))
    fig.add_trace(go.Scatter(x=n.quarter_end, y=cq.paid.values, name="Paid-in", line=dict(color="#FFFFFF", dash="dot", width=1.6)))
    fig.add_trace(go.Scatter(x=n.quarter_end, y=cq.dist.values, name="Distributed", fill="tozeroy", line=dict(color=ui.MINT, width=1.6),
                             fillcolor="rgba(61,220,151,0.10)"))
    est = n[n.nav_source.str.contains("Roll|restated")]
    fig.add_trace(go.Scatter(x=est.quarter_end, y=(cq.dist.reindex(est.quarter_end).values + est.nav_usd.values), mode="markers",
                             name="Estimated / restated NAV", marker=dict(color=ui.CORAL, size=8, symbol="diamond")))
    fig.update_yaxes(tickformat="$,.2s")
    ui.plot(fig, 400)
with c2:
    ui.section("Against the index", "The same cash flows invested in the benchmark (Long-Nickels replication).")
    b = D["bm"][D["bm"].benchmark == r.benchmark]
    g = pm._fv_factor(c.value_date.to_numpy(), b.date.to_numpy(), b.level.to_numpy(), asof)
    rows = []
    bl = b.set_index("date").level.sort_index()
    for qe in n.quarter_end:
        cc2 = c[c.value_date <= qe]
        lv_q = bl[:qe].iloc[-1]
        lv_t = bl.reindex(cc2.value_date, method="ffill").values
        rows.append(-(cc2.amount_usd.values * (lv_q / lv_t)).sum())
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=n.quarter_end, y=n.nav_usd, name="Fund NAV", line=dict(color=ui.BRASS, width=2.4)))
    fig.add_trace(go.Scatter(x=n.quarter_end, y=rows, name="Index replica NAV", line=dict(color=ui.SERIES[2], width=2)))
    fig.update_yaxes(tickformat="$,.2s")
    ui.plot(fig, 400)

t1, t2, t3 = st.tabs(["Cash-flow ledger", "Capital account", "NAV history"])
with t1:
    led = c[["value_date", "txn_type", "amount_local", "currency", "amount_usd", "source_file", "source_sheet", "source_row",
             "source_name", "match_method", "match_score"]]
    st.dataframe(led, hide_index=True, width="stretch", height=420, column_config={
        "value_date": st.column_config.DateColumn("Date"), "txn_type": "Type",
        "amount_local": st.column_config.NumberColumn("Local amount", format="%,.2f"),
        "amount_usd": st.column_config.NumberColumn("USD", format="%,.2f"),
        "source_name": "Name as received", "match_method": "Resolved via",
        "match_score": st.column_config.NumberColumn("Match score", format="%.0f")})
    st.download_button("Download ledger (CSV)", led.to_csv(index=False).encode(), f"{pick}_ledger.csv", "text/csv")
with t2:
    ca = dl.table("fact_capital_account")
    ca = ca[ca.investment_id == pick].sort_values("period_end")[
        ["period_end", "begin", "contributions", "distributions", "fees", "income", "gain", "end", "end_computed",
         "nav_local", "rollforward_break", "nav_rule", "source_file", "gp_sheet"]]
    if ca.empty:
        st.info("This investment is held in custody, so valuations come from the custodian rather than GP capital statements.")
    else:
        st.dataframe(ca, hide_index=True, width="stretch", height=420, column_config={
            "period_end": st.column_config.DateColumn("Quarter end"),
            **{k: st.column_config.NumberColumn(k.replace("_", " ").capitalize(), format="%,.0f")
               for k in ["begin", "contributions", "distributions", "fees", "income", "gain", "end", "end_computed", "nav_local"]},
            "rollforward_break": st.column_config.CheckboxColumn("Break"), "nav_rule": "Rule applied"})
with t3:
    st.dataframe(n[["quarter_end", "nav_local", "usd_per_ccy", "nav_usd", "nav_source"]].sort_values("quarter_end", ascending=False),
                 hide_index=True, width="stretch", height=420, column_config={
                     "quarter_end": st.column_config.DateColumn("Quarter end"),
                     "nav_local": st.column_config.NumberColumn("NAV (local)", format="%,.0f"),
                     "usd_per_ccy": st.column_config.NumberColumn("FX", format="%.5f"),
                     "nav_usd": st.column_config.NumberColumn("NAV (USD)", format="%,.0f"), "nav_source": "Source"})
