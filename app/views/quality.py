import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app.core import data as dl, ui

R = st.session_state["R"]
ui.title("Data quality & lineage",
         "What the pipeline read, what it fixed, and what it could not. Every loaded row traces back to a file, sheet and row.")

meta = dl.table("etl_meta").iloc[0]
files = dl.table("etl_file_inventory")
issues = dl.table("dq_issues")
names = dl.table("name_resolution")
recon = dl.table("recon_breaks")
runlog = dl.table("etl_run_log")
counts = pd.Series(dict(cf=len(dl.table("fact_cashflow")), nav=len(dl.table("fact_nav")),
                        ca=len(dl.table("fact_capital_account")), inv=len(dl.table("dim_investment")),
                        sheets=len(dl.table("etl_sheet_log"))))

ui.flow([
    ("Excel sources", f"{int(files.files.sum())}", f"files, {int(counts.sheets)} ledger sheets"),
    ("Extracted", f"{int(meta.raw_ledger_rows):,}", "raw ledger rows, parallel read"),
    ("Cleansed", f"{int(issues[issues.severity != 'Info'].rows_affected.sum()):,}", "rows fixed, flagged or removed"),
    ("Resolved", f"{len(names):,}", f"name variants mapped to {int(counts.inv)} investments"),
    ("Loaded", f"{int(counts.cf):,}", f"cash flows, {int(counts.nav):,} NAV quarters"),
    ("Runtime", f"{meta.total_seconds:.1f}s", "end to end into DuckDB"),
])

c1, c2 = st.columns([1.5, 1])
with c1:
    ui.section("Rule log", "Each business rule, how many rows it touched and what the pipeline did.")
    sev_order = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}
    iss = issues.assign(o=issues.severity.map(sev_order)).sort_values(["o", "rows_affected"], ascending=[True, False]).drop(columns="o")
    st.dataframe(iss, hide_index=True, width="stretch", height=560, column_config={
        "stage": "Stage", "rule": st.column_config.TextColumn("Rule", width="large"), "severity": "Severity",
        "rows_affected": st.column_config.NumberColumn("Rows", format="%,d"), "action": st.column_config.TextColumn("Action", width="medium")})
with c2:
    ui.section("Name resolution", "How source names were matched to the investment master.")
    mm = names.match_method.value_counts().reset_index()
    fig = go.Figure(go.Pie(labels=mm.match_method, values=mm["count"], hole=0.62,
                           marker=dict(colors=[ui.BRASS, ui.SERIES[1], ui.SERIES[2], ui.CORAL, ui.MINT]),
                           textinfo="label+value"))
    fig.update_layout(showlegend=False, margin=dict(l=10, r=10, t=10, b=10),
                      annotations=[dict(text=f"{len(names):,}<br>variants", showarrow=False, font=dict(size=16, color=ui.TEXT))])
    ui.plot(fig, 300)
    fz = names[names.match_method.str.startswith("fuzzy")]
    fig = px.histogram(fz, x="match_score", nbins=12, color_discrete_sequence=[ui.SERIES[1]])
    fig.update_layout(title="Fuzzy match scores", hovermode="closest", bargap=0.08)
    ui.plot(fig, 240)

ui.section("Valuation sources over time", "Share of NAV quarters by source. Roll-forward estimates fill gaps from late or stale statements.")
_n = dl.table("fact_nav")
ns = (_n.assign(y=pd.to_datetime(_n.quarter_end).dt.to_period("Y").dt.to_timestamp())
      .groupby(["y", "nav_source"]).size().rename("n").reset_index())
fig = px.bar(ns, x="y", y="n", color="nav_source", color_discrete_sequence=[ui.BRASS, ui.SERIES[1], ui.CORAL, ui.SERIES[2]])
fig.update_layout(barmode="stack", bargap=0.15, xaxis_title=None, yaxis_title="NAV quarters")
ui.plot(fig, 320)

c1, c2 = st.columns(2)
with c1:
    ui.section("Ledger vs GP statement breaks", "Quarterly contributions per the ledger against the GP's capital account.")
    st.dataframe(recon.sort_values("difference", key=abs, ascending=False), hide_index=True, width="stretch", height=360,
                 column_config={"quarter_end": st.column_config.DateColumn("Quarter"),
                                "statement_contrib": st.column_config.NumberColumn("Statement", format="%,.0f"),
                                "ledger_contrib": st.column_config.NumberColumn("Ledger", format="%,.0f"),
                                "difference": st.column_config.NumberColumn("Difference", format="%,.0f")})
with c2:
    ui.section("Pipeline timings", "Seconds per step on the last run.")
    fig = go.Figure(go.Bar(y=runlog.step, x=runlog.seconds, orientation="h", marker_color=ui.BRASS,
                           text=[f"{s:.2f}s" for s in runlog.seconds], textposition="outside"))
    fig.update_layout(hovermode="closest", yaxis=dict(autorange="reversed"))
    ui.plot(fig, 360)

with st.expander("Row-level exception samples"):
    ex = dl.table("dq_exceptions")
    rule = st.selectbox("Rule", sorted(ex.rule.unique()))
    st.dataframe(ex[ex.rule == rule], hide_index=True, width="stretch", height=320)
    st.download_button("Download all exceptions (CSV)", ex.to_csv(index=False).encode(), "dq_exceptions.csv", "text/csv")
